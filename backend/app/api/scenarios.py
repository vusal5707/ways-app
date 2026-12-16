"""Сценарии: шаблоны, редактирование, ручной запуск, журнал запусков и вебхук для внешних сайтов."""
from __future__ import annotations

import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import production, publishing, scenarios, trends, uploadpost
from ..config import settings
from ..db import get_session
from ..deps import current_user
from ..link_video import STYLES
from ..models import Preset, Scenario, ScenarioRun, User, new_id, now
from ..store import get_key, stopped
from ..ugc import TONES

router = APIRouter(prefix="/api", tags=["scenarios"])

WEBHOOK_MAX_BYTES = 64 * 1024
CONFIG_MAX_BYTES = 20_000


@router.get("/scenarios/meta")
async def meta(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    presets = (await session.scalars(select(Preset).where(Preset.user_id == user.id).order_by(Preset.name))).all()
    return {
        "triggers": scenarios.TRIGGERS, "steps": scenarios.STEPS,
        "templates": {k: {"name": t["name"], "description": t["description"], "trigger": t["trigger"]["type"],
                          "steps": [s["type"] for s in t["steps"]]} for k, t in scenarios.templates().items()},
        "holidays": scenarios.HOLIDAYS, "platforms": uploadpost.PLATFORMS,
        "link_styles": STYLES, "ugc_tones": TONES, "voices": production.VOICES,
        "presets": [{"id": p.id, "name": p.name, "endpoint_id": p.endpoint_id} for p in presets],
        "timezone": publishing.publish_settings(user).get("timezone") or "UTC",
        "llm_ready": any([await get_key(session, k) for k in ("anthropic", "openai", "gemini")]),
        "keys": {k: bool(await get_key(session, k)) for k in ("higgsfield", "openai", "telegram", "uploadpost",
                                                               "youtube", "apify")},
        "trend_sources": trends.SOURCES, "trend_kinds": trends.KINDS,
    }


# ------------------------------------------------------------------ проверка

def _hhmm(raw) -> str:
    try:
        h, m = (int(x) for x in str(raw).split(":")[:2])
        if not (0 <= h < 24 and 0 <= m < 60):
            raise ValueError
    except (ValueError, TypeError):
        raise HTTPException(400, f"Неверное время: {raw}") from None
    return f"{h:02d}:{m:02d}"


def clean_trigger(trigger: dict) -> dict:
    kind = trigger.get("type")
    if kind not in scenarios.TRIGGERS:
        raise HTTPException(400, "Неизвестный триггер")
    out = dict(trigger)
    if "pos" in out:
        out["pos"] = _pos(out["pos"])
    if "start" in out:
        out["start"] = str(out["start"])[:16] if out["start"] else None
    try:
        publishing.ZoneInfo(str(out.get("timezone") or "UTC"))
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Неизвестный часовой пояс") from None
    if kind == "schedule":
        times = sorted({_hhmm(t) for t in out.get("times") or []})
        if not times:
            raise HTTPException(400, "Добавьте хотя бы одно время запуска")
        out["times"] = times[:12]
        out["days"] = sorted({int(d) for d in out.get("days") or [] if str(d).isdigit() and 1 <= int(d) <= 7})
    elif kind == "interval":
        hours = float(out.get("hours") or 24)
        if not 1 <= hours <= 24 * 30:
            raise HTTPException(400, "Интервал — от 1 часа до 30 дней")
        out["hours"] = hours
    elif kind == "rss":
        url = str(out.get("url") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            raise HTTPException(400, "Адрес RSS-ленты должен начинаться с http:// или https://")
        out["url"] = url[:2000]
        out["check_minutes"] = max(10, min(24 * 60, int(out.get("check_minutes") or 30)))
        out["max_per_check"] = max(1, min(5, int(out.get("max_per_check") or 1)))
    elif kind == "trends":
        out["sources"] = [x for x in out.get("sources") or [] if x in trends.SOURCES]
        out["kinds"] = [x for x in out.get("kinds") or [] if x in trends.KINDS]
        out["regions"] = list(dict.fromkeys(str(x).strip().upper()[:2] for x in out.get("regions") or []
                                            if str(x).strip()))[:10]
        out["words"] = [str(w).strip()[:100] for w in out.get("words") or [] if str(w).strip()][:50]
        out["only_new"] = bool(out.get("only_new", True))
        out["check_minutes"] = max(10, min(24 * 60, int(out.get("check_minutes") or 60)))
        out["max_per_check"] = max(1, min(5, int(out.get("max_per_check") or 1)))
    elif kind == "calendar":
        out["time"] = _hhmm(out.get("time") or "10:00")
        out["days_before"] = max(0, min(30, int(out.get("days_before") or 0)))
        dates = []
        for d in out.get("dates") or []:
            raw, name = str(d.get("date") or ""), str(d.get("name") or "").strip()[:100]
            try:
                month, day = (int(x) for x in raw.split("-"))
                if not (1 <= month <= 12 and 1 <= day <= 31) or not name:
                    raise ValueError
            except ValueError:
                raise HTTPException(400, f"Неверная дата праздника: {raw or name}") from None
            dates.append({"date": f"{month:02d}-{day:02d}", "name": name})
        if not dates:
            raise HTTPException(400, "Добавьте хотя бы один праздник")
        out["dates"] = dates[:100]
    return out


def clean_steps(steps: list[dict]) -> list[dict]:
    if len(steps) > scenarios.MAX_STEPS:
        raise HTTPException(400, f"Не больше {scenarios.MAX_STEPS} шагов")
    out = []
    for s in steps:
        kind = s.get("type")
        if kind not in scenarios.STEPS:
            raise HTTPException(400, f"Неизвестный шаг: {kind}")
        config = s.get("config") or {}
        if not isinstance(config, dict) or len(json.dumps(config, ensure_ascii=False)) > CONFIG_MAX_BYTES:
            raise HTTPException(400, "Слишком большие настройки шага")
        step = {"id": str(s.get("id") or new_id()[:8])[:16], "type": kind, "config": config}
        if "pos" in s:
            step["pos"] = _pos(s.get("pos"))
        for branch in ("next", "else") if kind == "condition" else ("next",):
            if branch in s:
                step[branch] = str(s[branch])[:16] if s[branch] else None
        out.append(step)
    if len({x["id"] for x in out}) != len(out):
        raise HTTPException(400, "У шагов повторяются id")
    return out


def _pos(raw) -> dict:
    try:
        return {"x": max(-20000.0, min(20000.0, float(raw["x"]))), "y": max(-20000.0, min(20000.0, float(raw["y"])))}
    except (TypeError, KeyError, ValueError):
        return {"x": 0.0, "y": 0.0}


def clean_graph(trigger: dict, steps: list[dict]) -> None:
    """Связи конструктора: ведут только к существующим шагам и без петель."""
    ids = {x["id"] for x in steps}
    if "start" in trigger and trigger["start"] not in ids:
        trigger["start"] = None
    for x in steps:
        for branch in ("next", "else"):
            if x.get(branch) and x[branch] not in ids:
                x[branch] = None
            if x.get(branch) == x["id"]:
                raise HTTPException(400, "Шаг не может вести сам в себя")
    if scenarios.find_cycle(trigger, steps):
        raise HTTPException(400, "В связях получилась петля — уберите связь, которая ведёт назад")


def clean_limits(limits: dict) -> dict:
    out = dict(scenarios.DEFAULT_LIMITS)
    try:
        out["max_runs_per_day"] = max(1, min(50, int(limits.get("max_runs_per_day", out["max_runs_per_day"]))))
        out["max_cost_per_run"] = max(0.0, min(1000.0, float(limits.get("max_cost_per_run",
                                                                         out["max_cost_per_run"]))))
    except (TypeError, ValueError):
        raise HTTPException(400, "Неверные лимиты") from None
    return out


# ------------------------------------------------------------------ сценарии

async def _own(session: AsyncSession, user: User, scenario_id: str) -> Scenario:
    sc = await session.get(Scenario, scenario_id)
    if sc is None or sc.user_id != user.id:
        raise HTTPException(404, "Сценарий не найден")
    return sc


def _view(sc: Scenario) -> dict:
    return scenarios.scenario_view(sc, settings.public_base_url)


@router.get("/scenarios")
async def list_scenarios(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    rows = (await session.scalars(select(Scenario).where(Scenario.user_id == user.id)
                                  .order_by(Scenario.created_at))).all()
    ids = [sc.id for sc in rows]
    stats: dict[str, dict] = {i: {} for i in ids}
    if ids:
        for sid, status, count in (await session.execute(
                select(ScenarioRun.scenario_id, ScenarioRun.status, func.count())
                .where(ScenarioRun.scenario_id.in_(ids)).group_by(ScenarioRun.scenario_id, ScenarioRun.status))).all():
            stats[sid][status] = count
    return {"stopped": await stopped(session),
            "items": [_view(sc) | {"runs": stats.get(sc.id, {})} for sc in rows]}


class CreateIn(BaseModel):
    template: str = Field(default="blank", max_length=40)


@router.post("/scenarios")
async def create_scenario(data: CreateIn, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    if await session.scalar(select(func.count()).select_from(Scenario).where(Scenario.user_id == user.id)) >= 50:
        raise HTTPException(400, "Не больше 50 сценариев")
    try:
        sc = scenarios.from_template(data.template, user)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    session.add(sc)
    await session.commit()
    return _view(sc)


@router.get("/scenarios/{scenario_id}")
async def get_scenario(scenario_id: str, user: User = Depends(current_user),
                       session: AsyncSession = Depends(get_session)):
    sc = await _own(session, user, scenario_id)
    runs = (await session.scalars(select(ScenarioRun).where(ScenarioRun.scenario_id == sc.id)
                                  .order_by(ScenarioRun.created_at.desc()).limit(20))).all()
    return _view(sc) | {"recent_runs": [scenarios.run_view(r) for r in runs]}


class PatchIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    enabled: bool | None = None
    trigger: dict | None = None
    steps: list[dict] | None = None
    limits: dict | None = None


@router.patch("/scenarios/{scenario_id}")
async def patch_scenario(scenario_id: str, data: PatchIn, user: User = Depends(current_user),
                         session: AsyncSession = Depends(get_session)):
    sc = await _own(session, user, scenario_id)
    if data.name is not None:
        sc.name = data.name.strip()
    if data.description is not None:
        sc.description = data.description.strip()
    if data.steps is not None:
        sc.steps = clean_steps(data.steps)
    if data.limits is not None:
        sc.limits = clean_limits(data.limits)
    retime = False
    if data.trigger is not None:
        trigger = clean_trigger(data.trigger)
        if trigger.get("type") != (sc.trigger or {}).get("type") or trigger.get("url") != (sc.trigger or {}).get("url"):
            state = dict(sc.state or {})
            state.pop("seen", None)
            state.pop("seen_trends", None)
            state.pop("seeded", None)
            state.pop("last_error", None)
            sc.state = state
        sc.trigger = trigger
        retime = True
    if data.trigger is not None or data.steps is not None:
        trigger, steps = dict(sc.trigger or {}), [dict(x) for x in sc.steps or []]
        clean_graph(trigger, steps)
        sc.trigger, sc.steps = trigger, steps
    if data.enabled is not None and data.enabled != sc.enabled:
        if data.enabled:
            clean_trigger(sc.trigger or {})
            if not sc.steps or not scenarios.start_id(sc):
                raise HTTPException(400, "Добавьте хотя бы один шаг и соедините его с триггером")
        sc.enabled = data.enabled
        retime = True
    if retime:
        # RSS проверяем сразу после включения, чтобы запомнить уже вышедшие записи
        if sc.enabled and (sc.trigger or {}).get("type") in ("rss", "trends"):
            sc.next_run_at = now()
        else:
            scenarios.reschedule(sc)
    sc.updated_at = now()
    await session.commit()
    return _view(sc)


@router.delete("/scenarios/{scenario_id}")
async def delete_scenario(scenario_id: str, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    sc = await _own(session, user, scenario_id)
    for run in (await session.scalars(select(ScenarioRun).where(ScenarioRun.scenario_id == sc.id,
                                                                ScenarioRun.status.in_(scenarios.ACTIVE)))).all():
        await scenarios.cancel_run(session, run)
    await session.flush()
    await session.delete(sc)
    await session.commit()
    return {"ok": True}


@router.post("/scenarios/{scenario_id}/duplicate")
async def duplicate_scenario(scenario_id: str, user: User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    sc = await _own(session, user, scenario_id)
    ids = {x["id"]: new_id()[:8] for x in sc.steps or []}
    steps = []
    for x in sc.steps or []:
        step = dict(x, id=ids[x["id"]])
        for branch in ("next", "else"):
            if step.get(branch):
                step[branch] = ids.get(step[branch])
        steps.append(step)
    trigger = dict(sc.trigger or {})
    if trigger.get("start"):
        trigger["start"] = ids.get(trigger["start"])
    copy = Scenario(id=new_id(), user_id=user.id, name=f"{sc.name} (копия)"[:200], description=sc.description,
                    template=sc.template, enabled=False, trigger=trigger, steps=steps, limits=dict(sc.limits or {}),
                    state={"token": secrets.token_urlsafe(18)})
    session.add(copy)
    await session.commit()
    return _view(copy)


@router.post("/scenarios/{scenario_id}/token")
async def new_token(scenario_id: str, user: User = Depends(current_user),
                    session: AsyncSession = Depends(get_session)):
    """Новый адрес вебхука: старый перестаёт работать."""
    sc = await _own(session, user, scenario_id)
    sc.state = dict(sc.state or {}) | {"token": secrets.token_urlsafe(18)}
    await session.commit()
    return _view(sc)


class RunIn(BaseModel):
    title: str = Field(default="", max_length=300)
    link: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=5000)
    image: str = Field(default="", max_length=2000)
    force: bool = True


@router.post("/scenarios/{scenario_id}/run")
async def run_now(scenario_id: str, data: RunIn, user: User = Depends(current_user),
                  session: AsyncSession = Depends(get_session)):
    sc = await _own(session, user, scenario_id)
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё» — сценарии не запускаются")
    if not sc.steps or not scenarios.start_id(sc):
        raise HTTPException(400, "В сценарии нет шагов или первый шаг не соединён с триггером")
    if data.link and not data.link.lower().startswith(("http://", "https://")):
        raise HTTPException(400, "Ссылка должна начинаться с http:// или https://")
    payload = {k: v.strip() for k, v in data.model_dump(exclude={"force"}).items() if v.strip()}
    if not payload and (sc.trigger or {}).get("type") == "trends":
        payload = await scenarios.pick_trend(session, sc) or {}
        if not payload:
            raise HTTPException(400, "Нет подходящих трендов: соберите их на странице «Тренды» или ослабьте фильтр")
    run = await scenarios.start_run(session, sc, "manual", payload, force=data.force)
    if run is None:
        raise HTTPException(429, "Сегодня лимит запусков этого сценария уже исчерпан")
    await session.commit()
    return scenarios.run_view(run, full=True)


@router.get("/scenarios/{scenario_id}/runs")
async def list_runs(scenario_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                    limit: int = Query(30, ge=1, le=100), offset: int = Query(0, ge=0)):
    sc = await _own(session, user, scenario_id)
    rows = (await session.scalars(select(ScenarioRun).where(ScenarioRun.scenario_id == sc.id)
                                  .order_by(ScenarioRun.created_at.desc()).offset(offset).limit(limit))).all()
    return [scenarios.run_view(r) for r in rows]


@router.get("/scenario-runs")
async def all_runs(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                   limit: int = Query(30, ge=1, le=100)):
    rows = (await session.scalars(select(ScenarioRun).where(ScenarioRun.user_id == user.id)
                                  .order_by(ScenarioRun.created_at.desc()).limit(limit))).all()
    names = {sc.id: sc.name for sc in (await session.scalars(
        select(Scenario).where(Scenario.id.in_({r.scenario_id for r in rows})))).all()} if rows else {}
    return [scenarios.run_view(r) | {"scenario_name": names.get(r.scenario_id, "")} for r in rows]


async def _own_run(session: AsyncSession, user: User, run_id: str) -> ScenarioRun:
    run = await session.get(ScenarioRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(404, "Запуск не найден")
    return run


@router.get("/scenario-runs/{run_id}")
async def get_run(run_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    run = await _own_run(session, user, run_id)
    sc = await session.get(Scenario, run.scenario_id)
    steps = [{"id": s.get("id"), "type": s.get("type"), "title": scenarios.STEPS.get(s.get("type"), "")}
             for s in (sc.steps if sc else [])]
    path = (run.vars or {}).get("_path")
    if path is not None and sc is not None and scenarios.is_graph(sc):
        # в сценарии с ветками показываем только пройденные шаги и текущий, по порядку прохождения
        by_id = {s["id"]: s for s in steps}
        order = [*path, *([run.vars.get("_at")] if run.vars.get("_at") else [])]
        steps = [by_id[i] for i in order if i in by_id]
    return scenarios.run_view(run, full=True) | {"scenario_name": sc.name if sc else "", "steps": steps}


@router.post("/scenario-runs/{run_id}/cancel")
async def cancel(run_id: str, user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    run = await _own_run(session, user, run_id)
    if run.status not in scenarios.ACTIVE:
        raise HTTPException(400, "Запуск уже закончился")
    await scenarios.cancel_run(session, run)
    await session.commit()
    return scenarios.run_view(run, full=True)


# ------------------------------------------------------------------ вебхук

@router.post("/hooks/{scenario_id}")
async def webhook(scenario_id: str, request: Request, token: str = Query(""),
                  session: AsyncSession = Depends(get_session)):
    """Внешний сайт сообщает о новом товаре или посте. Тело — JSON: title, link (или url), text, image."""
    sc = await session.get(Scenario, scenario_id)
    expected = str(((sc.state or {}) if sc else {}).get("token") or "")
    if sc is None or not expected or not secrets.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(404, "Не найдено")
    if (sc.trigger or {}).get("type") != "webhook":
        raise HTTPException(400, "У этого сценария другой триггер")
    if not sc.enabled:
        raise HTTPException(409, "Сценарий выключен")
    if await stopped(session):
        raise HTTPException(409, "Включён «Стоп всё»")
    body = await request.body()
    if len(body) > WEBHOOK_MAX_BYTES:
        raise HTTPException(413, "Слишком большой запрос")
    try:
        raw = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(400, "Нужен JSON") from None
    if not isinstance(raw, dict):
        raise HTTPException(400, "Нужен JSON-объект")
    link = str(raw.get("link") or raw.get("url") or "").strip()[:2000]
    if link and not link.lower().startswith(("http://", "https://")):
        raise HTTPException(400, "Ссылка должна начинаться с http:// или https://")
    payload = {"title": scenarios.clean_text(str(raw.get("title") or raw.get("name") or ""), 300), "link": link,
               "text": scenarios.clean_text(str(raw.get("text") or raw.get("description") or ""), 5000),
               "image": str(raw.get("image") or "").strip()[:2000]}
    if not any(payload.values()):
        raise HTTPException(400, "Пустой запрос: нужен хотя бы title, link или text")
    run = await scenarios.start_run(session, sc, "webhook", {k: v for k, v in payload.items() if v})
    if run is None:
        raise HTTPException(429, "Лимит запусков на сегодня исчерпан")
    await session.commit()
    return {"ok": True, "run_id": run.id}
