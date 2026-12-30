"""Веб-приложение: API + собранный фронтенд + файлы из хранилища."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select

from . import db
from .api import admin, auth, jobs, publish, scenarios, studio
from .api import ss as ss_api
from .api import style as style_api
from .api import trends as trends_api
from .config import settings
from .models import User
from .security import hash_password

log = logging.getLogger("ways")


async def ensure_owner() -> None:
    """Первый запуск: владелец из OWNER_EMAIL / OWNER_PASSWORD."""
    async with db.SessionLocal() as session:
        if await session.scalar(select(func.count()).select_from(User)):
            return
        if not settings.owner_email or not settings.owner_password:
            log.warning("Нет пользователей: задайте OWNER_EMAIL и OWNER_PASSWORD в .env и перезапустите")
            return
        session.add(User(email=settings.owner_email.strip().lower(), name="Владелец", role="owner",
                         password_hash=hash_password(settings.owner_password), prefs={"theme": "dark", "ai_label": True}))
        await session.commit()
        log.info("Создан владелец %s", settings.owner_email)


@asynccontextmanager
async def lifespan(_: FastAPI):
    Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
    await ensure_owner()
    yield


app = FastAPI(title="Ways App", lifespan=lifespan, docs_url=None, redoc_url=None)
app.include_router(auth.router)
app.include_router(studio.router)
app.include_router(admin.router)
app.include_router(jobs.router)
app.include_router(admin.dashboard)
app.include_router(publish.router)
app.include_router(scenarios.router)
app.include_router(style_api.router)
app.include_router(trends_api.router)
app.include_router(ss_api.router)


@app.get("/api/health")
async def health():
    return {"ok": True}


Path(settings.media_dir).mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=settings.media_dir), name="media")

dist = Path(settings.frontend_dist)
if (dist / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
async def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Не найдено"}, status_code=404)
    file = (dist / path).resolve()
    if path and dist.resolve() in file.parents and file.is_file():
        return FileResponse(file)
    index = dist / "index.html"
    if index.is_file():
        # index.html не кэшируем: после обновления браузер сразу берёт новые файлы фронтенда
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return JSONResponse({"detail": "Фронтенд не собран"}, status_code=404)
