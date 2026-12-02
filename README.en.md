# Diary

Self-hosted **Markdown diary** for personal / intranet use.

FastAPI + MySQL + a static web UI. **MySQL stores indexes and metadata only**; entry bodies, history, and attachments live under `data/`.

> 中文说明：[README.md](README.md)

Default URL: `http://<host>:8787`

### Screenshots

> Real UI screenshots. Diary bodies, entry previews, and username are blurred for privacy.

<p align="center">
  <img src="docs/screenshots/desktop-calendar.jpg" alt="Light theme: calendar and editor" width="820" />
</p>

<p align="center">
  <img src="docs/screenshots/desktop-editor-dark.jpg" alt="Dark theme: calendar and editor" width="820" />
  &nbsp;
  <img src="docs/screenshots/mobile-day-list.jpg" alt="Mobile: day entry list" width="280" />
</p>

---

## Features

### Writing & browsing
- **Calendar**: month view with month picker, year view with stats
- **Multiple entries per day**: day sidebar lists all entries for the selected date
- **Theme**: light / dark / follow system (saved in the browser)
- **Editor**: Markdown toolbar, shortcuts (Ctrl/Cmd+B/I/K/S)
- **Views**: edit / split (horizontal|vertical) / preview; synced split scrolling
- **Focus mode**: fullscreen editor to reduce chrome (Esc to exit)
- **Autosave** on debounce and before switching dates
- **Stars / revisions / trash** (configurable retention)

### Titles, moods & tags
- Click-to-edit titles; timeline shows date only when untitled; calendar shows「日志」
- Multi-select moods and tags, including custom add/remove

### Search
- Timeline search: keyword, mood, tag, date range; search returns all matches (no pagination)
- Checks title/tags/mood/preview first, then opens Markdown files only when needed
- Collapsible search panel

### Attachments
- Images and files (≤ 300MB each); streamed upload; paste image to upload
- Stored at `data/users/<username>/files/<date>/<entry_id>/`

### Backup
- Diary bodies/attachments live on disk (e.g. RAID); no need to duplicate Markdown backups by default
- Admins can dump **MySQL metadata** into `data/backups/mysql/` (Account page or `./scripts/backup_db.sh`)

### Import / export
- Export ZIP (`entries/*.md` + `meta.json` + `files/`)
- Import ZIP or a single `YYYY-MM-DD.md`

### Accounts
- JWT auth; first registered user becomes admin
- Change username/password; admin user & settings management

---

## Quick start

### Option A — App + bundled MySQL

```bash
git clone <your-fork-or-repo-url> diary
cd diary
cp .env.example .env
# set a strong SECRET_KEY, and:
# DATABASE_URL=mysql+pymysql://diary:diarypass@mysql:3306/diary?charset=utf8mb4
docker compose --profile with-db up -d --build
```

Open `http://127.0.0.1:8787`, register the first admin account.

### Option B — Existing MySQL

```bash
cp .env.example .env
# edit SECRET_KEY + DATABASE_URL
mkdir -p data
docker compose up -d --build
```

Helper to create DB user/schema inside an existing MySQL container:

```bash
export MYSQL_ROOT_PASSWORD='...'
export MYSQL_CONTAINER=mysql
export MYSQL_HOST=127.0.0.1
export MYSQL_PORT=3306
./scripts/bootstrap_db.sh
docker compose up -d --build
```

### Option C — Host networking (NAS / intranet)

If MySQL already listens on the host and you prefer `network_mode: host`:

```bash
docker compose -f docker-compose.host.yml up -d --build
```

---

## Environment

| Variable | Meaning |
|----------|---------|
| `APP_NAME` | Site title |
| `SECRET_KEY` | JWT signing key (**required**, must not stay the placeholder) |
| `DATABASE_URL` | SQLAlchemy URL |
| `DATA_DIR` | Data root inside container (default `/app/data`) |
| `ALLOW_REGISTER` | Open registration after the first user (default `false`) |
| `ACCESS_TOKEN_EXPIRE_HOURS` | Login lifetime |
| `MAX_REVISIONS_PER_ENTRY` | Revision cap per entry |
| `TRASH_RETAIN_DAYS` | Trash retention |

Weak / placeholder `SECRET_KEY` values are **rejected at startup**.

---

## Storage layout

```
data/
  users/<username>/
    entries/YYYY-MM-DD/<entry_id>.md   # one day may have multiple entries
    history/YYYY-MM-DD/<entry_id>/vN.md
    files/YYYY-MM-DD/<entry_id>/<file>
  logs/
    diary.log      # app + HTTP (rotated; never deleted by migrations)
    audit.log      # login / CRUD / import-export / admin actions
```

Logs rotate at **50MB × 10** files each. Audit lines record metadata (counts, dates, usernames) — not passwords or full diary bodies.

> Real diary content under `data/` is **gitignored** (only `data/.gitkeep` is kept).

---

## Ops

```bash
docker compose logs -f diary
docker compose restart diary
curl -s http://127.0.0.1:8787/health
```

Code is bind-mounted from `./app`; restart after Python/UI changes. Rebuild after dependency changes.

---

## API sketch (Bearer token)

| Method | Path | Notes |
|--------|------|-------|
| GET | `/health` | Liveness |
| POST | `/api/auth/register` `/login` | Auth (rate-limited) |
| GET/PUT | `/api/entries/by-date/{date}` | Read / write |
| GET | `/api/entries?q=&mood=&tag=&from=&to=` | List / search |
| GET | `/api/entries/stats` | Yearly counts for year view |
| GET/POST | `/api/entries/export` `/import` | Backup / restore |
| POST | `/api/entries/by-date/{date}/files` | Upload |

Attachment preview may use `?access_token=` for `<img>` tags — treat those URLs as sensitive.

---

## Import Markdown files

```bash
python3 scripts/import_md.py \
  --base http://127.0.0.1:8787 \
  --dir /path/to/md-folder \
  --username yourname \
  --password yourpass
```

Filenames must be `YYYY-MM-DD.md`.

---

## Backup

1. `data/users/` — bodies & attachments  
2. MySQL `diary` database — indexes / metadata  
3. Or in-app **Account → Export all**

---

## Security notes

- Designed primarily for **trusted networks**; put HTTPS / reverse proxy in front if exposed
- Never commit `.env`, `.secret`, `.dbpass`, or `data/`
- Keep registration closed after creating your admin
- See [SECURITY.md](SECURITY.md)

---

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

---

## License

[MIT](LICENSE)
