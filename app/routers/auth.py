from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import create_access_token, get_current_user, hash_password, verify_password
from app.db import get_db
from app.logging_setup import audit
from app.models import User
from app.rate_limit import auth_limiter, client_ip
from app.runtime_settings import get_bool, get_int, get_str
from app.schemas import (
    ChangePasswordIn,
    ChangeUsernameIn,
    LoginIn,
    MeOut,
    RegisterIn,
    StatusOut,
    TokenOut,
)
from app import storage


def _client(request: Request | None) -> str:
    if request is None:
        return "-"
    return client_ip(request)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _token_for(user: User) -> TokenOut:
    return TokenOut(
        access_token=create_access_token(user.id, user.username, user.role),
        username=user.username,
        role=user.role,
    )


@router.get("/status", response_model=StatusOut)
def auth_status(db: Session = Depends(get_db)) -> StatusOut:
    count = db.scalar(select(func.count()).select_from(User)) or 0
    allow = get_bool("allow_register", False) or count == 0
    return StatusOut(
        allow_register=allow,
        has_users=count > 0,
        app_name=get_str("app_name", "Diary"),
    )


@router.post("/register", response_model=TokenOut)
def register(
    body: RegisterIn,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenOut:
    auth_limiter.check(f"register:{_client(request)}")
    count = db.scalar(select(func.count()).select_from(User)) or 0
    if count > 0 and not get_bool("allow_register", False):
        audit("register_denied", reason="closed", username=body.username.strip(), client=_client(request))
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="已关闭注册")
    min_len = get_int("min_password_length", 6)
    if len(body.password) < min_len:
        raise HTTPException(status_code=400, detail=f"密码至少 {min_len} 位")
    username = body.username.strip()
    try:
        storage.assert_safe_username(username)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="用户名仅支持字母数字和 ._- "
        ) from None
    exists = db.scalar(select(User).where(User.username == username))
    if exists:
        audit("register_denied", reason="exists", username=username, client=_client(request))
        raise HTTPException(status_code=400, detail="用户名已存在")
    # First account becomes admin automatically.
    role = "admin" if count == 0 else "user"
    user = User(username=username, password_hash=hash_password(body.password), role=role, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    storage.user_root(user.username).mkdir(parents=True, exist_ok=True)
    (storage.user_root(user.username) / "entries").mkdir(exist_ok=True)
    (storage.user_root(user.username) / "history").mkdir(exist_ok=True)
    audit("register", user_id=user.id, username=user.username, role=role, client=_client(request))
    return _token_for(user)


@router.post("/login", response_model=TokenOut)
def login(
    body: LoginIn,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenOut:
    auth_limiter.check(f"login:{_client(request)}")
    username = body.username.strip()
    user = db.scalar(select(User).where(User.username == username))
    if not user or not verify_password(body.password, user.password_hash):
        audit("login_failed", username=username, client=_client(request))
        raise HTTPException(status_code=400, detail="用户名或密码错误")
    if not user.is_active:
        audit("login_denied", username=username, reason="inactive", client=_client(request))
        raise HTTPException(status_code=403, detail="账号已停用")
    audit("login", user_id=user.id, username=user.username, role=user.role, client=_client(request))
    return _token_for(user)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user)) -> MeOut:
    return MeOut(
        id=user.id,
        username=user.username,
        role=user.role,
        is_active=user.is_active,
        created_at=user.created_at,
    )


@router.post("/change-password")
def change_password(
    body: ChangePasswordIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    if body.current_password == body.new_password:
        raise HTTPException(status_code=400, detail="新密码不能与当前密码相同")
    min_len = get_int("min_password_length", 6)
    if len(body.new_password) < min_len:
        raise HTTPException(status_code=400, detail=f"密码至少 {min_len} 位")
    user.password_hash = hash_password(body.new_password)
    db.add(user)
    db.commit()
    audit("change_password", user_id=user.id, username=user.username)
    return {"ok": True}


@router.post("/change-username", response_model=TokenOut)
def change_username(
    body: ChangeUsernameIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TokenOut:
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=400, detail="密码不正确")
    new_username = body.new_username.strip()
    try:
        storage.assert_safe_username(new_username)
    except ValueError:
        raise HTTPException(
            status_code=400, detail="用户名仅支持字母数字和 ._- "
        ) from None
    if new_username == user.username:
        raise HTTPException(status_code=400, detail="新用户名与当前相同")
    exists = db.scalar(select(User).where(User.username == new_username))
    if exists:
        raise HTTPException(status_code=400, detail="用户名已存在")
    old_username = user.username
    try:
        storage.rename_user(old_username, new_username)
    except FileExistsError:
        raise HTTPException(status_code=400, detail="目标用户目录已存在") from None
    user.username = new_username
    db.add(user)
    db.commit()
    db.refresh(user)
    audit(
        "change_username",
        user_id=user.id,
        old_username=old_username,
        new_username=new_username,
    )
    return _token_for(user)
