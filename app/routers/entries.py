from __future__ import annotations

import json
import re
import tempfile
import uuid
import zipfile
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from app.auth import get_current_user, get_current_user_flexible
from app.db import get_db
from app.logging_setup import audit
from app.meta_utils import (
    MOODS,
    moods_list,
    moods_match,
    normalize_moods,
    normalize_tags,
    tags_list,
    tags_match,
)
from app.models import Entry, EntryAttachment, EntryRevision, User
from app.runtime_settings import get_int
from app.schemas import (
    AttachmentOut,
    CalendarOut,
    DayEntryItem,
    DiaryStatsOut,
    EntryListItem,
    EntryOut,
    EntryUpsertIn,
    ImportResult,
    MetaOptionsOut,
    RevisionOut,
    StarIn,
    TagStat,
    YearCalendarOut,
    YearCount,
)
from app import storage

router = APIRouter(prefix="/api/entries", tags=["entries"])

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:\.md)?$")
DATE_ID_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[_-](\d+))?\.md$")
MAX_UPLOAD_BYTES = 300 * 1024 * 1024
MAX_IMPORT_BYTES = 2 * 1024 * 1024 * 1024  # zip may contain several large attachments
CHUNK_SIZE = 1024 * 1024


def _attachment_out(entry: Entry, att: EntryAttachment) -> AttachmentOut:
    ctype = att.content_type or ""
    return AttachmentOut(
        id=att.id,
        original_name=att.original_name,
        content_type=ctype,
        size=att.size,
        url=f"/api/entries/{entry.id}/files/{att.id}",
        created_at=att.created_at,
        is_image=ctype.startswith("image/"),
    )


def _load_content(username: str, entry: Entry) -> str:
    content = storage.read_entry(username, entry.entry_date, entry.id)
    if content:
        return content
    return entry.content_md or ""


def is_date_like_title(title: str, entry_date: date) -> bool:
    t = (title or "").strip()
    if not t:
        return False
    iso = entry_date.isoformat()
    if t == iso:
        return True
    pretty = f"{entry_date.year}年{entry_date.month}月{entry_date.day}日"
    if t == pretty:
        return True
    compact = t.replace(".", "-").replace("/", "-")
    return compact == iso


def _entry_label(entry: Entry, index: int | None = None) -> str:
    """Real title only. Empty string means UI should show date (timeline) or「日志」(calendar)."""
    title = (entry.title or "").strip()
    if title and not is_date_like_title(title, entry.entry_date):
        return title
    if index is not None and index > 1:
        return f"日志 {index}"
    return ""


def _to_out(username: str, entry: Entry) -> EntryOut:
    content = _load_content(username, entry)
    atts = [_attachment_out(entry, a) for a in entry.attachments]
    return EntryOut(
        id=entry.id,
        entry_date=entry.entry_date,
        title=entry.title,
        content_md=content,
        is_starred=entry.is_starred,
        moods=moods_list(entry.mood),
        tags=tags_list(entry.tags),
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        deleted_at=entry.deleted_at,
        has_content=bool(content.strip()),
        attachments=atts,
    )


def _apply_content(username: str, entry: Entry, content: str) -> None:
    storage.write_entry(username, entry.entry_date, entry.id, content or "")
    entry.preview = storage.make_preview(content or "")
    entry.has_content = bool((content or "").strip())
    entry.content_md = None


def _next_version(db: Session, entry_id: int) -> int:
    current = db.scalar(
        select(func.max(EntryRevision.version)).where(EntryRevision.entry_id == entry_id)
    )
    return int(current or 0) + 1


def _add_revision(db: Session, username: str, entry: Entry, content: str) -> None:
    version = _next_version(db, entry.id)
    rev = EntryRevision(
        entry_id=entry.id,
        version=version,
        title=entry.title,
        content_md=None,
    )
    db.add(rev)
    db.flush()
    storage.write_revision(username, entry.entry_date, entry.id, version, content or "")

    keep = get_int("max_revisions_per_entry", 50)
    old_rows = db.scalars(
        select(EntryRevision)
        .where(EntryRevision.entry_id == entry.id)
        .order_by(EntryRevision.version.desc())
        .offset(keep)
    ).all()
    for old in old_rows:
        storage.delete_revision(username, entry.entry_date, entry.id, old.version)
        db.delete(old)


def _delete_entry_fully(db: Session, username: str, entry: Entry) -> None:
    storage.delete_entry_files(username, entry.entry_date, entry.id)
    db.delete(entry)


def _get_owned_entry(db: Session, user: User, entry_id: int) -> Entry:
    entry = db.scalar(select(Entry).where(Entry.id == entry_id, Entry.user_id == user.id))
    if not entry:
        raise HTTPException(status_code=404, detail="日记不存在")
    return entry


def _create_entry(db: Session, user: User, entry_date: date, title: str | None = None) -> Entry:
    entry = Entry(
        user_id=user.id,
        entry_date=entry_date,
        title=title,
        content_md=None,
        preview="",
        has_content=False,
        tags="",
    )
    db.add(entry)
    db.flush()
    storage.write_entry(user.username, entry_date, entry.id, "")
    return entry


def _snippet(text: str, needle: str, n: int = 140) -> str:
    low = text.lower()
    idx = low.find(needle.lower())
    if idx < 0:
        return storage.make_preview(text, n)
    start = max(0, idx - 40)
    end = min(len(text), idx + len(needle) + 80)
    chunk = text[start:end].replace("\n", " ")
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    return prefix + chunk + suffix


@router.get("/meta", response_model=MetaOptionsOut)
def meta_options(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MetaOptionsOut:
    rows = db.scalars(
        select(Entry).where(Entry.user_id == user.id, Entry.deleted_at.is_(None))
    ).all()
    counts: dict[str, int] = {}
    custom_moods: dict[str, str] = {}
    for e in rows:
        for t in tags_list(e.tags):
            counts[t] = counts.get(t, 0) + 1
        for m in moods_list(e.mood):
            if m not in {k for k, _ in MOODS}:
                custom_moods[m.lower()] = m
    tag_stats = [TagStat(tag=k, count=v) for k, v in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
    moods = [{"key": k, "label": lab} for k, lab in MOODS]
    moods.extend(
        {"key": v, "label": v}
        for _, v in sorted(custom_moods.items(), key=lambda x: x[1])
    )
    return MetaOptionsOut(moods=moods, tags=tag_stats)


@router.get("/calendar", response_model=CalendarOut)
def calendar(
    year: int = Query(..., ge=1970, le=2100),
    month: int = Query(..., ge=1, le=12),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CalendarOut:
    start = date(year, month, 1)
    end = date(year, month, monthrange(year, month)[1])
    rows = db.execute(
        select(Entry.entry_date, Entry.is_starred, Entry.has_content, Entry.mood).where(
            Entry.user_id == user.id,
            Entry.deleted_at.is_(None),
            Entry.entry_date >= start,
            Entry.entry_date <= end,
        )
    ).all()
    by_day: dict[int, dict] = {}
    for entry_date, is_starred, has_content, mood in rows:
        cur = by_day.get(entry_date.day)
        if not cur:
            by_day[entry_date.day] = {
                "day": entry_date.day,
                "has_content": bool(has_content),
                "is_starred": bool(is_starred),
                "count": 1,
                "moods": moods_list(mood),
            }
        else:
            cur["count"] += 1
            cur["has_content"] = cur["has_content"] or bool(has_content)
            cur["is_starred"] = cur["is_starred"] or bool(is_starred)
            for m in moods_list(mood):
                if m not in cur["moods"]:
                    cur["moods"].append(m)
    days = [by_day[d] for d in sorted(by_day)]
    return CalendarOut(year=year, month=month, days=days)


@router.get("/calendar/year", response_model=YearCalendarOut)
def calendar_year(
    year: int = Query(..., ge=1970, le=2100),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> YearCalendarOut:
    start = date(year, 1, 1)
    end = date(year, 12, 31)
    rows = db.execute(
        select(Entry.entry_date, Entry.is_starred, Entry.has_content, Entry.mood).where(
            Entry.user_id == user.id,
            Entry.deleted_at.is_(None),
            Entry.entry_date >= start,
            Entry.entry_date <= end,
        )
    ).all()
    by_key: dict[tuple[int, int], dict] = {}
    for entry_date, is_starred, has_content, mood in rows:
        key = (entry_date.month, entry_date.day)
        cur = by_key.get(key)
        if not cur:
            by_key[key] = {
                "month": entry_date.month,
                "day": entry_date.day,
                "has_content": bool(has_content),
                "is_starred": bool(is_starred),
                "count": 1,
                "moods": moods_list(mood),
            }
        else:
            cur["count"] += 1
            cur["has_content"] = cur["has_content"] or bool(has_content)
            cur["is_starred"] = cur["is_starred"] or bool(is_starred)
            for m in moods_list(mood):
                if m not in cur["moods"]:
                    cur["moods"].append(m)
    days = [by_key[k] for k in sorted(by_key)]
    return YearCalendarOut(year=year, days=days)


@router.get("/stats", response_model=DiaryStatsOut)
def diary_stats(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DiaryStatsOut:
    rows = db.execute(
        select(Entry.entry_date, Entry.is_starred).where(
            Entry.user_id == user.id,
            Entry.deleted_at.is_(None),
            Entry.has_content.is_(True),
        )
    ).all()
    by_year: dict[int, dict[str, int]] = {}
    starred_total = 0
    for entry_date, is_starred in rows:
        y = entry_date.year
        item = by_year.setdefault(y, {"count": 0, "starred": 0})
        item["count"] += 1
        if is_starred:
            item["starred"] += 1
            starred_total += 1
    years = sorted(by_year)
    return DiaryStatsOut(
        earliest_year=years[0] if years else None,
        latest_year=years[-1] if years else None,
        total=len(rows),
        starred=starred_total,
        by_year=[
            YearCount(year=y, count=by_year[y]["count"], starred=by_year[y]["starred"])
            for y in years
        ],
    )


@router.get("", response_model=list[EntryListItem])
def list_entries(
    starred: bool | None = None,
    trash: bool = False,
    q: str | None = None,
    tag: str | None = None,
    mood: str | None = None,
    date_from: date | None = Query(None, alias="from"),
    date_to: date | None = Query(None, alias="to"),
    limit: int = Query(200, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[EntryListItem]:
    cond = [Entry.user_id == user.id]
    if trash:
        cond.append(Entry.deleted_at.is_not(None))
    else:
        cond.append(Entry.deleted_at.is_(None))
        if not (q or tag or mood):
            cond.append(Entry.has_content.is_(True))
    if starred is True:
        cond.append(Entry.is_starred.is_(True))
    if date_from:
        cond.append(Entry.entry_date >= date_from)
    if date_to:
        cond.append(Entry.entry_date <= date_to)

    order = Entry.deleted_at.desc() if trash else Entry.entry_date.desc()
    needle = (q or "").strip()
    tag_f = (tag or "").strip()
    searching = bool(needle or tag_f or mood)

    # Browsing (no search filters): SQL page is enough.
    if not searching:
        rows = db.scalars(
            select(Entry)
            .where(and_(*cond))
            .order_by(order, Entry.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [
            EntryListItem(
                id=e.id,
                entry_date=e.entry_date,
                title=e.title,
                is_starred=e.is_starred,
                moods=moods_list(e.mood),
                tags=tags_list(e.tags),
                updated_at=e.updated_at,
                preview=e.preview or "",
                deleted_at=e.deleted_at,
                snippet=None,
                has_content=bool(e.has_content),
                label=_entry_label(e),
            )
            for e in rows
        ]

    # Search: return ALL matches (no pagination). Speed: hit title/tags/mood/preview
    # in MySQL metadata first; only open Markdown files when needed.
    rows = db.scalars(select(Entry).where(and_(*cond)).order_by(order, Entry.id.desc())).all()
    items: list[EntryListItem] = []
    needle_l = needle.lower()
    for e in rows:
        if tag_f and not tags_match(e.tags, tag_f):
            continue
        if mood and not moods_match(e.mood, mood):
            continue
        preview = e.preview or ""
        snippet = None
        if needle:
            title = e.title or ""
            meta_hay = f"{title}\n{e.tags}\n{e.mood or ''}\n{preview}"
            if needle_l in meta_hay.lower():
                snippet = _snippet(preview or title, needle)
            else:
                body = _load_content(user.username, e)
                if needle_l not in body.lower():
                    continue
                snippet = _snippet(body or title, needle)
        items.append(
            EntryListItem(
                id=e.id,
                entry_date=e.entry_date,
                title=e.title,
                is_starred=e.is_starred,
                moods=moods_list(e.mood),
                tags=tags_list(e.tags),
                updated_at=e.updated_at,
                preview=preview,
                deleted_at=e.deleted_at,
                snippet=snippet,
                has_content=bool(e.has_content),
                label=_entry_label(e),
            )
        )
    return items


@router.get("/by-date/{entry_date}/list", response_model=list[DayEntryItem])
def list_by_date(
    entry_date: date,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[DayEntryItem]:
    rows = db.scalars(
        select(Entry)
        .where(
            Entry.user_id == user.id,
            Entry.entry_date == entry_date,
            Entry.deleted_at.is_(None),
        )
        .order_by(Entry.updated_at.desc(), Entry.id.desc())
    ).all()
    out: list[DayEntryItem] = []
    for i, e in enumerate(rows, start=1):
        out.append(
            DayEntryItem(
                id=e.id,
                entry_date=e.entry_date,
                title=e.title,
                preview=e.preview or "",
                is_starred=e.is_starred,
                moods=moods_list(e.mood),
                tags=tags_list(e.tags),
                updated_at=e.updated_at,
                has_content=bool(e.has_content),
                label=_entry_label(e, i),
            )
        )
    return out


def _ensure_multi_day_titles(db: Session, user: User, entry_date: date) -> None:
    """When a day has 2+ entries, auto-fill blank titles as 日志 1 / 日志 2 / ..."""
    rows = db.scalars(
        select(Entry)
        .where(
            Entry.user_id == user.id,
            Entry.entry_date == entry_date,
            Entry.deleted_at.is_(None),
        )
        .order_by(Entry.id.asc())
    ).all()
    if len(rows) < 2:
        return
    for i, e in enumerate(rows, start=1):
        auto = f"日志 {i}"
        cur = (e.title or "").strip()
        # Keep custom titles; only fill blanks or previous auto 日志/日记 N names
        if not cur or re.fullmatch(r"(?:日志|日记)\s*\d+", cur):
            if e.title != auto:
                e.title = auto
                db.add(e)


@router.post("/by-date/{entry_date}", response_model=EntryOut)
def create_by_date(
    entry_date: date,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    existing = db.scalars(
        select(Entry).where(
            Entry.user_id == user.id,
            Entry.entry_date == entry_date,
            Entry.deleted_at.is_(None),
        )
    ).all()
    next_n = len(existing) + 1
    # First entry stays untitled (calendar shows「日志」, timeline shows date only).
    # From the 2nd on, auto-name so siblings are distinguishable.
    title = f"日志 {next_n}" if next_n >= 2 else None
    entry = _create_entry(db, user, entry_date, title=title)
    _ensure_multi_day_titles(db, user, entry_date)
    db.commit()
    db.refresh(entry)
    audit(
        "entry_create",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry_date.isoformat(),
        title=entry.title or "",
    )
    return _to_out(user.username, entry)


@router.get("/export")
def export_entries(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    rows = db.scalars(
        select(Entry)
        .where(Entry.user_id == user.id, Entry.deleted_at.is_(None))
        .order_by(Entry.entry_date.asc(), Entry.id.asc())
    ).all()
    meta: dict = {
        "username": user.username,
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "entries": {},
    }
    day_totals = Counter(e.entry_date for e in rows)
    day_counts: dict[str, int] = {}
    tmp = tempfile.NamedTemporaryFile(prefix="diary-export-", suffix=".zip", delete=False)
    tmp_path = Path(tmp.name)
    tmp.close()
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for e in rows:
                content = _load_content(user.username, e)
                day_key = e.entry_date.isoformat()
                n = day_counts.get(day_key, 0) + 1
                day_counts[day_key] = n
                # Keep single-entry days as YYYY-MM-DD.md for simple backups;
                # multi-entry days use YYYY-MM-DD__N.md
                if day_totals[e.entry_date] == 1:
                    name = f"entries/{day_key}.md"
                else:
                    name = f"entries/{day_key}__{n}.md"
                zf.writestr(name, content)
                meta["entries"][Path(name).name] = {
                    "id": e.id,
                    "entry_date": day_key,
                    "title": e.title,
                    "is_starred": e.is_starred,
                    "moods": moods_list(e.mood),
                    "tags": tags_list(e.tags),
                }
                for att in e.attachments:
                    path = storage.file_path(user.username, e.entry_date, e.id, att.stored_name)
                    if not path.exists():
                        path = storage.legacy_files_dir(user.username, e.entry_date) / att.stored_name
                    if path.exists():
                        zf.write(path, f"files/{day_key}/{e.id}/{att.original_name}")
            zf.writestr("meta.json", json.dumps(meta, ensure_ascii=False, indent=2))
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    filename = f"diary-{user.username}-{date.today().isoformat()}.zip"
    audit(
        "export",
        user_id=user.id,
        username=user.username,
        entry_count=len(rows),
        bytes=tmp_path.stat().st_size,
        filename=filename,
    )
    return FileResponse(
        tmp_path,
        media_type="application/zip",
        filename=filename,
        background=BackgroundTask(lambda p=tmp_path: p.unlink(missing_ok=True)),
    )


@router.post("/import", response_model=ImportResult)
async def import_entries(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ImportResult:
    imported = 0
    skipped = 0
    errors: list[str] = []
    fname = (file.filename or "").lower()
    tmp = tempfile.NamedTemporaryFile(prefix="diary-import-", suffix=Path(fname).suffix or ".bin", delete=False)
    tmp_path = Path(tmp.name)
    size = 0
    try:
        while True:
            chunk = await file.read(CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_IMPORT_BYTES:
                raise HTTPException(status_code=400, detail="导入文件过大")
            tmp.write(chunk)
        tmp.close()

        def upsert_md(entry_date: date, content: str, meta: dict | None = None, force_new: bool = False) -> None:
            nonlocal imported
            entry = None
            if not force_new:
                entry = db.scalar(
                    select(Entry)
                    .where(
                        Entry.user_id == user.id,
                        Entry.entry_date == entry_date,
                        Entry.deleted_at.is_(None),
                        Entry.has_content.is_(False),
                    )
                    .order_by(Entry.id.asc())
                    .limit(1)
                )
            if not entry:
                entry = _create_entry(db, user, entry_date)
            _apply_content(user.username, entry, content)
            if meta:
                if "moods" in meta or "mood" in meta:
                    try:
                        entry.mood = normalize_moods(meta.get("moods", meta.get("mood")))
                    except ValueError:
                        pass
                if "tags" in meta:
                    entry.tags = normalize_tags(meta.get("tags"))
                if meta.get("is_starred") is not None:
                    entry.is_starred = bool(meta.get("is_starred"))
                if meta.get("title"):
                    entry.title = str(meta.get("title"))[:200]
            else:
                entry.title = entry.title or entry_date.isoformat()
            _add_revision(db, user.username, entry, content)
            imported += 1

        if fname.endswith(".zip"):
            with zipfile.ZipFile(tmp_path) as zf:
                meta_map: dict = {}
                if "meta.json" in zf.namelist():
                    try:
                        meta_map = json.loads(zf.read("meta.json").decode("utf-8")).get("entries") or {}
                    except Exception as e:
                        errors.append(f"meta.json 解析失败: {e}")
                by_date_files: dict[str, list[tuple[str, bytes]]] = {}
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    base = Path(info.filename).name
                    m = DATE_ID_RE.match(base)
                    if not m or not base.endswith(".md"):
                        continue
                    by_date_files.setdefault(m.group(1), []).append((base, zf.read(info)))
                for day, files in by_date_files.items():
                    try:
                        d = date.fromisoformat(day)
                    except ValueError:
                        errors.append(f"跳过无效日期: {day}")
                        continue
                    files_sorted = sorted(files, key=lambda x: x[0])
                    for i, (base, payload) in enumerate(files_sorted):
                        content = payload.decode("utf-8", errors="replace")
                        meta = meta_map.get(base) or meta_map.get(day) or meta_map.get(f"{day}.md")
                        upsert_md(d, content, meta, force_new=(i > 0))
        elif fname.endswith(".md"):
            base = Path(file.filename or "").name
            m = DATE_ID_RE.match(base)
            if not m:
                raise HTTPException(status_code=400, detail="Markdown 文件名需为 YYYY-MM-DD.md")
            d = date.fromisoformat(m.group(1))
            upsert_md(d, tmp_path.read_text(encoding="utf-8", errors="replace"))
        else:
            raise HTTPException(status_code=400, detail="仅支持 .zip 或 YYYY-MM-DD.md")
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"导入失败: {e}") from e
    finally:
        try:
            tmp.close()
        except Exception:
            pass
        tmp_path.unlink(missing_ok=True)

    if imported == 0 and not errors:
        skipped = 1
    audit(
        "import",
        user_id=user.id,
        username=user.username,
        filename=file.filename or "",
        bytes=size,
        imported=imported,
        skipped=skipped,
        errors=len(errors),
    )
    return ImportResult(imported=imported, skipped=skipped, errors=errors)


# ---- Compatibility shims for single-entry-by-date clients ----

@router.get("/by-date/{entry_date}", response_model=EntryOut)
def get_by_date_compat(
    entry_date: date,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    entry = db.scalar(
        select(Entry)
        .where(
            Entry.user_id == user.id,
            Entry.entry_date == entry_date,
            Entry.deleted_at.is_(None),
        )
        .order_by(Entry.updated_at.desc(), Entry.id.desc())
        .limit(1)
    )
    if not entry:
        return EntryOut(
            id=0,
            entry_date=entry_date,
            title=None,
            content_md="",
            is_starred=False,
            moods=[],
            tags=[],
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
            deleted_at=None,
            has_content=False,
            attachments=[],
        )
    return _to_out(user.username, entry)


@router.put("/by-date/{entry_date}", response_model=EntryOut)
def upsert_by_date_compat(
    entry_date: date,
    body: EntryUpsertIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    """Prefer updating the newest active entry; create if none. Avoids overwriting siblings."""
    entry = db.scalar(
        select(Entry)
        .where(
            Entry.user_id == user.id,
            Entry.entry_date == entry_date,
            Entry.deleted_at.is_(None),
        )
        .order_by(Entry.updated_at.desc(), Entry.id.desc())
        .limit(1)
    )
    if not entry:
        entry = _create_entry(db, user, entry_date, title=body.title)
        db.commit()
        db.refresh(entry)
    return update_entry(entry.id, body, user, db)


@router.get("/{entry_id}", response_model=EntryOut)
def get_entry(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    # Allow reading trash items so the recycle bin can show full content.
    entry = _get_owned_entry(db, user, entry_id)
    return _to_out(user.username, entry)


@router.put("/{entry_id}", response_model=EntryOut)
def update_entry(
    entry_id: int,
    body: EntryUpsertIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    entry = _get_owned_entry(db, user, entry_id)
    content = body.content_md if body.content_md is not None else ""
    title = body.title
    name = user.username

    try:
        mood = normalize_moods(body.moods if body.moods is not None else body.mood)
    except ValueError:
        raise HTTPException(status_code=400, detail="无效情绪") from None
    tags_val = normalize_tags(body.tags)

    revived = False
    if entry.deleted_at is not None:
        if not (content or "").strip():
            raise HTTPException(status_code=409, detail="该日记在回收站中，请先恢复后再编辑")
        entry.deleted_at = None
        revived = True

    old = _load_content(name, entry)
    title_changed = False
    if title is not None:
        new_title = (title or "").strip() or None
        if new_title and is_date_like_title(new_title, entry.entry_date):
            new_title = None
        title_changed = (entry.title or None) != new_title
    content_changed = old != content
    meta_changed = False
    if body.is_starred is not None and entry.is_starred != body.is_starred:
        entry.is_starred = body.is_starred
        meta_changed = True
    if entry.mood != mood:
        entry.mood = mood
        meta_changed = True
    if entry.tags != tags_val:
        entry.tags = tags_val
        meta_changed = True
    if title_changed:
        entry.title = new_title
        meta_changed = True
    if content_changed:
        _apply_content(name, entry, content)
        op = "revive" if revived else "update"
    elif meta_changed:
        entry.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        op = "meta_update"
    else:
        op = "noop"

    # Explicit save (create_revision=True) must still snapshot after autosave.
    # Autosave already wrote the live body, so content_changed is often false on
    # the subsequent manual Save / Ctrl+S — compare against the latest revision.
    if body.create_revision:
        last_ver = db.scalar(
            select(func.max(EntryRevision.version)).where(EntryRevision.entry_id == entry.id)
        )
        if last_ver is None:
            if (content or "").strip():
                _add_revision(db, name, entry, content)
                if op == "noop":
                    op = "revision"
        else:
            prev = storage.read_revision(name, entry.entry_date, entry.id, int(last_ver)) or ""
            if prev != (content or ""):
                _add_revision(db, name, entry, content)
                if op == "noop":
                    op = "revision"

    db.commit()
    db.refresh(entry)
    if op != "noop":
        audit(
            f"entry_{op}",
            user_id=user.id,
            username=name,
            entry_id=entry.id,
            entry_date=entry.entry_date.isoformat(),
            chars=len(content),
            has_content=bool(content.strip()),
            moods=mood or "",
            tags=tags_val or "",
            starred=entry.is_starred,
        )
    return _to_out(name, entry)


@router.patch("/{entry_id}/star", response_model=EntryOut)
def star_entry(
    entry_id: int,
    body: StarIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is not None:
        raise HTTPException(status_code=404, detail="日记在回收站中")
    entry.is_starred = body.is_starred
    db.commit()
    db.refresh(entry)
    audit(
        "entry_star",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry.entry_date.isoformat(),
        starred=body.is_starred,
    )
    return _to_out(user.username, entry)


@router.delete("/{entry_id}")
def soft_delete_entry(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is not None:
        raise HTTPException(status_code=404, detail="日记不存在")
    entry.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
    db.commit()
    audit(
        "entry_delete",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry.entry_date.isoformat(),
    )
    return {"ok": True}


@router.post("/{entry_id}/restore", response_model=EntryOut)
def restore_entry(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is None:
        raise HTTPException(status_code=404, detail="回收站中没有该日记")
    entry.deleted_at = None
    db.commit()
    db.refresh(entry)
    audit(
        "entry_restore",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry.entry_date.isoformat(),
    )
    return _to_out(user.username, entry)


@router.delete("/{entry_id}/purge")
def purge_entry(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is None:
        raise HTTPException(status_code=404, detail="回收站中没有该日记")
    eid = entry.id
    edate = entry.entry_date.isoformat()
    _delete_entry_fully(db, user.username, entry)
    db.commit()
    audit(
        "entry_purge",
        user_id=user.id,
        username=user.username,
        entry_id=eid,
        entry_date=edate,
    )
    return {"ok": True}


@router.get("/{entry_id}/revisions", response_model=list[RevisionOut])
def list_revisions(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RevisionOut]:
    entry = _get_owned_entry(db, user, entry_id)
    rows = db.scalars(
        select(EntryRevision)
        .where(EntryRevision.entry_id == entry.id)
        .order_by(EntryRevision.version.desc())
    ).all()
    out = []
    for r in rows:
        content = storage.read_revision(user.username, entry.entry_date, entry.id, r.version)
        if not content and r.content_md:
            content = r.content_md
        out.append(
            RevisionOut(
                id=r.id,
                version=r.version,
                title=r.title,
                content_md=content,
                created_at=r.created_at,
            )
        )
    return out


@router.post("/{entry_id}/revisions/{version}/restore", response_model=EntryOut)
def restore_revision(
    entry_id: int,
    version: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EntryOut:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is not None:
        raise HTTPException(status_code=404, detail="日记在回收站中")
    rev = db.scalar(
        select(EntryRevision).where(
            EntryRevision.entry_id == entry.id, EntryRevision.version == version
        )
    )
    if not rev:
        raise HTTPException(status_code=404, detail="历史版本不存在")
    content = storage.read_revision(user.username, entry.entry_date, entry.id, version) or (
        rev.content_md or ""
    )
    entry.title = rev.title
    _apply_content(user.username, entry, content)
    _add_revision(db, user.username, entry, content)
    db.commit()
    db.refresh(entry)
    audit(
        "revision_restore",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry.entry_date.isoformat(),
        version=version,
        chars=len(content),
    )
    return _to_out(user.username, entry)


@router.get("/{entry_id}/files", response_model=list[AttachmentOut])
def list_files(
    entry_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[AttachmentOut]:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is not None:
        return []
    return [_attachment_out(entry, a) for a in entry.attachments]


@router.post("/{entry_id}/files", response_model=AttachmentOut)
async def upload_file(
    entry_id: int,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AttachmentOut:
    entry = _get_owned_entry(db, user, entry_id)
    if entry.deleted_at is not None:
        raise HTTPException(status_code=409, detail="请先恢复日记再上传附件")
    original = Path(file.filename or "file").name
    safe = re.sub(r"[^\w.\-()\u4e00-\u9fff]+", "_", original)[:180] or "file"
    ctype = (file.content_type or "application/octet-stream").split(";")[0].strip().lower()
    allowed_prefix = ("image/", "text/", "application/pdf", "application/zip", "application/json")
    if ctype != "application/octet-stream" and not ctype.startswith(allowed_prefix) and ctype not in {
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.ms-excel",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型: {ctype}")

    stored = f"{uuid.uuid4().hex}_{safe}"
    dest = storage.file_path(user.username, entry.entry_date, entry.id, stored)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    size = 0
    head = b""
    try:
        with part.open("wb") as out:
            while True:
                chunk = await file.read(CHUNK_SIZE)
                if not chunk:
                    break
                if len(head) < 16:
                    head += chunk[: 16 - len(head)]
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=400, detail="文件不能超过 300MB")
                out.write(chunk)
        if size == 0:
            raise HTTPException(status_code=400, detail="空文件")
        if ctype.startswith("image/"):
            is_img = (
                head.startswith(b"\x89PNG\r\n\x1a\n")
                or head.startswith(b"\xff\xd8\xff")
                or head.startswith(b"GIF87a")
                or head.startswith(b"GIF89a")
                or head.startswith(b"RIFF")
                or head.startswith(b"BM")
            )
            if not is_img:
                raise HTTPException(status_code=400, detail="图片内容无法识别")
        part.replace(dest)
    except Exception:
        part.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)
        raise

    att = EntryAttachment(
        entry_id=entry.id,
        original_name=original,
        stored_name=stored,
        content_type=ctype or "application/octet-stream",
        size=size,
    )
    db.add(att)
    db.commit()
    db.refresh(att)
    audit(
        "file_upload",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry.entry_date.isoformat(),
        file_id=att.id,
        filename=original,
        bytes=size,
        content_type=att.content_type,
    )
    return _attachment_out(entry, att)


@router.get("/{entry_id}/files/{file_id}")
def download_file(
    entry_id: int,
    file_id: int,
    user: User = Depends(get_current_user_flexible),
    db: Session = Depends(get_db),
) -> FileResponse:
    entry = _get_owned_entry(db, user, entry_id)
    att = db.scalar(
        select(EntryAttachment).where(
            EntryAttachment.id == file_id, EntryAttachment.entry_id == entry.id
        )
    )
    if not att:
        raise HTTPException(status_code=404, detail="附件不存在")
    path = storage.file_path(user.username, entry.entry_date, entry.id, att.stored_name)
    if not path.exists():
        legacy = storage.legacy_files_dir(user.username, entry.entry_date) / att.stored_name
        if legacy.exists():
            path = legacy
        else:
            raise HTTPException(status_code=404, detail="文件已丢失")
    return FileResponse(
        path,
        media_type=att.content_type or "application/octet-stream",
        filename=att.original_name,
    )


@router.delete("/{entry_id}/files/{file_id}")
def delete_file(
    entry_id: int,
    file_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    entry = _get_owned_entry(db, user, entry_id)
    att = db.scalar(
        select(EntryAttachment).where(
            EntryAttachment.id == file_id, EntryAttachment.entry_id == entry.id
        )
    )
    if not att:
        raise HTTPException(status_code=404, detail="附件不存在")
    path = storage.file_path(user.username, entry.entry_date, entry.id, att.stored_name)
    if path.exists():
        path.unlink()
    else:
        legacy = storage.legacy_files_dir(user.username, entry.entry_date) / att.stored_name
        if legacy.exists():
            legacy.unlink()
    filename = att.original_name
    size = att.size
    db.delete(att)
    db.commit()
    audit(
        "file_delete",
        user_id=user.id,
        username=user.username,
        entry_id=entry.id,
        entry_date=entry.entry_date.isoformat(),
        file_id=file_id,
        filename=filename,
        bytes=size,
    )
    return {"ok": True}


@router.post("/maintenance/purge-expired-trash")
def purge_expired_trash(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        days=get_int("trash_retain_days", 90)
    )
    rows = db.scalars(
        select(Entry).where(
            Entry.user_id == user.id,
            Entry.deleted_at.is_not(None),
            Entry.deleted_at < cutoff,
        )
    ).all()
    n = 0
    dates: list[str] = []
    for e in rows:
        dates.append(f"{e.entry_date.isoformat()}#{e.id}")
        _delete_entry_fully(db, user.username, e)
        n += 1
    db.commit()
    if n:
        audit(
            "trash_auto_purge",
            user_id=user.id,
            username=user.username,
            purged=n,
            dates=",".join(dates),
        )
    return {"purged": n}
