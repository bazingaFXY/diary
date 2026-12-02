#!/usr/bin/env bash
# Create MySQL database/user and generate a local .env
# Usage:
#   MYSQL_ROOT_PASSWORD=xxx MYSQL_HOST=127.0.0.1 MYSQL_PORT=3306 \
#   ./scripts/bootstrap_db.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

MYSQL_CONTAINER="${MYSQL_CONTAINER:-mysql}"
MYSQL_HOST="${MYSQL_HOST:-127.0.0.1}"
MYSQL_PORT="${MYSQL_PORT:-3306}"
DB_NAME="${DB_NAME:-diary}"
DB_USER="${DB_USER:-diary}"

if [[ -z "${MYSQL_ROOT_PASSWORD:-}" ]]; then
  echo "请设置 MYSQL_ROOT_PASSWORD 环境变量" >&2
  exit 1
fi

if [[ ! -f .dbpass ]]; then
  umask 077
  openssl rand -hex 12 > .dbpass
fi
if [[ ! -f .secret ]]; then
  umask 077
  openssl rand -hex 32 > .secret
fi

DBPASS="$(tr -d '\n' < .dbpass)"
SECRET="$(tr -d '\n' < .secret)"

docker exec -i "$MYSQL_CONTAINER" mysql -uroot -p"$MYSQL_ROOT_PASSWORD" <<SQL
CREATE DATABASE IF NOT EXISTS ${DB_NAME} DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${DB_USER}'@'%' IDENTIFIED BY '${DBPASS}';
ALTER USER '${DB_USER}'@'%' IDENTIFIED BY '${DBPASS}';
GRANT ALL PRIVILEGES ON ${DB_NAME}.* TO '${DB_USER}'@'%';
FLUSH PRIVILEGES;
SQL

umask 077
cat > .env <<EOF
APP_NAME=Diary
SECRET_KEY=${SECRET}
DATABASE_URL=mysql+pymysql://${DB_USER}:${DBPASS}@${MYSQL_HOST}:${MYSQL_PORT}/${DB_NAME}?charset=utf8mb4
DATA_DIR=/app/data
ACCESS_TOKEN_EXPIRE_HOURS=336
ALLOW_REGISTER=false
MAX_REVISIONS_PER_ENTRY=50
TRASH_RETAIN_DAYS=90
EOF

mkdir -p data
echo "bootstrap ok -> wrote .env"
