"""Публикации: подписи от ИИ, одобрение, расписание, отправка в Upload-Post и проверка результата."""
from __future__ import annotations

import copy
import json
import logging
import re
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import budget, llm, uploadpost
from .models import CatalogModel, Generation, Publication, User, new_id, now
from .storage import get_storage
from .store import get_key, stopped

log = logging.getLogger("ways.publishing")

DEFAULT_PUBLISH: dict = {
    "profile": "",                       # профиль Upload-Post
    "platforms": ["tiktok", "instagram", "youtube"],
    "approval": True,                    # спрашивать одобрение перед публикацией
    "auto_send": True,                   # каждый готовый ролик сразу на одобрение
    "when": "now",                       # после одобрения: now — сразу, slot — в ближайший слот
    "slots": ["10:00", "19:00"],
    "timezone": "Europe/Riga",
    "caption": {
        "auto": True,                    # писать подпись ИИ
        "language": "русский",
        "tone": "живой и простой, без канцелярита",
        "length": "short",               # short | medium | long
        "hashtags": 5,
        "emoji": True,
        "signature": "",                 # добавляется в конец каждой подписи
        "extra": "",                     # свои пожелания для ИИ
    },
    "tiktok_privacy": "",                # пусто — как в аккаунте
    "youtube_privacy": "public",
    "instagram_type": "REELS",
    "first_comment": "",
}

DEFAULT_ALERTS = {"gen_failed": True, "pub_failed": True, "published": True, "system": True}

ACTIVE = ("new", "awaiting", "scheduled", "publishing")
FAILED_GEN = ("failed", "nsfw", "canceled")
MAX_SUBMIT_ATTEMPTS = 5
PUBLISH_TIMEOUT = timedelta(hours=6)


def merge(base: dict, extra: dict | None) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        elif k in out:
            out[k] = v
    return out


def publish_settings(user: User) -> dict:
    return merge(DEFAULT_PUBLISH, (user.prefs or {}).get("publish"))


def alert_settings(user: User) -> dict:
    return merge(DEFAULT_ALERTS, (user.prefs or {}).get("alerts"))


def zone(conf: dict) -> ZoneInfo:
    try:
        return ZoneInfo(conf.get("timezone") or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def next_slot(conf: dict, after: datetime | None = None) -> datetime:
    """Ближайшее время из слотов (в часовом поясе пользователя), позже чем after."""
    after = after or datetime.now(UTC)
    tz = zone(conf)
    local = after.astimezone(tz)
    slots = []
    for raw in conf.get("slots") or []:
        try:
            h, m = (int(x) for x in str(raw).split(":")[:2])
            slots.append(time(h, m))
        except (ValueError, TypeError):
            continue
    if not slots:
        return after
    for day in range(0, 8):
        date = (local + timedelta(days=day)).date()
        for t in sorted(slots):
            candidate = datetime.combine(date, t, tzinfo=tz)
            if candidate > local + timedelta(minutes=1):
                return candidate.astimezone(UTC)
    return after


def tomorrow_first_slot(conf: dict) -> datetime:
    tz = zone(conf)
    start = (datetime.now(UTC).astimezone(tz) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return next_slot(conf, start.astimezone(UTC) - timedelta(minutes=2))


def fmt_time(at: datetime | None, conf: dict) -> str:
    if not at:
        return ""
    local = at.astimezone(zone(conf))
    months = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
    return f"{local.day} {months[local.month - 1]} {local:%H:%M}"


# ------------------------------------------------------------------ тексты

def hashtag_text(tags: list[str]) -> str:
    clean = []
    for t in tags or []:
        t = re.sub(r"[^\w]", "", str(t).lstrip("#"), flags=re.UNICODE)
        if t and t.lower() not in [c.lower() for c in clean]:
            clean.append(t)
    return " ".join("#" + t for t in clean)


def full_text(p: Publication, conf: dict | None = None) -> str:
    parts = [p.caption.strip()]
    tags = hashtag_text(p.hashtags)
    if tags:
        parts.append(tags)
    signature = ((conf or {}).get("caption") or {}).get("signature", "").strip() or p.options.get("signature", "")
    if signature:
        parts.append(signature)
    return "\n\n".join(x for x in parts if x)


def text_for(p: Publication, platform: str, conf: dict | None = None) -> str:
    custom = (p.overrides or {}).get(platform)
    text = custom.strip() if isinstance(custom, str) and custom.strip() else full_text(p, conf)
    limit = uploadpost.TEXT_LIMITS.get(platform)
    return text[:limit] if limit else text


def build_payload(p: Publication, gen: Generation, conf: dict | None = None) -> dict:
    video = next((f for f in gen.files or [] if f.get("kind") == "video"), None)
    if not video:
        raise ValueError("У ролика нет видеофайла")
    url = get_storage().public_url(video["key"])
    title = (p.title or p.caption or gen.prompt or "Видео").strip().splitlines()[0][:uploadpost.TEXT_LIMITS["youtube_title"]]
    text = full_text(p, conf)
    opts = p.options or {}
    payload = {
        "user": p.profile, "platform": list(p.platforms), "video": url, "title": title,
        "description": text, "async_upload": True, "request_id": p.request_id, "external_id": p.id,
        # метка «создано ИИ»: общий флаг + отдельные поля сетей
        "is_ai_generated": bool(p.ai_label), "facebook_is_ai_generated": bool(p.ai_label),
    }
    for platform in p.platforms:
        if platform == "youtube":
            payload["youtube_title"] = (p.overrides or {}).get("youtube_title") or title
            payload["youtube_description"] = text_for(p, "youtube", conf)
            payload["privacyStatus"] = opts.get("youtube_privacy") or "public"
        elif platform == "instagram":
            payload["instagram_description"] = text_for(p, "instagram", conf)
            payload["media_type"] = opts.get("instagram_type") or "REELS"
        elif platform in ("tiktok", "x", "threads", "bluesky", "pinterest", "linkedin", "facebook", "telegram"):
            payload[f"{platform}_title"] = text_for(p, platform, conf)
    if "tiktok" in p.platforms and opts.get("tiktok_privacy"):
        payload["privacy_level"] = opts["tiktok_privacy"]
    if opts.get("first_comment"):
        payload["first_comment"] = opts["first_comment"]
    return payload


CAPTION_SYSTEM = (
    "Ты пишешь подписи к коротким вертикальным роликам для соцсетей (TikTok, Reels, Shorts). "
    "Верни только JSON без пояснений и без markdown: "
    '{"title": "заголовок до 90 символов", "caption": "текст подписи", "hashtags": ["тег1", "тег2"]}. '
    "Хештеги без знака #. Не выдумывай факты, которых нет в описании ролика. Не обещай того, чего нет в ролике."
)

LENGTHS = {"short": "1–2 коротких предложения", "medium": "3–4 предложения", "long": "до 6–8 предложений"}


def parse_caption(text: str) -> dict:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise llm.LLMError("ИИ вернул подпись не в том формате")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise llm.LLMError("ИИ вернул подпись не в том формате") from exc
    tags = data.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.replace(",", " ").split()
    return {"title": str(data.get("title") or "")[:300], "caption": str(data.get("caption") or "")[:3000],
            "hashtags": [str(t).lstrip("#")[:60] for t in tags][:30]}


async def write_caption(session: AsyncSession, user: User, gen: Generation, conf: dict, hint: str = "",
                        previous: str = "") -> dict:
    c = conf.get("caption") or {}
    prompt = (
        f"Описание ролика (промпт генерации): {gen.prompt[:1500]}\n"
        f"Язык подписи: {c.get('language') or 'русский'}\n"
        f"Тон: {c.get('tone') or 'живой'}\n"
        f"Длина: {LENGTHS.get(c.get('length'), LENGTHS['short'])}\n"
        f"Хештегов: {int(c.get('hashtags') or 0)}\n"
        f"Эмодзи: {'можно, умеренно' if c.get('emoji', True) else 'не использовать'}\n"
        f"Площадки: {', '.join(uploadpost.PLATFORMS.get(x, x) for x in conf.get('platforms') or [])}\n"
    )
    if c.get("extra"):
        prompt += f"Пожелания автора: {c['extra'][:1000]}\n"
    if previous:
        prompt += f"Прошлый вариант (напиши заметно другой): {previous[:1000]}\n"
    if hint:
        prompt += f"Что поменять: {hint[:500]}\n"
    result = await llm.ask(session, "caption", CAPTION_SYSTEM, prompt, user_id=user.id)
    return parse_caption(result.text)


def fallback_caption(gen: Generation) -> dict:
    text = (gen.prompt or "").strip()
    first = text.split(".")[0][:90] if text else "Новый ролик"
    return {"title": first, "caption": "", "hashtags": []}


# ------------------------------------------------------------------ создание и действия

def new_publication(user: User, gen: Generation, conf: dict, source: str = "manual", **fields) -> Publication:
    p = Publication(
        user_id=user.id, generation_id=gen.id, status="new", source=source,
        profile=fields.get("profile") or conf.get("profile") or "",
        platforms=list(fields.get("platforms") or conf.get("platforms") or []),
        title=fields.get("title") or "", caption=fields.get("caption") or "",
        hashtags=list(fields.get("hashtags") or []), overrides=dict(fields.get("overrides") or {}),
        options={"tiktok_privacy": conf.get("tiktok_privacy", ""), "youtube_privacy": conf.get("youtube_privacy"),
                 "instagram_type": conf.get("instagram_type"), "first_comment": conf.get("first_comment", ""),
                 "signature": (conf.get("caption") or {}).get("signature", "")} | dict(fields.get("options") or {}),
        ai_label=gen.ai_label if fields.get("ai_label") is None else bool(fields["ai_label"]),
        approval=conf.get("approval", True) if fields.get("approval") is None else bool(fields["approval"]),
        when=fields.get("when") or conf.get("when") or "now",
        scheduled_at=fields.get("scheduled_at"),
    )
    p.id, p.request_id = new_id(), new_id()
    return p


def approve(p: Publication, conf: dict, when: str | None = None, at: datetime | None = None) -> None:
    """Одобрено: ставим время публикации."""
    when = when or p.when or "now"
    if when == "at" and at:
        p.scheduled_at = at
    elif when == "at" and p.scheduled_at:
        pass
    elif when == "slot":
        p.scheduled_at = next_slot(conf)
    else:
        p.scheduled_at = now()
    p.when = when
    p.status, p.error = "scheduled", ""


async def redo(session: AsyncSession, user: User, p: Publication) -> Publication:
    """Переделать ролик: та же модель и параметры, новая генерация и новая публикация с теми же текстами."""
    if await stopped(session):
        raise ValueError("Включён «Стоп всё»")
    gen = await session.get(Generation, p.generation_id)
    model = await session.get(CatalogModel, gen.endpoint_id) if gen else None
    if gen is None or model is None or not model.enabled:
        raise ValueError("Модель ролика недоступна")
    if not await get_key(session, "higgsfield"):
        raise ValueError("Нет ключа Higgsfield")
    params = dict(gen.params)
    if "seed" in params:
        params.pop("seed")
    cost = budget.estimate(model, params)
    error = await budget.check(session, cost)
    if error:
        raise ValueError(error)
    new_gen = Generation(user_id=user.id, endpoint_id=gen.endpoint_id, model_title=gen.model_title,
                         category=gen.category, prompt=gen.prompt, params=params, estimated_cost=cost,
                         ai_label=gen.ai_label, preset_name=gen.preset_name)
    session.add(new_gen)
    await session.flush()
    conf = publish_settings(user)
    new_pub = new_publication(user, new_gen, conf, source="redo", profile=p.profile, platforms=p.platforms,
                              title=p.title, caption=p.caption, hashtags=p.hashtags, overrides=p.overrides,
                              options=p.options, ai_label=p.ai_label, approval=True, when=p.when)
    session.add(new_pub)
    p.status, p.replaced_by = "replaced", new_pub.id
    return new_pub


# ------------------------------------------------------------------ фоновая обработка

async def prepare(session: AsyncSession, p: Publication, gen: Generation, user: User) -> None:
    """Ролик готов: пишем подпись (если пусто) и отправляем на одобрение или сразу в расписание."""
    conf = publish_settings(user)
    if not p.caption and not p.title:
        caption = None
        if (conf.get("caption") or {}).get("auto", True):
            try:
                caption = await write_caption(session, user, gen, conf)
            except llm.LLMError as exc:
                log.warning("Подпись не написана: %s", exc)
                p.error = f"Подпись ИИ не получилась: {str(exc)[:300]}"
        caption = caption or fallback_caption(gen)
        p.title, p.caption, p.hashtags = caption["title"], caption["caption"], caption["hashtags"]
    if p.approval:
        p.status = "awaiting"
    else:
        approve(p, conf)


async def submit(session: AsyncSession, p: Publication, gen: Generation, user: User, key: str) -> None:
    if not p.profile:
        p.status, p.error = "failed", "Не выбран профиль Upload-Post — укажите его в настройках публикации"
        return
    if not p.platforms:
        p.status, p.error = "failed", "Не выбраны соцсети"
        return
    p.attempts += 1
    try:
        payload = build_payload(p, gen, publish_settings(user))
        resp = await uploadpost.upload(key, payload, idempotency_key=f"{p.id}-{p.request_id}")
    except ValueError as exc:
        p.status, p.error = "failed", str(exc)
        return
    except uploadpost.UploadPostError as exc:
        if exc.retryable and p.attempts < MAX_SUBMIT_ATTEMPTS:
            p.error = str(exc)[:1000]
            p.scheduled_at = now() + timedelta(seconds=30 * p.attempts)
        else:
            p.status, p.error = "failed", str(exc)[:1000]
        return
    p.request_id = resp.get("request_id") or p.request_id
    p.status, p.error, p.attempts = "publishing", "", 0
    p.next_check_at = now() + timedelta(seconds=10)
    if resp.get("results"):
        p.results = resp["results"]


def summarize(results: list[dict]) -> tuple[str, str]:
    ok = [r for r in results if r.get("success")]
    bad = [r for r in results if not r.get("success") and not r.get("skipped")]
    skipped = [r for r in results if r.get("skipped")]
    errors = "; ".join(f"{uploadpost.PLATFORMS.get(r.get('platform'), r.get('platform'))}: "
                       f"{r.get('error') or r.get('message') or 'ошибка'}" for r in bad)
    if skipped:
        names = ", ".join(uploadpost.PLATFORMS.get(r.get("platform"), r.get("platform")) for r in skipped)
        errors = (errors + "; " if errors else "") + f"не подключены: {names}"
    if ok and not bad and not skipped:
        return "published", ""
    if ok:
        return "partial", errors
    return "failed", errors or "Ни одна площадка не приняла ролик"


async def check(session: AsyncSession, p: Publication, key: str) -> None:
    try:
        data = await uploadpost.status(key, p.request_id)
    except uploadpost.UploadPostError as exc:
        p.attempts += 1
        p.error = str(exc)[:1000]
        p.next_check_at = now() + timedelta(seconds=60)
        if p.attempts >= 30:
            p.status = "failed"
        return
    state = data.get("status")
    if data.get("results"):
        p.results = data["results"]
    if state in uploadpost.FINAL:
        if state == "completed":
            p.status, p.error = summarize(p.results)
        else:
            status, errors = summarize(p.results)
            p.status = status if status == "partial" else "failed"
            p.error = errors or data.get("message") or f"Upload-Post: {state}"
        if p.status in ("published", "partial"):
            p.published_at = now()
        return
    age = now() - (p.scheduled_at or p.updated_at or now())
    if age > PUBLISH_TIMEOUT:
        p.status, p.error = "failed", "Upload-Post не закончил публикацию за 6 часов"
        return
    p.attempts = 0
    p.next_check_at = now() + timedelta(seconds=10 if age < timedelta(minutes=10) else 60)


async def process(session: AsyncSession) -> list[tuple[str, Publication]]:
    """Один проход: подготовка, отправка, проверка. Возвращает события для уведомлений."""
    events: list[tuple[str, Publication]] = []
    key = await get_key(session, "uploadpost")
    halted = await stopped(session)

    rows = (await session.scalars(select(Publication).where(Publication.status == "new")
                                  .order_by(Publication.created_at).limit(10).with_for_update(skip_locked=True))).all()
    for p in rows:
        gen = await session.get(Generation, p.generation_id)
        user = await session.get(User, p.user_id)
        if gen is None or user is None:
            p.status, p.error = "failed", "Ролик удалён"
        elif gen.status in FAILED_GEN:
            p.status, p.error = "failed", f"Ролик не получился: {gen.error or gen.status}"
            events.append(("failed", p))
        elif gen.status == "completed":
            await prepare(session, p, gen, user)
            if p.status == "awaiting":
                events.append(("awaiting", p))
        await session.commit()

    if not key or halted:
        return events
    due = or_(Publication.scheduled_at.is_(None), Publication.scheduled_at <= now())
    rows = (await session.scalars(select(Publication).where(Publication.status == "scheduled", due)
                                  .order_by(Publication.scheduled_at).limit(10).with_for_update(skip_locked=True))).all()
    for p in rows:
        gen = await session.get(Generation, p.generation_id)
        user = await session.get(User, p.user_id)
        await submit(session, p, gen, user, key)
        if p.status == "failed":
            events.append(("failed", p))
        await session.commit()

    due = or_(Publication.next_check_at.is_(None), Publication.next_check_at <= now())
    rows = (await session.scalars(select(Publication).where(Publication.status == "publishing", due)
                                  .limit(20).with_for_update(skip_locked=True))).all()
    for p in rows:
        await check(session, p, key)
        if p.status in ("published", "partial", "failed"):
            events.append((p.status, p))
        await session.commit()
    return events


async def auto_create(session: AsyncSession, gen: Generation) -> Publication | None:
    """Готовый ролик сразу на одобрение, если это включено в настройках."""
    if gen.category != "video":
        return None
    if gen.job_id and not gen.endpoint_id.startswith("ways/"):
        return None  # сцена, из которой задача собирает ролик (видео из ссылки, UGC), — не готовый ролик
    if gen.run_id:
        return None  # ролик заказан сценарием — публикует его шаг сценария
    exists = await session.scalar(select(Publication.id).where(Publication.generation_id == gen.id).limit(1))
    if exists:
        return None
    user = await session.get(User, gen.user_id)
    if user is None:
        return None
    conf = publish_settings(user)
    if not conf.get("auto_send"):
        return None
    p = new_publication(user, gen, conf, source="auto", approval=True)
    session.add(p)
    return p


def pub_view(p: Publication, gen: Generation | None = None, conf: dict | None = None) -> dict:
    data = {
        "id": p.id, "generation_id": p.generation_id, "status": p.status, "profile": p.profile,
        "platforms": p.platforms, "title": p.title, "caption": p.caption, "hashtags": p.hashtags,
        "overrides": p.overrides, "options": {k: v for k, v in (p.options or {}).items() if not k.startswith("_")},
        "ai_label": p.ai_label, "approval": p.approval, "when": p.when,
        "scheduled_at": p.scheduled_at.isoformat() if p.scheduled_at else None,
        "results": [{"platform": r.get("platform"), "success": bool(r.get("success")),
                     "url": r.get("post_url") or r.get("url"), "error": r.get("error") or r.get("message") or "",
                     "skipped": bool(r.get("skipped"))} for r in p.results or []],
        "error": p.error, "source": p.source, "replaced_by": p.replaced_by,
        "telegram": bool(p.tg_message_id),
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "published_at": p.published_at.isoformat() if p.published_at else None,
        "text": full_text(p, conf),
    }
    if gen is not None:
        storage = get_storage()
        video = next((f for f in gen.files or [] if f.get("kind") == "video"), None)
        data["generation"] = {"id": gen.id, "status": gen.status, "prompt": gen.prompt, "model_title": gen.model_title,
                              "cost": float(gen.cost or gen.estimated_cost or 0),
                              "video_url": storage.url(video["key"]) if video else None}
    return data
