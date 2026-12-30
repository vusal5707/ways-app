"""Монитор ss.lv: API мини-приложения. Вход — сессия сайта или подпись Telegram Mini App."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import ss_ai, ss_bot, ss_filters, ss_monitor, ss_parse
from ..bot import user_by_chat
from ..db import get_session
from ..models import SsAd, SsHit, SsSearch, SsSection, User, now
from ..security import SESSION_COOKIE, read_session, telegram_user_id
from ..store import get_key

router = APIRouter(prefix="/api/ss", tags=["ss"])


async def ss_user(request: Request, session: AsyncSession = Depends(get_session)) -> User:
    init_data = request.headers.get("X-Telegram-Init-Data")
    if init_data:
        token = await get_key(session, "telegram")
        tg_id = telegram_user_id(init_data, token) if token else None
        if tg_id is None:
            raise HTTPException(401, "Откройте приложение из бота ещё раз")
        user = await user_by_chat(session, tg_id)  # в личке номер чата равен номеру человека
        if user is None:
            raise HTTPException(401, "Сначала привяжите Telegram: сайт → Настройки → «Привязать Telegram»")
        return user
    user_id = read_session(request.cookies.get(SESSION_COOKIE))
    user = await session.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "Нужно войти")
    return user


def bad(exc: Exception, code: int = 400) -> HTTPException:
    return HTTPException(code, str(exc))


def iso(at: datetime | None) -> str | None:
    return at.isoformat() if at else None


# ------------------------------------------------------------------ поиски

async def searches_view(session: AsyncSession, user: User) -> list[dict]:
    rows = (await session.scalars(select(SsSearch).where(SsSearch.user_id == user.id).order_by(SsSearch.id))).all()
    checked = {s.path: s for s in (await session.scalars(select(SsSection).where(
        SsSection.path.in_({x["path"] for r in rows for x in r.sections})))).all()}
    counts: dict[int, dict] = {}
    for sid, kind, seen, n in (await session.execute(
            select(SsHit.search_id, SsHit.kind, SsHit.seen, func.count()).join(SsAd, SsAd.id == SsHit.ad_id)
            .where(SsHit.search_id.in_([r.id for r in rows]), SsHit.hidden.is_(False), SsAd.active.is_(True))
            .group_by(SsHit.search_id, SsHit.kind, SsHit.seen))).all():
        c = counts.setdefault(sid, {"total": 0, "new": 0, "drop": 0})
        c["total"] += n
        if not seen:
            c["drop" if kind == "drop" else "new"] += n
    out = []
    for r in rows:
        secs = [checked[x["path"]] for x in r.sections if x["path"] in checked]
        times = [s.checked_at for s in secs]
        out.append({"id": r.id, "name": r.name, "kind": r.kind, "sections": r.sections, "filters": r.filters,
                    "summary": ss_filters.describe(r.filters), "mode": r.mode, "notify_drop": r.notify_drop,
                    "urgent_below": r.urgent_below, "paused": r.paused, "ready": not r.baseline,
                    "checked_at": iso(min(times)) if times and all(times) else None,
                    "error": next((s.error for s in secs if s.error), "")}
                   | (counts.get(r.id) or {"total": 0, "new": 0, "drop": 0}))
    return out


@router.get("/state")
async def state(user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    return {"searches": await searches_view(session, user), "settings": ss_bot.settings(user),
            "modes": ss_filters.MODES, "stages": ss_filters.STAGES, "checklists": ss_filters.CHECKLISTS,
            "fuel": ss_filters.FUEL_NAMES, "gearbox": ss_filters.GEARBOX_NAMES, "cities": list(ss_filters.CITIES),
            "stop_words": ss_filters.STOP_WORDS, "ai": await ss_ai.available(session),
            "telegram": bool(((user.prefs or {}).get("telegram") or {}).get("chat_id")
                             and await get_key(session, "telegram"))}


class SectionIn(BaseModel):
    path: str = Field(max_length=300)
    name: str = Field(default="", max_length=100)


class SearchIn(BaseModel):
    name: str = Field(default="", max_length=120)
    sections: list[SectionIn] = Field(min_length=1, max_length=20)
    filters: dict = Field(default_factory=dict)
    mode: Literal["instant", "hourly", "daily"] = "instant"
    notify_drop: bool = True
    urgent_below: int | None = Field(default=None, ge=0, le=10_000_000)


class SearchPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    sections: list[SectionIn] | None = Field(default=None, min_length=1, max_length=20)
    filters: dict | None = None
    mode: Literal["instant", "hourly", "daily"] | None = None
    notify_drop: bool | None = None
    urgent_below: int | None = Field(default=None, ge=0, le=10_000_000)
    paused: bool | None = None


async def own_search(session: AsyncSession, user: User, search_id: int) -> SsSearch:
    s = await session.get(SsSearch, search_id)
    if s is None or s.user_id != user.id:
        raise HTTPException(404, "Поиск не найден")
    return s


@router.post("/searches")
async def create(data: SearchIn, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    try:
        s = await ss_monitor.create_search(session, user.id, **data.model_dump())
    except ValueError as exc:
        raise bad(exc) from None
    return {"id": s.id}


@router.patch("/searches/{search_id}")
async def update(search_id: int, data: SearchPatch, user: User = Depends(ss_user),
                 session: AsyncSession = Depends(get_session)):
    s = await own_search(session, user, search_id)
    values = data.model_dump(exclude_unset=True)
    # пустым может быть только «срочно, если дешевле»
    values = {k: v for k, v in values.items() if v is not None or k == "urgent_below"}
    try:
        await ss_monitor.update_search(session, s, **values)
    except ValueError as exc:
        raise bad(exc) from None
    return {"id": s.id}


@router.post("/searches/{search_id}/copy")
async def copy(search_id: int, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    s = await own_search(session, user, search_id)
    try:
        c = await ss_monitor.create_search(session, user.id, name=f"{s.name[:110]} (копия)", sections=s.sections,
                                           filters=s.filters, mode=s.mode, notify_drop=s.notify_drop,
                                           urgent_below=s.urgent_below, paused=True)
    except ValueError as exc:
        raise bad(exc) from None
    return {"id": c.id}


@router.delete("/searches/{search_id}")
async def remove(search_id: int, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    await session.delete(await own_search(session, user, search_id))
    await session.commit()
    return {"ok": True}


class DraftIn(BaseModel):
    text: str = Field(min_length=2, max_length=500)


@router.post("/draft")
async def draft(data: DraftIn, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    """«айфон 14 про до 400» или ссылка на раздел → заполненная форма."""
    try:
        try:
            d = await ss_bot.draft_from(session, data.text)
        except ValueError as exc:
            if ss_bot.has_link(data.text) or not await ss_ai.available(session):
                raise
            try:
                d = await ss_bot.smart_draft(session, user.id, data.text)
            except ss_ai.AiError as ai_exc:
                raise ValueError(str(ai_exc)) from None
            if d is None:
                raise exc
    except ValueError as exc:
        raise bad(exc) from None
    except ss_parse.SsError as exc:
        raise bad(exc, 502) from None
    return d | {"kind": ss_filters.kind_of(d["sections"][0]["path"])}


class PreviewIn(BaseModel):
    sections: list[SectionIn] = Field(min_length=1, max_length=20)
    filters: dict = Field(default_factory=dict)


@router.post("/preview")
async def preview(data: PreviewIn, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    try:
        sections = ss_monitor.clean_sections([x.model_dump() for x in data.sections])
        filters = ss_filters.clean(data.filters)
    except ValueError as exc:
        raise bad(exc) from None
    try:
        await ss_monitor.peek(session, sections)
    except ss_parse.SsError as exc:
        raise bad(exc, 502) from None
    return await ss_monitor.fitting(session, sections, filters)


# ------------------------------------------------------------------ находки

def hit_view(hit: SsHit, ad: SsAd, s: SsSearch) -> dict:
    drop = hit.kind == "drop" and hit.old_price and ad.price is not None and hit.old_price > ad.price
    return {"id": hit.id, "search_id": s.id, "search": s.name, "kind": s.kind, "name": ss_bot.ad_name(ad, s),
            "price": ad.price, "old_price": hit.old_price if drop else None, "city": ad.city,
            "image": ad.images[0] if ad.images else "", "at": iso(hit.updated_at), "new": not hit.seen and not drop,
            "cheap": hit.cheap, "favorite": hit.favorite, "stage": hit.stage, "active": ad.active, "url": ad.url,
            "remind_at": iso(hit.remind_at)}


async def own_hit(session: AsyncSession, user: User, hit_id: int) -> tuple[SsHit, SsAd, SsSearch]:
    row = (await session.execute(select(SsHit, SsAd, SsSearch).join(SsAd, SsAd.id == SsHit.ad_id)
                                 .join(SsSearch, SsSearch.id == SsHit.search_id)
                                 .where(SsHit.id == hit_id, SsSearch.user_id == user.id))).first()
    if row is None:
        raise HTTPException(404, "Объявление не найдено")
    return row


@router.get("/hits")
async def hits(user: User = Depends(ss_user), session: AsyncSession = Depends(get_session),
               search_id: int | None = None, view: Literal["all", "fav", "hidden"] = "all",
               sort: Literal["new", "price"] = "new", limit: int = Query(60, ge=1, le=200),
               offset: int = Query(0, ge=0)):
    stmt = select(SsHit, SsAd, SsSearch).join(SsAd, SsAd.id == SsHit.ad_id) \
        .join(SsSearch, SsSearch.id == SsHit.search_id).where(SsSearch.user_id == user.id)
    if search_id is not None:
        stmt = stmt.where(SsSearch.id == search_id)
    if view == "all":
        stmt = stmt.where(SsHit.hidden.is_(False), SsAd.active.is_(True))
    elif view == "fav":
        stmt = stmt.where((SsHit.favorite.is_(True)) | (SsHit.stage != ""), SsHit.hidden.is_(False))
    else:
        stmt = stmt.where(SsHit.hidden.is_(True))
    order = (SsAd.price.nulls_last(),) if sort == "price" else (SsHit.seen, SsHit.updated_at.desc(), SsHit.id.desc())
    rows = (await session.execute(stmt.order_by(*order).offset(offset).limit(limit + 1))).all()
    return {"items": [hit_view(*r) for r in rows[:limit]], "more": len(rows) > limit}


class SeenIn(BaseModel):
    ids: list[int] = Field(max_length=200)


@router.post("/seen")
async def seen(data: SeenIn, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    mine = select(SsSearch.id).where(SsSearch.user_id == user.id)
    for h in (await session.scalars(select(SsHit).where(SsHit.id.in_(data.ids), SsHit.search_id.in_(mine)))).all():
        h.seen = True
    await session.commit()
    return {"ok": True}


async def detail_view(session: AsyncSession, hit: SsHit, ad: SsAd, s: SsSearch) -> dict:
    return hit_view(hit, ad, s) | {
        "images": ad.images, "text": ad.text or ad.title, "options": ad.options, "memory": ad.memory, "year": ad.year,
        "mileage": ad.mileage, "engine": ad.engine, "fuel": ss_filters.FUEL_NAMES.get(ad.fuel, ""),
        "gearbox": ss_filters.GEARBOX_NAMES.get(ad.gearbox, ""), "condition": ad.condition,
        "first_seen_at": iso(ad.first_seen_at), "history": await ss_monitor.price_history(session, ad.id),
        "note": hit.note, "checklist": hit.checklist or [], "costs": hit.costs or {},
        "unknown": ss_filters.unknown(ad, s.filters), "detailed": ad.detailed_at is not None,
        "ai": ad.ai or None}


@router.get("/hits/{hit_id}")
async def hit_detail(hit_id: int, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    hit, ad, s = await own_hit(session, user, hit_id)
    if ad.active and ad.detailed_at is None:  # описание и фото открываем, когда объявление смотрят
        await ss_monitor.load_detail(session, ad)
    hit.seen = True
    await session.commit()
    return await detail_view(session, hit, ad, s)


class AiIn(BaseModel):
    refresh: bool = False


@router.post("/hits/{hit_id}/ai")
async def hit_ai(hit_id: int, data: AiIn, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    hit, ad, s = await own_hit(session, user, hit_id)
    try:
        await ss_ai.analyze(session, ad, user.id, data.refresh)
    except ss_ai.AiError as exc:
        raise bad(exc, 502) from None
    return await detail_view(session, hit, ad, s)


class HitPatch(BaseModel):
    favorite: bool | None = None
    hidden: bool | None = None
    stage: Literal["", "wrote", "agreed", "viewed", "bought", "refused"] | None = None
    note: str | None = Field(default=None, max_length=4000)
    checklist: list[str] | None = Field(default=None, max_length=50)
    costs: dict[Literal["buy", "repair", "other", "sell"], float | None] | None = None
    remind_at: AwareDatetime | None = None


@router.patch("/hits/{hit_id}")
async def update_hit(hit_id: int, data: HitPatch, user: User = Depends(ss_user),
                     session: AsyncSession = Depends(get_session)):
    hit, ad, s = await own_hit(session, user, hit_id)
    values = data.model_dump(exclude_unset=True)
    if (at := values.get("remind_at")) and at < now() - timedelta(minutes=1):
        raise HTTPException(400, "Это время уже прошло")
    if values.get("costs"):
        values["costs"] = {k: v for k, v in values["costs"].items() if v is not None and 0 <= v < 1e9}
    if "checklist" in values:
        known = ss_filters.CHECKLISTS[s.kind]
        values["checklist"] = [x for x in known if x in (values["checklist"] or [])]
    for k, v in values.items():
        if v is not None or k == "remind_at":
            setattr(hit, k, v)
    if values.get("hidden") is not None:  # одно объявление может быть в нескольких поисках
        mine = select(SsSearch.id).where(SsSearch.user_id == user.id)
        for h in (await session.scalars(select(SsHit).where(SsHit.ad_id == ad.id, SsHit.search_id.in_(mine)))).all():
            h.hidden = values["hidden"]
            h.favorite = h.favorite and not h.hidden
    await session.commit()
    return await detail_view(session, hit, ad, s)


@router.get("/compare")
async def compare(ids: str = Query(max_length=100), user: User = Depends(ss_user),
                  session: AsyncSession = Depends(get_session)):
    try:
        wanted = list(dict.fromkeys(int(x) for x in ids.split(",")))
    except ValueError:
        raise HTTPException(400, "Неверный список") from None
    if not 2 <= len(wanted) <= 4:
        raise HTTPException(400, "Сравнить можно от 2 до 4 объявлений")
    out = []
    for hit_id in wanted:
        hit, ad, s = await own_hit(session, user, hit_id)
        if ad.active and ad.detailed_at is None:
            await ss_monitor.load_detail(session, ad)
        out.append(await detail_view(session, hit, ad, s))
    await session.commit()
    return out


# ------------------------------------------------------------------ настройки

class SettingsIn(BaseModel):
    quiet_on: bool
    quiet_from: str = Field(max_length=5)
    quiet_to: str = Field(max_length=5)
    digest_at: str = Field(max_length=5)


@router.put("/settings")
async def save_settings(data: SettingsIn, user: User = Depends(ss_user), session: AsyncSession = Depends(get_session)):
    try:
        conf = {"quiet_on": data.quiet_on} | {k: ss_bot.clean_time(getattr(data, k))
                                              for k in ("quiet_from", "quiet_to", "digest_at")}
    except ValueError as exc:
        raise bad(exc) from None
    user.prefs = dict(user.prefs or {}) | {"ss": conf}
    await session.commit()
    return ss_bot.settings(user)
