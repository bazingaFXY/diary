# Contributing

Thanks for considering a contribution.

## Development

1. Copy `.env.example` → `.env` and set a strong `SECRET_KEY`
2. Start with Docker Compose (see README), or run Uvicorn against a local MySQL
3. Most app code lives under `app/`; static UI under `app/static/`

```bash
docker compose up -d --build
# or with bundled MySQL:
docker compose --profile with-db up -d --build
```

## Pull requests

- Keep changes focused; prefer small PRs
- Do not commit secrets, real diaries, or `data/` contents
- Mention how you tested (login, save entry, import/export, etc.)

## Code style

- Python 3.12+, FastAPI patterns already used in the repo
- Match existing naming and UI tone; avoid drive-by reformatting
