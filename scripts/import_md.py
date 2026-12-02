#!/usr/bin/env python3
"""Import YYYY-MM-DD.md files into diary for a user."""

from __future__ import annotations

import argparse
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.md$")


def req(base: str, path: str, method: str = "GET", token: str | None = None, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        base.rstrip("/") + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            detail = json.loads(raw)
        except Exception:
            detail = raw
        raise SystemExit(f"HTTP {e.code}: {detail}") from e


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://127.0.0.1:8787")
    parser.add_argument("--dir", required=True)
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--register", action="store_true")
    args = parser.parse_args()

    token = None
    if args.register:
        status, data = req(
            args.base,
            "/api/auth/register",
            method="POST",
            body={"username": args.username, "password": args.password},
        )
        if status < 400:
            token = data["access_token"]

    if not token:
        _, data = req(
            args.base,
            "/api/auth/login",
            method="POST",
            body={"username": args.username, "password": args.password},
        )
        token = data["access_token"]

    root = Path(args.dir)
    ok = 0
    for path in sorted(root.rglob("*.md")):
        m = DATE_RE.match(path.name)
        if not m:
            continue
        entry_date = m.group(1)
        content = path.read_text(encoding="utf-8")
        req(
            args.base,
            f"/api/entries/by-date/{entry_date}",
            method="PUT",
            token=token,
            body={"content_md": content, "title": None},
        )
        print(f"imported {entry_date}")
        ok += 1
    print(f"done: {ok} files")


if __name__ == "__main__":
    main()
