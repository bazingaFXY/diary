"""MySQL metadata backup helpers.

Diary Markdown / attachments live on disk under data/users/ (already on RAID).
These backups only dump the MySQL side (users, entry indexes, moods/tags, settings).
"""

from __future__ import annotations

import gzip
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlparse

from app import storage
from app.config import get_settings

KEEP_BACKUPS = 20


def backups_dir() -> Path:
    path = storage.data_root() / "backups" / "mysql"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _parse_database_url(url: str) -> dict:
    # mysql+pymysql://user:pass@host:3306/db?charset=utf8mb4
    cleaned = url.replace("mysql+pymysql://", "mysql://", 1).replace("mysql+mysqldb://", "mysql://", 1)
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"mysql", "mariadb"}:
        raise ValueError("DATABASE_URL must be a MySQL URL")
    db = (parsed.path or "").lstrip("/")
    if not db:
        raise ValueError("DATABASE_URL missing database name")
    return {
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "host": parsed.hostname or "127.0.0.1",
        "port": str(parsed.port or 3306),
        "database": db.split("?")[0],
    }


def create_mysql_backup() -> dict:
    """Run mysqldump and store a gzipped SQL file under data/backups/mysql/."""
    cfg = _parse_database_url(get_settings().database_url)
    mysqldump = shutil.which("mysqldump")
    if not mysqldump:
        raise RuntimeError("容器/主机未找到 mysqldump，请安装 mysql-client")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_path = backups_dir() / f"diary-{cfg['database']}-{stamp}.sql.gz"
    env = os.environ.copy()
    if cfg["password"]:
        env["MYSQL_PWD"] = cfg["password"]

    cmd = [
        mysqldump,
        "-h",
        cfg["host"],
        "-P",
        cfg["port"],
        "-u",
        cfg["user"],
        "--single-transaction",
        "--routines",
        "--triggers",
        "--default-character-set=utf8mb4",
        cfg["database"],
    ]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    assert proc.stdout is not None
    with gzip.open(out_path, "wb") as gz:
        shutil.copyfileobj(proc.stdout, gz)
    _, err = proc.communicate()
    if proc.returncode != 0:
        out_path.unlink(missing_ok=True)
        raise RuntimeError((err or b"mysqldump failed").decode("utf-8", errors="replace")[:500])

    _prune_old_backups()
    return {
        "path": str(out_path.relative_to(storage.data_root())),
        "bytes": out_path.stat().st_size,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database": cfg["database"],
    }


def list_mysql_backups(limit: int = 20) -> list[dict]:
    rows = []
    for path in sorted(backups_dir().glob("diary-*.sql.gz"), reverse=True):
        rows.append(
            {
                "name": path.name,
                "path": str(path.relative_to(storage.data_root())),
                "bytes": path.stat().st_size,
                "mtime": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
            }
        )
        if len(rows) >= limit:
            break
    return rows


def _prune_old_backups() -> None:
    files = sorted(backups_dir().glob("diary-*.sql.gz"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[KEEP_BACKUPS:]:
        old.unlink(missing_ok=True)


SAFE_BACKUP_NAME = re.compile(r"^diary-[A-Za-z0-9._-]+\.sql\.gz$")


def backup_file(name: str) -> Path:
    if not SAFE_BACKUP_NAME.match(name or ""):
        raise ValueError("invalid backup name")
    path = backups_dir() / name
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(name)
    return path
