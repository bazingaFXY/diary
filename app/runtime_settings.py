from __future__ import annotations

from threading import Lock
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import AppSetting

_lock = Lock()
_cache: dict[str, str] | None = None

DEFAULTS: dict[str, Any] = {
    "app_name": "Diary",
    "allow_register": False,
    "max_revisions_per_entry": 50,
    "trash_retain_days": 90,
    "access_token_expire_hours": 24 * 14,
    "autosave_delay_ms": 1500,
    "default_editor_view": "split",  # edit | split | preview
    "default_split_orient": "horizontal",  # horizontal | vertical
    "min_password_length": 6,
}


def _env_defaults() -> dict[str, str]:
    s = get_settings()
    return {
        "app_name": str(s.app_name),
        "allow_register": "true" if s.allow_register else "false",
        "max_revisions_per_entry": str(s.max_revisions_per_entry),
        "trash_retain_days": str(s.trash_retain_days),
        "access_token_expire_hours": str(s.access_token_expire_hours),
        "autosave_delay_ms": str(DEFAULTS["autosave_delay_ms"]),
        "default_editor_view": str(DEFAULTS["default_editor_view"]),
        "default_split_orient": str(DEFAULTS["default_split_orient"]),
        "min_password_length": str(DEFAULTS["min_password_length"]),
    }


def _load_cache(db: Session) -> dict[str, str]:
    rows = db.scalars(select(AppSetting)).all()
    data = _env_defaults()
    for row in rows:
        data[row.key] = row.value
    return data


def refresh_cache(db: Session | None = None) -> dict[str, str]:
    global _cache
    own = db is None
    session = db or SessionLocal()
    try:
        data = _load_cache(session)
        with _lock:
            _cache = data
        return data
    finally:
        if own:
            session.close()


def seed_settings() -> None:
    db = SessionLocal()
    try:
        existing = {r.key for r in db.scalars(select(AppSetting)).all()}
        for key, value in _env_defaults().items():
            if key not in existing:
                db.add(AppSetting(key=key, value=value))
        db.commit()
        refresh_cache(db)
    finally:
        db.close()


def all_settings() -> dict[str, str]:
    global _cache
    with _lock:
        if _cache is None:
            pass
        else:
            return dict(_cache)
    return refresh_cache()


def get_str(key: str, default: str = "") -> str:
    return all_settings().get(key, default)


def get_bool(key: str, default: bool = False) -> bool:
    raw = get_str(key, "true" if default else "false").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def get_int(key: str, default: int = 0) -> int:
    try:
        return int(get_str(key, str(default)))
    except ValueError:
        return default


def public_settings() -> dict[str, Any]:
    return {
        "app_name": get_str("app_name", "Diary"),
        "autosave_delay_ms": get_int("autosave_delay_ms", 1500),
        "default_editor_view": get_str("default_editor_view", "split"),
        "default_split_orient": get_str("default_split_orient", "horizontal"),
        "min_password_length": get_int("min_password_length", 6),
    }


def admin_settings() -> dict[str, Any]:
    return {
        **public_settings(),
        "allow_register": get_bool("allow_register", False),
        "max_revisions_per_entry": get_int("max_revisions_per_entry", 50),
        "trash_retain_days": get_int("trash_retain_days", 90),
        "access_token_expire_hours": get_int("access_token_expire_hours", 24 * 14),
    }


def update_settings(payload: dict[str, Any], db: Session) -> dict[str, Any]:
    allowed = set(DEFAULTS.keys())
    for key, value in payload.items():
        if key not in allowed:
            continue
        if isinstance(value, bool):
            raw = "true" if value else "false"
        else:
            raw = str(value).strip()
        row = db.scalar(select(AppSetting).where(AppSetting.key == key))
        if row:
            row.value = raw
            db.add(row)
        else:
            db.add(AppSetting(key=key, value=raw))
    db.commit()
    refresh_cache(db)
    return admin_settings()
