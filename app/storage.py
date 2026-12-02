from __future__ import annotations

import re
import shutil
from datetime import date
from pathlib import Path

from app.config import get_settings

_SAFE_USER = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def data_root() -> Path:
    root = Path(get_settings().data_dir)
    root.mkdir(parents=True, exist_ok=True)
    return root


def assert_safe_username(username: str) -> str:
    name = (username or "").strip()
    if not _SAFE_USER.match(name) or name in {".", ".."}:
        raise ValueError(f"unsafe username for filesystem: {username!r}")
    return name


def user_root(username: str) -> Path:
    return data_root() / "users" / assert_safe_username(username)


def legacy_entry_path(username: str, entry_date: date) -> Path:
    """Pre multi-entry layout: entries/YYYY-MM-DD.md"""
    return user_root(username) / "entries" / f"{entry_date.isoformat()}.md"


def entry_path(username: str, entry_date: date, entry_id: int) -> Path:
    return user_root(username) / "entries" / entry_date.isoformat() / f"{int(entry_id)}.md"


def legacy_revision_dir(username: str, entry_date: date) -> Path:
    return user_root(username) / "history" / entry_date.isoformat()


def revision_dir(username: str, entry_date: date, entry_id: int) -> Path:
    return user_root(username) / "history" / entry_date.isoformat() / str(int(entry_id))


def revision_path(username: str, entry_date: date, entry_id: int, version: int) -> Path:
    return revision_dir(username, entry_date, entry_id) / f"v{version}.md"


def legacy_revision_path(username: str, entry_date: date, version: int) -> Path:
    return legacy_revision_dir(username, entry_date) / f"v{version}.md"


def read_entry(username: str, entry_date: date, entry_id: int) -> str:
    path = entry_path(username, entry_date, entry_id)
    if path.exists():
        return path.read_text(encoding="utf-8")
    legacy = legacy_entry_path(username, entry_date)
    if legacy.exists():
        return legacy.read_text(encoding="utf-8")
    return ""


def write_entry(username: str, entry_date: date, entry_id: int, content: str) -> None:
    path = entry_path(username, entry_date, entry_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content or "", encoding="utf-8")
    # Never delete legacy flat files here — migrate_entry_to_id_layout copies safely.


def legacy_files_dir(username: str, entry_date: date) -> Path:
    return user_root(username) / "files" / entry_date.isoformat()


def files_dir(username: str, entry_date: date, entry_id: int) -> Path:
    return user_root(username) / "files" / entry_date.isoformat() / str(int(entry_id))


def file_path(username: str, entry_date: date, entry_id: int, stored_name: str) -> Path:
    return files_dir(username, entry_date, entry_id) / stored_name


def delete_entry_files(username: str, entry_date: date, entry_id: int) -> None:
    """Delete only this entry's files. Never touch data/logs or sibling entries."""
    path = entry_path(username, entry_date, entry_id)
    if path.exists():
        path.unlink()
        try:
            path.parent.rmdir()
        except OSError:
            pass
    # Do NOT delete legacy flat YYYY-MM-DD.md here — another entry may still need it
    # until migration finishes; migration moves it safely once.

    rev = revision_dir(username, entry_date, entry_id)
    if rev.exists():
        shutil.rmtree(rev)

    files = files_dir(username, entry_date, entry_id)
    if files.exists():
        shutil.rmtree(files)


def read_revision(username: str, entry_date: date, entry_id: int, version: int) -> str:
    path = revision_path(username, entry_date, entry_id, version)
    if path.exists():
        return path.read_text(encoding="utf-8")
    legacy = legacy_revision_path(username, entry_date, version)
    if legacy.exists():
        return legacy.read_text(encoding="utf-8")
    return ""


def write_revision(username: str, entry_date: date, entry_id: int, version: int, content: str) -> None:
    path = revision_path(username, entry_date, entry_id, version)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content or "", encoding="utf-8")


def delete_revision(username: str, entry_date: date, entry_id: int, version: int) -> None:
    path = revision_path(username, entry_date, entry_id, version)
    if path.exists():
        path.unlink()
    legacy = legacy_revision_path(username, entry_date, version)
    if legacy.exists():
        legacy.unlink()


def rename_user(old_username: str, new_username: str) -> None:
    old = user_root(old_username)
    new = user_root(new_username)
    if old == new:
        return
    if not old.exists():
        return
    if new.exists():
        raise FileExistsError(f"user data dir already exists: {new}")
    new.parent.mkdir(parents=True, exist_ok=True)
    old.rename(new)


def make_preview(text: str, n: int = 120) -> str:
    one = " ".join((text or "").strip().split())
    return one[:n] + ("…" if len(one) > n else "")


def migrate_entry_to_id_layout(username: str, entry_date: date, entry_id: int) -> None:
    """Copy legacy flat date files into per-entry-id folders. Never delete until copy OK."""
    eid = int(entry_id)
    new_entry = entry_path(username, entry_date, eid)
    legacy = legacy_entry_path(username, entry_date)
    if not new_entry.exists() and legacy.exists():
        new_entry.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, new_entry)
        # Only remove legacy after successful copy AND destination is readable
        if new_entry.exists() and new_entry.stat().st_size == legacy.stat().st_size:
            try:
                legacy.unlink()
            except OSError:
                pass

    new_rev = revision_dir(username, entry_date, eid)
    leg_rev = legacy_revision_dir(username, entry_date)
    if leg_rev.exists() and not new_rev.exists():
        flat_versions = [p for p in leg_rev.iterdir() if p.is_file() and p.name.startswith("v")]
        id_subdirs = [p for p in leg_rev.iterdir() if p.is_dir() and p.name.isdigit()]
        if flat_versions and not id_subdirs:
            new_rev.mkdir(parents=True, exist_ok=True)
            for p in flat_versions:
                dest = new_rev / p.name
                shutil.copy2(p, dest)
                if dest.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
            try:
                if not any(leg_rev.iterdir()):
                    leg_rev.rmdir()
            except OSError:
                pass

    new_files = files_dir(username, entry_date, eid)
    leg_files = legacy_files_dir(username, entry_date)
    if leg_files.exists() and not new_files.exists():
        flat_files = [p for p in leg_files.iterdir() if p.is_file()]
        id_subdirs = [p for p in leg_files.iterdir() if p.is_dir() and p.name.isdigit()]
        if flat_files and not id_subdirs:
            new_files.mkdir(parents=True, exist_ok=True)
            for p in flat_files:
                dest = new_files / p.name
                shutil.copy2(p, dest)
                if dest.exists():
                    try:
                        p.unlink()
                    except OSError:
                        pass
            try:
                if not any(leg_files.iterdir()):
                    leg_files.rmdir()
            except OSError:
                pass


def _move_tree(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dst / item.name
        if item.is_dir():
            _move_tree(item, target)
            try:
                item.rmdir()
            except OSError:
                pass
        else:
            if target.exists():
                item.unlink()
            else:
                item.rename(target)


def relocate_legacy_layout(user_id_to_username: dict[int, str]) -> None:
    """
    Migrate old layouts into per-user trees:

      data/entries/{uid}/...     -> data/users/{name}/entries/...
      data/revisions/{uid}/...   -> data/users/{name}/history/...
    """
    root = data_root()
    users_dir = root / "users"
    users_dir.mkdir(parents=True, exist_ok=True)

    legacy_entries = root / "entries"
    if legacy_entries.exists():
        for uid_dir in legacy_entries.iterdir():
            if not uid_dir.is_dir():
                continue
            try:
                uid = int(uid_dir.name)
            except ValueError:
                continue
            username = user_id_to_username.get(uid)
            if not username:
                continue
            _move_tree(uid_dir, user_root(username) / "entries")
            try:
                uid_dir.rmdir()
            except OSError:
                pass
        try:
            legacy_entries.rmdir()
        except OSError:
            pass

    legacy_revs = root / "revisions"
    if legacy_revs.exists():
        for uid_dir in legacy_revs.iterdir():
            if not uid_dir.is_dir():
                continue
            try:
                uid = int(uid_dir.name)
            except ValueError:
                continue
            username = user_id_to_username.get(uid)
            if not username:
                continue
            _move_tree(uid_dir, user_root(username) / "history")
            try:
                uid_dir.rmdir()
            except OSError:
                pass
        try:
            legacy_revs.rmdir()
        except OSError:
            pass

    import_dir = root / "import"
    if import_dir.exists():
        shutil.rmtree(import_dir)
