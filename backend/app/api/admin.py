"""Админка владельца: ключи, модели ИИ, бюджет, каталог, «Стоп всё», состояние системы, обновление."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.types import Date

from .. import budget, catalog, higgsfield, llm, telegram, trends, updater, uploadpost
from ..db import get_session
from ..deps import current_user, owner
from ..models import CatalogModel, Generation, Publication, SpendEntry, User, now
from ..storage import get_storage
from ..store import (
    LLM_TASKS, PLAIN_SECRETS, SERVICES, delete_key, get_key, get_setting, list_keys, put_setting, record_check, set_key,
)
from .studio import gen_view, model_view

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ------------------------------------------------------------------ ключи

class KeyIn(BaseModel):
    value: str = Field(min_length=4, max_length=500_000)


@router.get("/keys")
async def keys(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    return await list_keys(session)


@router.put("/keys/{service}")
async def save_key(service: str, data: KeyIn, _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    if service not in SERVICES:
        raise HTTPException(404, "Неизвестный сервис")
    await set_key(session, service, data.value)
    return await check_key(service, _, session)


@router.delete("/keys/{service}")
async def remove_key(service: str, _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    await delete_key(session, service)
    return await list_keys(session)


@router.post("/keys/{service}/check")
async def check_key(service: str, _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    if service not in SERVICES:
        raise HTTPException(404, "Неизвестный сервис")
    key = await get_key(session, service)
    if not key:
        raise HTTPException(400, "Ключ не задан")
    models: list[str] = []
    if service in PLAIN_SECRETS:
        ok, message = True, "Сохранено — проверится при первом скачивании"
    elif service == "higgsfield":
        ok, message = await higgsfield.check_key(key)
    elif service == "uploadpost":
        ok, message = await uploadpost.check_key(key)
    elif service == "telegram":
        ok, message = await telegram.check_key(key)
    elif service == "youtube":
        ok, message = await trends.check_youtube(key)
    elif service == "apify":
        ok, message = await trends.check_apify(key)
    else:
        ok, message, models = await llm.check_key(service, key)
    await record_check(session, service, ok, message)
    return {"keys": await list_keys(session), "ok": ok, "message": message, "models": models}


# ------------------------------------------------------------------ модели ИИ

class TaskConf(BaseModel):
    provider: str = Field(pattern="^(anthropic|openai|gemini)$")
    model: str = Field(max_length=200)
    fallback_provider: str = Field(default="", pattern="^(|anthropic|openai|gemini)$")
    fallback_model: str = Field(default="", max_length=200)


@router.get("/llm")
async def llm_settings(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    return {"tasks": LLM_TASKS, "settings": await get_setting(session, "llm")}


@router.put("/llm")
async def save_llm(data: dict[str, TaskConf], _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    value = {task: conf.model_dump() for task, conf in data.items() if task in LLM_TASKS}
    return {"tasks": LLM_TASKS, "settings": await put_setting(session, "llm", value)}


@router.get("/llm/{provider}/models")
async def provider_models(provider: str, _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    if provider not in llm.PROVIDERS:
        raise HTTPException(404, "Неизвестный провайдер")
    key = await get_key(session, provider)
    if not key:
        raise HTTPException(400, "Сначала добавьте ключ")
    ok, message, models = await llm.check_key(provider, key)
    if not ok:
        raise HTTPException(502, message)
    return models


class TestIn(BaseModel):
    provider: str = Field(pattern="^(anthropic|openai|gemini)$")
    model: str
    prompt: str = Field(default="Ответь одним словом: работает?", max_length=2000)


@router.post("/llm/test")
async def test_llm(data: TestIn, _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    try:
        text = await llm.run(session, data.provider, data.model, "Отвечай кратко.", data.prompt)
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"text": text}


# ------------------------------------------------------------------ бюджет

class BudgetIn(BaseModel):
    daily_usd: float | None = Field(default=None, ge=0)
    monthly_usd: float | None = Field(default=None, ge=0)
    per_generation_usd: float | None = Field(default=None, ge=0)


@router.get("/budget")
async def get_budget(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    return {"limits": await get_setting(session, "budget"), "summary": await budget.summary(session)}


@router.put("/budget")
async def save_budget(data: BudgetIn, _: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    await put_setting(session, "budget", data.model_dump())
    return await get_budget(_, session)


# ------------------------------------------------------------------ нарезка

class ClipsLimitsIn(BaseModel):
    max_minutes: float = Field(ge=1, le=600)
    max_gb: float = Field(ge=0.1, le=50)


@router.get("/clips")
async def clips_limits(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    return await get_setting(session, "clips")


@router.put("/clips")
async def save_clips_limits(data: ClipsLimitsIn, _: User = Depends(owner),
                            session: AsyncSession = Depends(get_session)):
    return await put_setting(session, "clips", data.model_dump())


# ------------------------------------------------------------------ каталог Higgsfield

@router.get("/catalog")
async def full_catalog(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(CatalogModel).order_by(CatalogModel.category, CatalogModel.family_name,
                                                                 CatalogModel.title))).all()
    return [model_view(m) for m in rows]


@router.post("/catalog/sync")
async def sync_catalog(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    try:
        return await catalog.sync(session)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Не удалось прочитать каталог Higgsfield: {str(exc)[:300]}") from exc


class CatalogPatch(BaseModel):
    enabled: bool | None = None
    price_per_second: float | None = Field(default=None, ge=0)
    price_per_run: float | None = Field(default=None, ge=0)
    clear_price: bool = False


@router.patch("/catalog/{endpoint_id:path}")
async def patch_catalog(endpoint_id: str, data: CatalogPatch, _: User = Depends(owner),
                        session: AsyncSession = Depends(get_session)):
    m = await session.get(CatalogModel, endpoint_id)
    if m is None:
        raise HTTPException(404, "Модель не найдена")
    if data.enabled is not None:
        m.enabled = data.enabled
    if data.clear_price:
        m.price_per_second = m.price_per_run = None
    if data.price_per_second is not None:
        m.price_per_second, m.price_per_run = Decimal(str(data.price_per_second)), None
    if data.price_per_run is not None:
        m.price_per_run, m.price_per_second = Decimal(str(data.price_per_run)), None
    await session.commit()
    return model_view(m)


# ------------------------------------------------------------------ «Стоп всё» и состояние

class StopIn(BaseModel):
    stop: bool


@router.post("/stop")
async def stop_all(data: StopIn, user: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    value = {"stop_all": data.stop, "stopped_at": now().isoformat() if data.stop else None,
             "stopped_by": user.email if data.stop else ""}
    return await put_setting(session, "system", value)


@router.get("/system")
async def system(_: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    worker = await get_setting(session, "worker")
    at = worker.get("at")
    alive = False
    if at:
        try:
            alive = datetime.now(UTC) - datetime.fromisoformat(at) < timedelta(seconds=60)
        except ValueError:
            alive = False
    return {"stop": await get_setting(session, "system"), "worker": {"alive": alive, "at": at},
            "keys": await list_keys(session), "storage": get_storage().usage()}


# ------------------------------------------------------------------ обновление

@router.get("/update")
async def update_view(_: User = Depends(owner)):
    return updater.view()


class UpdateIn(BaseModel):
    action: str = Field(pattern="^(check|update)$")


@router.post("/update")
async def update_request(data: UpdateIn, user: User = Depends(owner)):
    try:
        updater.request(data.action, user.email)
    except updater.UpdateError as exc:
        raise HTTPException(409, str(exc)) from exc
    return updater.view()


# ------------------------------------------------------------------ главная

dashboard = APIRouter(prefix="/api", tags=["dashboard"])


@dashboard.get("/dashboard")
async def home(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    since = datetime.now(UTC) - timedelta(days=29)
    day = cast(SpendEntry.created_at, Date)
    by_day = (await session.execute(select(day, func.sum(SpendEntry.amount)).where(SpendEntry.created_at >= since)
                                    .group_by(day).order_by(day))).all()
    counts = dict((await session.execute(select(Generation.status, func.count()).where(Generation.user_id == user.id)
                                         .group_by(Generation.status))).all())
    recent = (await session.scalars(select(Generation).where(Generation.user_id == user.id)
                                    .order_by(Generation.created_at.desc()).limit(8))).all()
    pubs = dict((await session.execute(select(Publication.status, func.count()).where(Publication.user_id == user.id)
                                       .group_by(Publication.status))).all())
    data = {"budget": await budget.summary(session), "counts": counts,
            "publications": {"awaiting": pubs.get("awaiting", 0) + pubs.get("new", 0),
                             "scheduled": pubs.get("scheduled", 0) + pubs.get("publishing", 0),
                             "published": pubs.get("published", 0) + pubs.get("partial", 0),
                             "failed": pubs.get("failed", 0)},
            "spend_by_day": [{"date": str(d), "amount": float(a or 0)} for d, a in by_day],
            "recent": [gen_view(g) for g in recent], "stop": await get_setting(session, "system")}
    if user.role == "owner":
        data["keys"] = await list_keys(session)
    return data
