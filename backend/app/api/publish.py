"""Публикации, настройки публикации и привязка Telegram."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import bot, llm, publishing, telegram, uploadpost
from ..db import get_session
from ..deps import current_user
from ..models import Generation, Publication, User, now
from ..store import get_key

router = APIRouter(prefix="/api", tags=["publish"])

GROUPS = {
    "awaiting": ("new", "awaiting"),
    "scheduled": ("scheduled", "publishing"),
    "done": ("published", "partial"),
    "failed": ("failed",),
    "closed": ("rejected", "canceled", "replaced"),
}
EDITABLE = ("new", "awaiting", "scheduled")


async def profiles_view(session: AsyncSession) -> dict:
    key = await get_key(session, "uploadpost")
    if not key:
        return {"connected": False, "profiles": [], "error": "Нет ключа Upload-Post"}
    try:
        data = await uploadpost.profiles(key)
    except uploadpost.UploadPostError as exc:
        return {"connected": False, "profiles": [], "error": str(exc)}
    return {"connected": True, "plan": data.get("plan"), "limit": data.get("limit"), "error": "",
            "profiles": [{"username": p.get("username"), "display_name": p.get("display_name") or "",
                          "accounts": uploadpost.connected_accounts(p)} for p in data.get("profiles") or []]}


# ------------------------------------------------------------------ настройки

class CaptionConf(BaseModel):
    auto: bool = True
    language: str = Field(default="русский", max_length=60)
    tone: str = Field(default="", max_length=200)
    length: Literal["short", "medium", "long"] = "short"
    hashtags: int = Field(default=5, ge=0, le=30)
    emoji: bool = True
    signature: str = Field(default="", max_length=500)
    extra: str = Field(default="", max_length=1000)


class PublishConf(BaseModel):
    profile: str = Field(default="", max_length=200)
    platforms: list[str] = Field(default_factory=list)
    approval: bool = True
    auto_send: bool = True
    when: Literal["now", "slot"] = "now"
    slots: list[str] = Field(default_factory=list, max_length=12)
    timezone: str = Field(default="Europe/Riga", max_length=60)
    caption: CaptionConf = Field(default_factory=CaptionConf)
    tiktok_privacy: Literal["", "PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY"] = ""
    youtube_privacy: Literal["public", "unlisted", "private"] = "public"
    instagram_type: Literal["REELS", "STORIES"] = "REELS"
    first_comment: str = Field(default="", max_length=1000)


class AlertsConf(BaseModel):
    gen_failed: bool = True
    pub_failed: bool = True
    published: bool = True
    system: bool = True


class SettingsIn(BaseModel):
    publish: PublishConf
    alerts: AlertsConf


async def settings_view(session: AsyncSession, user: User) -> dict:
    tg = (user.prefs or {}).get("telegram") or {}
    return {
        "publish": publishing.publish_settings(user), "alerts": publishing.alert_settings(user),
        "platforms": uploadpost.PLATFORMS,
        "telegram": {"linked": bool(tg.get("chat_id")), "username": tg.get("username", ""), "name": tg.get("name", ""),
                     "bot_ready": bool(await get_key(session, "telegram"))},
        "uploadpost_ready": bool(await get_key(session, "uploadpost")),
    }


@router.get("/publish/settings")
async def get_settings(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return await settings_view(session, user)


@router.put("/publish/settings")
async def save_settings(data: SettingsIn, user: User = Depends(current_user),
                        session: AsyncSession = Depends(get_session)):
    conf = data.publish.model_dump()
    conf["platforms"] = [p for p in conf["platforms"] if p in uploadpost.PLATFORMS]
    slots = []
    for raw in conf["slots"]:
        try:
            h, m = (int(x) for x in raw.split(":")[:2])
            if not (0 <= h < 24 and 0 <= m < 60):
                raise ValueError
            slots.append(f"{h:02d}:{m:02d}")
        except ValueError:
            raise HTTPException(400, f"Неверное время слота: {raw}") from None
    conf["slots"] = sorted(set(slots))
    try:
        publishing.ZoneInfo(conf["timezone"])
    except Exception:  # noqa: BLE001
        raise HTTPException(400, "Неизвестный часовой пояс") from None
    prefs = dict(user.prefs or {})
    prefs["publish"], prefs["alerts"] = conf, data.alerts.model_dump()
    user.prefs = prefs
    await session.commit()
    return await settings_view(session, user)


@router.get("/publish/profiles")
async def profiles(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    return await profiles_view(session)


# ------------------------------------------------------------------ Telegram

@router.post("/telegram/link")
async def tg_link(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    token = await get_key(session, "telegram")
    if not token:
        raise HTTPException(400, "Бот ещё не подключён: добавьте его токен в админке, раздел «Ключи»")
    try:
        name = await telegram.bot_username(token)
    except telegram.TelegramError as exc:
        raise HTTPException(502, str(exc)) from exc
    code = bot.new_link_code(user)
    await session.commit()
    return {"bot": name, "code": code, "url": f"https://t.me/{name}?start={code}"}


@router.delete("/telegram/link")
async def tg_unlink(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    prefs = dict(user.prefs or {})
    prefs.pop("telegram", None)
    prefs.pop("tg_link", None)
    user.prefs = prefs
    await session.commit()
    return await settings_view(session, user)


@router.post("/telegram/test")
async def tg_test(user: User = Depends(current_user), session: AsyncSession = Depends(get_session)):
    token = await get_key(session, "telegram")
    chat = bot.linked_chat(user)
    if not token or not chat:
        raise HTTPException(400, "Telegram не привязан")
    try:
        await telegram.send_text(token, chat, "👋 Проверка связи: уведомления Ways работают.")
    except telegram.TelegramError as exc:
        raise HTTPException(502, str(exc)) from exc
    return {"ok": True}


# ------------------------------------------------------------------ публикации

async def _own(session: AsyncSession, user: User, pub_id: str, lock: bool = False) -> Publication:
    p = await session.get(Publication, pub_id, with_for_update=lock)
    if p is None or p.user_id != user.id:
        raise HTTPException(404, "Публикация не найдена")
    return p


async def _view(session: AsyncSession, p: Publication, user: User) -> dict:
    return publishing.pub_view(p, await session.get(Generation, p.generation_id), publishing.publish_settings(user))


async def _sync_telegram(session: AsyncSession, p: Publication, note: str = "") -> None:
    token = await get_key(session, "telegram")
    if token and p.tg_message_id:
        await bot.refresh(session, token, p, note)


@router.get("/publications")
async def list_publications(user: User = Depends(current_user), session: AsyncSession = Depends(get_session),
                            group: str = "all", generation_id: str | None = None,
                            page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=100)):
    query = select(Publication).where(Publication.user_id == user.id)
    if group in GROUPS:
        query = query.where(Publication.status.in_(GROUPS[group]))
    if generation_id:
        query = query.where(Publication.generation_id == generation_id)
    order = Publication.scheduled_at.asc().nulls_last() if group == "scheduled" else Publication.created_at.desc()
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await session.scalars(query.order_by(order).offset((page - 1) * per_page).limit(per_page))).all()
    counts = dict((await session.execute(select(Publication.status, func.count())
                                         .where(Publication.user_id == user.id)
                                         .group_by(Publication.status))).all())
    conf = publishing.publish_settings(user)
    gens = {g.id: g for g in (await session.scalars(select(Generation).where(
        Generation.id.in_([p.generation_id for p in rows])))).all()} if rows else {}
    return {"items": [publishing.pub_view(p, gens.get(p.generation_id), conf) for p in rows], "total": total,
            "counts": {g: sum(counts.get(s, 0) for s in states) for g, states in GROUPS.items()}}


class PubIn(BaseModel):
    generation_id: str
    profile: str | None = Field(default=None, max_length=200)
    platforms: list[str] | None = None
    title: str = Field(default="", max_length=300)
    caption: str = Field(default="", max_length=5000)
    hashtags: list[str] = Field(default_factory=list, max_length=30)
    overrides: dict[str, str] = Field(default_factory=dict)
    options: dict = Field(default_factory=dict)
    ai_label: bool | None = None
    approval: bool | None = None
    when: Literal["now", "slot", "at"] | None = None
    scheduled_at: datetime | None = None
    # свой формат ролика для отдельных сетей: {"youtube": id ролика 16:9}. Только форматы того же ролика.
    formats: dict[str, str] = Field(default_factory=dict)


def _clean_platforms(items: list[str] | None) -> list[str] | None:
    if items is None:
        return None
    bad = [x for x in items if x not in uploadpost.PLATFORMS]
    if bad:
        raise HTTPException(400, "Неизвестные площадки: " + ", ".join(bad))
    return list(dict.fromkeys(items))


def _future(at: datetime | None) -> datetime | None:
    if at is None:
        return None
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    if at < now():
        raise HTTPException(400, "Время публикации уже прошло")
    return at


OPTION_KEYS = {"tiktok_privacy", "youtube_privacy", "instagram_type", "first_comment"}


@router.post("/publications")
async def create_publication(data: PubIn, user: User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    gen = await session.get(Generation, data.generation_id)
    if gen is None or gen.user_id != user.id:
        raise HTTPException(404, "Ролик не найден")
    if gen.category != "video":
        raise HTTPException(400, "Пока публикуются только видео")
    if gen.status in publishing.FAILED_GEN:
        raise HTTPException(400, "Этот ролик не получился")
    if data.when == "at" and not data.scheduled_at:
        raise HTTPException(400, "Укажите время публикации")
    conf = publishing.publish_settings(user)
    platforms = _clean_platforms(data.platforms)
    # Сети с другим форматом ролика уходят отдельной публикацией: у Upload-Post один файл на запрос
    groups: dict[str, list[str]] = {gen.id: []}
    gens = {gen.id: gen}
    formats = {k: v for k, v in data.formats.items() if v and v != gen.id}
    if formats:
        family = await _format_family(session, user, gen)
        for platform in platforms if platforms is not None else list(conf.get("platforms") or []):
            target = formats.get(platform, gen.id)
            if target not in family:
                raise HTTPException(400, "Выбранный формат не относится к этому ролику")
            gens[target] = family[target]
            groups.setdefault(target, []).append(platform)
        groups = {k: v for k, v in groups.items() if v}
    created = []
    for gid, group_platforms in groups.items():
        p = publishing.new_publication(
            user, gens[gid], conf, profile=data.profile,
            platforms=group_platforms if formats else platforms, title=data.title.strip(),
            caption=data.caption.strip(), hashtags=[h.lstrip("#").strip() for h in data.hashtags if h.strip()],
            overrides={k: v for k, v in data.overrides.items() if k in uploadpost.PLATFORMS or k == "youtube_title"},
            options={k: v for k, v in data.options.items() if k in OPTION_KEYS}, ai_label=data.ai_label,
            approval=data.approval, when=data.when, scheduled_at=_future(data.scheduled_at))
        session.add(p)
        created.append(p)
    await session.commit()
    view = await _view(session, created[0], user)
    view["created"] = len(created)
    return view


async def _format_family(session: AsyncSession, user: User, gen: Generation) -> dict[str, Generation]:
    """Ролик, его исходник и все готовые форматы — из них можно выбирать файл под каждую сеть."""
    from .. import reformat
    from .jobs import family_variants
    root = gen
    if gen.endpoint_id == reformat.ENDPOINT and (gen.params or {}).get("source_id"):
        found = await session.get(Generation, gen.params["source_id"])
        if found is not None and found.user_id == user.id:
            root = found
    items = [root, gen, *await family_variants(session, user.id, root.id)]
    return {g.id: g for g in items if g.status == "completed" and g.category == "video"}


class CaptionIn(BaseModel):
    generation_id: str
    hint: str = Field(default="", max_length=500)
    previous: str = Field(default="", max_length=3000)
    platforms: list[str] | None = None


@router.post("/publications/caption")
async def suggest_caption(data: CaptionIn, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    gen = await session.get(Generation, data.generation_id)
    if gen is None or gen.user_id != user.id:
        raise HTTPException(404, "Ролик не найден")
    conf = publishing.publish_settings(user)
    if data.platforms is not None:
        conf["platforms"] = _clean_platforms(data.platforms)
    try:
        return await publishing.write_caption(session, user, gen, conf, hint=data.hint, previous=data.previous)
    except llm.LLMError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/publications/{pub_id}")
async def get_publication(pub_id: str, user: User = Depends(current_user),
                          session: AsyncSession = Depends(get_session)):
    return await _view(session, await _own(session, user, pub_id), user)


class PubPatch(BaseModel):
    profile: str | None = Field(default=None, max_length=200)
    platforms: list[str] | None = None
    title: str | None = Field(default=None, max_length=300)
    caption: str | None = Field(default=None, max_length=5000)
    hashtags: list[str] | None = Field(default=None, max_length=30)
    overrides: dict[str, str] | None = None
    options: dict | None = None
    ai_label: bool | None = None
    scheduled_at: datetime | None = None


@router.patch("/publications/{pub_id}")
async def patch_publication(pub_id: str, data: PubPatch, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    p = await _own(session, user, pub_id, lock=True)
    if p.status not in EDITABLE:
        raise HTTPException(409, "Эту публикацию уже нельзя изменить")
    if data.profile is not None:
        p.profile = data.profile
    if data.platforms is not None:
        p.platforms = _clean_platforms(data.platforms)
    if data.title is not None:
        p.title = data.title.strip()
    if data.caption is not None:
        p.caption = data.caption.strip()
    if data.hashtags is not None:
        p.hashtags = [h.lstrip("#").strip() for h in data.hashtags if h.strip()]
    if data.overrides is not None:
        p.overrides = {k: v for k, v in data.overrides.items() if v and (k in uploadpost.PLATFORMS or k == "youtube_title")}
    if data.options is not None:
        p.options = dict(p.options or {}) | {k: v for k, v in data.options.items() if k in OPTION_KEYS}
    if data.ai_label is not None:
        p.ai_label = data.ai_label
    if data.scheduled_at is not None:
        p.scheduled_at, p.when = _future(data.scheduled_at), "at"
    await session.commit()
    await _sync_telegram(session, p, "Изменено на сайте")
    return await _view(session, p, user)


class ApproveIn(BaseModel):
    when: Literal["now", "slot", "at"] = "now"
    at: datetime | None = None


@router.post("/publications/{pub_id}/approve")
async def approve_publication(pub_id: str, data: ApproveIn, user: User = Depends(current_user),
                              session: AsyncSession = Depends(get_session)):
    p = await _own(session, user, pub_id, lock=True)
    if p.status not in ("awaiting", "scheduled"):
        raise HTTPException(409, "Публикация не ждёт одобрения")
    if data.when == "at" and not data.at:
        raise HTTPException(400, "Укажите время")
    publishing.approve(p, publishing.publish_settings(user), data.when, _future(data.at))
    await session.commit()
    await _sync_telegram(session, p, "Одобрено на сайте")
    return await _view(session, p, user)


@router.post("/publications/{pub_id}/reject")
async def reject_publication(pub_id: str, user: User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    p = await _own(session, user, pub_id, lock=True)
    if p.status not in ("new", "awaiting"):
        raise HTTPException(409, "Публикацию уже нельзя отклонить")
    p.status = "rejected"
    await session.commit()
    await _sync_telegram(session, p)
    return await _view(session, p, user)


@router.post("/publications/{pub_id}/cancel")
async def cancel_publication(pub_id: str, user: User = Depends(current_user),
                             session: AsyncSession = Depends(get_session)):
    """Снять с расписания: ролик снова ждёт решения."""
    p = await _own(session, user, pub_id, lock=True)
    if p.status != "scheduled":
        raise HTTPException(409, "Публикация не в расписании")
    p.status = "awaiting"
    await session.commit()
    await _sync_telegram(session, p, "Снято с расписания")
    return await _view(session, p, user)


@router.post("/publications/{pub_id}/retry")
async def retry_publication(pub_id: str, user: User = Depends(current_user),
                            session: AsyncSession = Depends(get_session)):
    p = await _own(session, user, pub_id, lock=True)
    if p.status not in ("failed", "partial"):
        raise HTTPException(409, "Повторить можно только неудачную публикацию")
    gen = await session.get(Generation, p.generation_id)
    if gen is None or gen.status != "completed":
        raise HTTPException(409, "Ролик не готов")
    bot.retry(p)
    await session.commit()
    await _sync_telegram(session, p)
    return await _view(session, p, user)


@router.post("/publications/{pub_id}/redo")
async def redo_publication(pub_id: str, user: User = Depends(current_user),
                           session: AsyncSession = Depends(get_session)):
    p = await _own(session, user, pub_id, lock=True)
    if p.status not in ("awaiting", "new"):
        raise HTTPException(409, "Переделать можно ролик, который ждёт решения")
    try:
        new_pub = await publishing.redo(session, user, p)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    await session.commit()
    await _sync_telegram(session, p)
    return await _view(session, new_pub, user)
