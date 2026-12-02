#!/usr/bin/env bash
# Dump MySQL metadata into data/backups/mysql/ (Markdown/attachments stay on disk).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "DATABASE_URL is required (.env or environment)" >&2
  exit 1
fi

# Prefer running inside the diary container if present (has app code + data mount).
if command -v docker >/dev/null 2>&1 && docker ps --format '{{.Names}}' | grep -qx diary; then
  docker exec diary python - <<'PY'
from app.db_backup import create_mysql_backup
info = create_mysql_backup()
print(f"ok path={info['path']} bytes={info['bytes']}")
PY
  exit 0
fi

python3 - <<'PY'
from app.db_backup import create_mysql_backup
info = create_mysql_backup()
print(f"ok path={info['path']} bytes={info['bytes']}")
PY
