"""Тренды: список, настройки сбора (владелец), сбор вручную, идея ролика по тренду и запуск сценария по тренду."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import llm, publishing, scenarios, trends
from ..db import get_session
from ..deps import current_user, owner
from ..models import Scenario, TrendItem, User, now
from ..store import get_key, get_setting, put_setting, stopped

router = APIRouter(prefix="/api/trends", tags=["trends"])


async def _status(session: AsyncSession, user: User) -> dict:
    conf = await trends.get_settings(session)
    state = await get_setting(session, "trends_state")
    data = {
        "sources": trends.SOURCES, "kinds": trends.KINDS,
        "enabled": {k: bool(v) for k, v in conf["sources"].items()} if conf["enabled"] else {k: False for k in trends.SOURCES},
        "regions": conf["regions"],
        "state": {k: v for k, v in state.items() if ":" in k},
        "refreshing": bool(state.get("force")),
        "checked_at": state.get("checked_at"),
        "keys": {"youtube": bool(await get_key(session, "youtube")), "apify": bool(await get_key(session, "apify"))},
    }
    if user.role == "owner":
        data["settings"] = conf
    return data


@router.get("")
async def list_trends(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                      source: str = "", kind: str = "", region: str = "", q: str = "",
                      limit: int = Query(300, ge=1, le=500)):
    stmt = select(TrendItem).where(TrendItem.active.is_(True))
    if source:
        stmt = stmt.where(TrendItem.source == source)
    if kind:
        stmt = stmt.where(TrendItem.kind == kind)
    if region:
        stmt = stmt.where(TrendItem.region == region.upper())
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(or_(TrendItem.title.ilike(like), TrendItem.text.ilike(like)))
    rows = (await session.scalars(stmt.order_by(TrendItem.source, TrendItem.kind, TrendItem.rank).limit(limit))).all()
    fresh = now() - timedelta(hours=24)
    items = [trends.view(t) | {"new": bool(t.first_seen_at and t.first_seen_at >= fresh)} for t in rows]
    return {"items": items, "status": await _status(session, user)}


@router.put("/settings")
async def save_settings(data: dict, user: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    try:
        value = trends.clean_settings(data)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    await put_setting(session, "trends", value)
    return await _status(session, user)


@router.post("/refresh")
async def refresh(user: User = Depends(owner), session: AsyncSession = Depends(get_session)):
    """Собрать заново все включённые источники: воркер подхватит в течение минуты."""
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё»")
    state = await get_setting(session, "trends_state")
    await put_setting(session, "trends_state", state | {"force": True})
    return await _status(session, user)


async def _trend(session: AsyncSession, trend_id: str) -> TrendItem:
    t = await session.get(TrendItem, trend_id)
    if t is None:
        raise HTTPException(404, "Тренд не найден")
    return t


class IdeaIn(BaseModel):
    brief: str = Field(default="", max_length=1000)


@router.post("/{trend_id}/idea")
async def idea(trend_id: str, data: IdeaIn, user: User = Depends(current_user),
               session: AsyncSession = Depends(get_session)):
    t = await _trend(session, trend_id)
    brief = data.brief.strip() or (user.prefs or {}).get("trend_brief", "")
    if data.brief.strip():
        user.prefs = {**(user.prefs or {}), "trend_brief": data.brief.strip()}
    prompt = (f"О канале: {brief}\n" if brief else "") + f"Тренд: {trends.describe(t)}\n" \
        "Сделай ролик, который обыгрывает этот тренд. Если это хэштег — добавь его в hashtags.\n" \
        "Язык названия и подписи: русский\n"
    try:
        result = await llm.ask(session, "idea", scenarios.IDEA_SYSTEM, prompt, user_id=user.id)
        out = publishing.parse_caption(result.text) | {"prompt": scenarios._json_field(result.text, "prompt")}
    except llm.LLMError as exc:
        raise HTTPException(502, f"ИИ не ответил: {exc}") from None
    await session.commit()
    if not out.get("prompt"):
        raise HTTPException(502, "ИИ вернул идею без промпта")
    return out


class RunIn(BaseModel):
    scenario_id: str


@router.post("/{trend_id}/run")
async def run_scenario(trend_id: str, data: RunIn, user: User = Depends(current_user),
                       session: AsyncSession = Depends(get_session)):
    """Запустить свой сценарий по этому тренду: данные тренда попадают в {{trigger.*}}."""
    t = await _trend(session, trend_id)
    sc = await session.get(Scenario, data.scenario_id)
    if sc is None or sc.user_id != user.id:
        raise HTTPException(404, "Сценарий не найден")
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — сценарии не запускаются")
    if not sc.steps or not scenarios.start_id(sc):
        raise HTTPException(400, "В сценарии нет шагов или первый шаг не соединён с триггером")
    run = await scenarios.start_run(session, sc, "trends", trends.trigger_data(t), force=True)
    await session.commit()
    return scenarios.run_view(run, full=True)
