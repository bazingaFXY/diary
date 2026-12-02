import logging
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.db import Base, engine
from app.db_migrate import ensure_schema
from app.logging_setup import setup_logging
from app.middleware_log import RequestLogMiddleware
from app.runtime_settings import seed_settings
from app.routers import auth, entries, settings as settings_router, users

WEAK_SECRETS = {
    "",
    "change-me",
    "please-change-me-to-a-long-random-string",
    "secret",
    "secretkey",
}

setup_logging()

settings = get_settings()
app = FastAPI(title=settings.app_name)
static_dir = Path(__file__).parent / "static"
app.add_middleware(RequestLogMiddleware)


@app.on_event("startup")
def on_startup() -> None:
    key = (settings.secret_key or "").strip()
    if key.lower() in WEAK_SECRETS or len(key) < 16:
        raise RuntimeError(
            "Refusing to start: set a strong SECRET_KEY in .env "
            "(e.g. openssl rand -hex 32). Placeholder / short keys are not allowed."
        )
    Base.metadata.create_all(bind=engine)
    ensure_schema()
    seed_settings()
    logging.getLogger("diary").info("startup complete app=%s", settings.app_name)


@app.get("/health")
def health() -> dict:
    return {"ok": True, "app": settings.app_name}


app.include_router(auth.router)
app.include_router(entries.router)
app.include_router(users.router)
app.include_router(settings_router.router)
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(static_dir / "index.html")
