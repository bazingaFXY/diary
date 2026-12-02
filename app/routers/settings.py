from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import require_admin
from app.db import get_db
from app.db_backup import backup_file, create_mysql_backup, list_mysql_backups
from app.logging_setup import audit
from app.models import User
from app.runtime_settings import admin_settings, public_settings, update_settings

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsUpdateIn(BaseModel):
    app_name: str | None = Field(default=None, min_length=1, max_length=64)
    allow_register: bool | None = None
    max_revisions_per_entry: int | None = Field(default=None, ge=1, le=500)
    trash_retain_days: int | None = Field(default=None, ge=1, le=3650)
    access_token_expire_hours: int | None = Field(default=None, ge=1, le=24 * 365)
    autosave_delay_ms: int | None = Field(default=None, ge=500, le=60000)
    default_editor_view: str | None = Field(default=None, pattern="^(edit|split|preview)$")
    default_split_orient: str | None = Field(default=None, pattern="^(horizontal|vertical)$")
    min_password_length: int | None = Field(default=None, ge=6, le=64)


@router.get("/public")
def get_public_settings() -> dict:
    return public_settings()


@router.get("")
def get_admin_settings(_: User = Depends(require_admin)) -> dict:
    return admin_settings()


@router.put("")
def put_admin_settings(
    body: SettingsUpdateIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    payload = body.model_dump(exclude_none=True)
    if not payload:
        raise HTTPException(status_code=400, detail="没有可更新的配置")
    if "default_editor_view" in payload and payload["default_editor_view"] not in {
        "edit",
        "split",
        "preview",
    }:
        raise HTTPException(status_code=400, detail="默认编辑视图无效")
    if "default_split_orient" in payload and payload["default_split_orient"] not in {
        "horizontal",
        "vertical",
    }:
        raise HTTPException(status_code=400, detail="默认分栏方向无效")
    result = update_settings(payload, db)
    audit("settings_update", admin_id=admin.id, admin=admin.username, keys=",".join(sorted(payload.keys())))
    return result


@router.get("/db-backups")
def get_db_backups(admin: User = Depends(require_admin)) -> dict:
    """List MySQL metadata backups under data/backups/mysql/."""
    return {"items": list_mysql_backups()}


@router.post("/db-backups")
def post_db_backup(admin: User = Depends(require_admin)) -> dict:
    """Dump MySQL indexes/settings only — Markdown bodies stay on disk (RAID)."""
    try:
        info = create_mysql_backup()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)[:400]) from e
    audit(
        "db_backup",
        admin_id=admin.id,
        admin=admin.username,
        path=info.get("path", ""),
        bytes=info.get("bytes", 0),
    )
    return info


@router.get("/db-backups/{name}")
def download_db_backup(name: str, admin: User = Depends(require_admin)) -> FileResponse:
    try:
        path = backup_file(name)
    except ValueError:
        raise HTTPException(status_code=400, detail="无效备份名") from None
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="备份不存在") from None
    return FileResponse(path, media_type="application/gzip", filename=path.name)
