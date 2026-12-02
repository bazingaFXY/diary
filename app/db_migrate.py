from sqlalchemy import inspect, select, text

from app.db import SessionLocal, engine
from app.models import Entry, User
from app import storage


def ensure_schema() -> None:
    """Add columns for existing installs, migrate body blobs to files, seed first admin."""
    print("[migrate] ensure_schema start", flush=True)
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if "users" not in tables:
        print("[migrate] no users table yet", flush=True)
        return

    cols = {c["name"] for c in insp.get_columns("users")}
    with engine.begin() as conn:
        if "role" not in cols:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'user'")
            )
        if "is_active" not in cols:
            conn.execute(
                text("ALTER TABLE users ADD COLUMN is_active TINYINT(1) NOT NULL DEFAULT 1")
            )

    if "entries" in tables:
        entry_cols = {c["name"] for c in insp.get_columns("entries")}
        entry_indexes = {ix["name"] for ix in insp.get_indexes("entries")}
        # unique constraints may show up as indexes
        with engine.begin() as conn:
            if "preview" not in entry_cols:
                print("[migrate] add entries.preview", flush=True)
                conn.execute(
                    text("ALTER TABLE entries ADD COLUMN preview VARCHAR(255) NOT NULL DEFAULT ''")
                )
            if "has_content" not in entry_cols:
                print("[migrate] add entries.has_content", flush=True)
                conn.execute(
                    text(
                        "ALTER TABLE entries ADD COLUMN has_content TINYINT(1) NOT NULL DEFAULT 0"
                    )
                )
            if "ix_entries_has_content" not in entry_indexes and "has_content" in (
                entry_cols | {"has_content"}
            ):
                try:
                    conn.execute(
                        text("CREATE INDEX ix_entries_has_content ON entries (has_content)")
                    )
                except Exception as e:
                    print(f"[migrate] index skip/warn: {e}", flush=True)
            conn.execute(text("ALTER TABLE entries MODIFY COLUMN content_md LONGTEXT NULL"))
            if "mood" not in entry_cols:
                print("[migrate] add entries.mood", flush=True)
                conn.execute(text("ALTER TABLE entries ADD COLUMN mood VARCHAR(200) NULL"))
                try:
                    conn.execute(text("CREATE INDEX ix_entries_mood ON entries (mood)"))
                except Exception as e:
                    print(f"[migrate] mood index skip: {e}", flush=True)
            else:
                conn.execute(text("ALTER TABLE entries MODIFY COLUMN mood VARCHAR(200) NULL"))
            if "tags" not in entry_cols:
                print("[migrate] add entries.tags", flush=True)
                conn.execute(
                    text("ALTER TABLE entries ADD COLUMN tags VARCHAR(500) NOT NULL DEFAULT ''")
                )

            # Allow multiple entries per day
            for name in ("uq_user_entry_date", "user_id", "entries_user_id_entry_date_key"):
                try:
                    conn.execute(text(f"ALTER TABLE entries DROP INDEX `{name}`"))
                    print(f"[migrate] dropped index {name}", flush=True)
                except Exception:
                    pass
            try:
                conn.execute(text("ALTER TABLE entries DROP INDEX `uq_user_entry_date`"))
            except Exception:
                pass
            # ensure non-unique helpful index for date lookups
            try:
                conn.execute(
                    text(
                        "CREATE INDEX ix_entries_user_date ON entries (user_id, entry_date)"
                    )
                )
            except Exception as e:
                print(f"[migrate] user_date index skip: {e}", flush=True)

    if "entry_revisions" in tables:
        with engine.begin() as conn:
            conn.execute(
                text("ALTER TABLE entry_revisions MODIFY COLUMN content_md LONGTEXT NULL")
            )

    _relocate_user_trees()
    _migrate_bodies_to_files()
    _migrate_files_to_id_layout()

    db = SessionLocal()
    try:
        admin = db.scalar(select(User).where(User.role == "admin").limit(1))
        if not admin:
            first = db.scalar(select(User).order_by(User.id.asc()).limit(1))
            if first:
                first.role = "admin"
                first.is_active = True
                db.add(first)
                db.commit()
    finally:
        db.close()
    print("[migrate] ensure_schema done", flush=True)


def _relocate_user_trees() -> None:
    db = SessionLocal()
    try:
        mapping = {u.id: u.username for u in db.scalars(select(User)).all()}
    finally:
        db.close()
    print(f"[migrate] relocate layout for {len(mapping)} users", flush=True)
    storage.relocate_legacy_layout(mapping)


def _migrate_bodies_to_files() -> None:
    """Dump any leftover content_md blobs into per-user files, then clear DB blobs."""
    print("[migrate] bodies -> files", flush=True)
    db = SessionLocal()
    try:
        entries = db.scalars(select(Entry)).all()
        print(f"[migrate] {len(entries)} entries", flush=True)
        for entry in entries:
            username = entry.user.username
            body = storage.read_entry(username, entry.entry_date, entry.id)
            if not body and entry.content_md:
                body = entry.content_md
                storage.write_entry(username, entry.entry_date, entry.id, body)

            entry.preview = storage.make_preview(body)
            entry.has_content = bool(body.strip())
            if entry.content_md is not None:
                entry.content_md = None

            for rev in entry.revisions:
                rcontent = storage.read_revision(
                    username, entry.entry_date, entry.id, rev.version
                )
                if not rcontent and rev.content_md:
                    storage.write_revision(
                        username, entry.entry_date, entry.id, rev.version, rev.content_md
                    )
                if rev.content_md is not None:
                    rev.content_md = None

        db.commit()
        print("[migrate] bodies done", flush=True)
    finally:
        db.close()


def _migrate_files_to_id_layout() -> None:
    print("[migrate] entry files -> id layout", flush=True)
    db = SessionLocal()
    try:
        entries = db.scalars(select(Entry)).all()
        for entry in entries:
            storage.migrate_entry_to_id_layout(
                entry.user.username, entry.entry_date, entry.id
            )
        print(f"[migrate] id layout done for {len(entries)} entries", flush=True)
    finally:
        db.close()
