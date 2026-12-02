from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import hash_password, require_admin
from app.db import get_db
from app.logging_setup import audit
from app.models import User
from app.runtime_settings import get_int
from app.schemas import AdminCreateUserIn, AdminUpdateUserIn, UserOut
from app import storage

router = APIRouter(prefix="/api/users", tags=["users"])


def _to_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )


@router.get("", response_model=list[UserOut])
def list_users(
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[UserOut]:
    rows = db.scalars(select(User).order_by(User.id.asc())).all()
    return [_to_out(u) for u in rows]


@router.post("", response_model=UserOut)
def create_user(
    body: AdminCreateUserIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    username = body.username.strip()
    try:
        storage.assert_safe_username(username)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="用户名仅支持字母数字和 ._- "
        ) from None
    min_len = get_int("min_password_length", 6)
    if len(body.password) < min_len:
        raise HTTPException(status_code=400, detail=f"密码至少 {min_len} 位")
    exists = db.scalar(select(User).where(User.username == username))
    if exists:
        raise HTTPException(status_code=400, detail="用户名已存在")
    user = User(
        username=username,
        password_hash=hash_password(body.password),
        role=body.role,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    root = storage.user_root(user.username)
    root.mkdir(parents=True, exist_ok=True)
    (root / "entries").mkdir(exist_ok=True)
    (root / "history").mkdir(exist_ok=True)
    audit(
        "admin_create_user",
        admin_id=admin.id,
        admin=admin.username,
        user_id=user.id,
        username=user.username,
        role=user.role,
    )
    return _to_out(user)


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: AdminUpdateUserIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> UserOut:
    user = db.scalar(select(User).where(User.id == user_id))
    if not user:
        raise HTTPException(status_code=404, detail="用户不存在")

    if body.role is not None:
        if user.id == admin.id and body.role != "admin":
            raise HTTPException(status_code=400, detail="不能取消自己的管理员身份")
        if user.role == "admin" and body.role != "admin":
            admin_count = db.scalar(
                select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
            ) or 0
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="至少保留一名管理员")
        user.role = body.role

    if body.is_active is not None:
        if user.id == admin.id and body.is_active is False:
            raise HTTPException(status_code=400, detail="不能停用自己的账号")
        if user.role == "admin" and body.is_active is False:
            admin_count = db.scalar(
                select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))
            ) or 0
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="至少保留一名可用管理员")
        user.is_active = body.is_active

    if body.password:
        min_len = get_int("min_password_length", 6)
        if len(body.password) < min_len:
            raise HTTPException(status_code=400, detail=f"密码至少 {min_len} 位")
        user.password_hash = hash_password(body.password)

    db.add(user)
    db.commit()
    db.refresh(user)
    audit(
        "admin_update_user",
        admin_id=admin.id,
        admin=admin.username,
        user_id=user.id,
        username=user.username,
        role=user.role,
        is_active=user.is_active,
        password_reset=bool(body.password),
    )
    return _to_out(user)
