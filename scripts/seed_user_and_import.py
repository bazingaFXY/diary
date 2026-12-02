#!/usr/bin/env python3
"""Create/login a user from INITIAL_PASSWORD and import markdown files.

Usage:
  echo 'your-password' > INITIAL_PASSWORD
  python3 scripts/seed_user_and_import.py --username admin --dir ./data/import
"""

from __future__ import annotations

import argparse
import json
import re
import urllib.request
from pathlib import Path

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")
ROOT = Path(__file__).resolve().parents[1]
PASS_FILE = ROOT / "INITIAL_PASSWORD"


def api(base: str, path: str, method: str = "GET", token: str | None = None, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap user + import YYYY-MM-DD.md files")
    parser.add_argument("--base", default="http://127.0.0.1:8787")
    parser.add_argument("--username", required=True)
    parser.add_argument("--dir", default=str(ROOT / "data" / "import"))
    args = parser.parse_args()

    if not PASS_FILE.exists():
        raise SystemExit(f"missing password file: {PASS_FILE}")
    password = PASS_FILE.read_text(encoding="utf-8").strip()
    if not password:
        raise SystemExit("INITIAL_PASSWORD is empty")

    status = api(args.base, "/api/auth/status")
    if not status.get("has_users"):
        data = api(
            args.base,
            "/api/auth/register",
            method="POST",
            body={"username": args.username, "password": password},
        )
        token = data["access_token"]
        print(f"registered user={args.username}")
    else:
        data = api(
            args.base,
            "/api/auth/login",
            method="POST",
            body={"username": args.username, "password": password},
        )
        token = data["access_token"]
        print(f"logged in user={args.username}")

    import_dir = Path(args.dir)
    ok = 0
    for path in sorted(import_dir.rglob("*.md")):
        m = DATE_RE.match(path.name)
        if not m:
            continue
        content = path.read_text(encoding="utf-8")
        api(
            args.base,
            f"/api/entries/by-date/{m.group(1)}",
            method="PUT",
            token=token,
            body={"content_md": content, "title": None},
        )
        print(f"imported {m.group(1)}")
        ok += 1
    print(f"done imports={ok}")


if __name__ == "__main__":
    main()
