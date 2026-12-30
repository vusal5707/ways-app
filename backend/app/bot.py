"""Telegram-бот: привязка аккаунта, ролики на одобрение с кнопками, уведомления.

Бот работает внутри обработчика (worker) через getUpdates, отдельный сервер или вебхук не нужны.
Кнопки принимаются только из чата, привязанного к владельцу публикации."""
from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from . import db, publishing, ss_bot, telegram, uploadpost
from .models import Generation, Publication, User, new_id, now
from .storage import get_storage
from .store import get_key, get_setting, put_setting

log = logging.getLogger("ways.bot")

LINK_TTL = timedelta(minutes=30)

STATUS_LINE = {
    "awaiting": "⏳ Ждёт вашего решения",
    "scheduled": "🕒 Одобрено",
    "publishing": "🚀 Публикуется…",
    "published": "✅ Опубликовано",
    "partial": "⚠️ Опубликовано не везде",
    "failed": "❌ Не опубликовано",
    "rejected": "🗑 Отклонено",
    "canceled": "Отменено",
    "replaced": "🔁 Ролик переделывается, новый придёт отдельным сообщением",
}


# ------------------------------------------------------------------ привязка

def new_link_code(user: User) -> str:
    code = secrets.token_urlsafe(9).replace("-", "").replace("_", "")[:12]
    prefs = dict(user.prefs or {})
    prefs["tg_link"] = {"code": code, "exp": (datetime.now(UTC) + LINK_TTL).isoformat()}
    user.prefs = prefs
    return code


def linked_chat(user: User | None) -> str | None:
    tg = (user.prefs or {}).get("telegram") if user else None
    return str(tg["chat_id"]) if tg and tg.get("chat_id") else None


async def user_by_chat(session, chat_id: str) -> User | None:
    for user in (await session.scalars(select(User))).all():
        if linked_chat(user) == str(chat_id):
            return user
    return None


async def link(session, token: str, chat: dict, sender: dict, code: str) -> None:
    for user in (await session.scalars(select(User))).all():
        info = (user.prefs or {}).get("tg_link") or {}
        if not info.get("code") or not secrets.compare_digest(str(info["code"]), code):
            continue
        try:
            fresh = datetime.fromisoformat(info["exp"]) > datetime.now(UTC)
        except (KeyError, ValueError):
            fresh = False
        if not fresh:
            break
        prefs = dict(user.prefs or {})
        prefs.pop("tg_link", None)
        prefs["telegram"] = {"chat_id": str(chat["id"]), "username": sender.get("username") or "",
                             "name": " ".join(x for x in (sender.get("first_name"), sender.get("last_name")) if x),
                             "linked_at": now().isoformat()}
        user.prefs = prefs
        await session.commit()
        await telegram.send_text(token, chat["id"], "✅ Готово, аккаунт привязан. Сюда будут приходить ролики на "
                                                    "одобрение и уведомления.")
        return
    await telegram.send_text(token, chat["id"], "Код не подошёл или устарел. Нажмите «Привязать Telegram» в "
                                                "настройках сайта ещё раз.")


# ------------------------------------------------------------------ сообщение с роликом

def caption_text(p: Publication, gen: Generation | None, conf: dict, note: str = "") -> str:
    esc = telegram.esc
    lines = []
    if p.title:
        lines.append(f"<b>{esc(p.title)}</b>")
    text = publishing.full_text(p, conf)
    if text:
        lines.append(esc(text[:600]) + ("…" if len(text) > 600 else ""))
    platforms = ", ".join(uploadpost.PLATFORMS.get(x, x) for x in p.platforms) or "соцсети не выбраны"
    meta = f"📍 {platforms}"
    if p.ai_label:
        meta += " · метка ИИ"
    if gen is not None:
        meta += f" · {esc(gen.model_title)}"
        if gen.cost:
            meta += f" · ${float(gen.cost):.2f}"
    lines.append(meta)
    status = STATUS_LINE.get(p.status, p.status)
    if p.status == "scheduled" and p.scheduled_at:
        status += f", публикация {publishing.fmt_time(p.scheduled_at, conf)}"
    if p.status in ("published", "partial"):
        links = [f'<a href="{esc(r["post_url"])}">{esc(uploadpost.PLATFORMS.get(r.get("platform"), r.get("platform")))}</a>'
                 for r in p.results or [] if r.get("success") and str(r.get("post_url") or "").startswith("http")]
        if links:
            status += ": " + ", ".join(links)
    if p.status in ("failed", "partial") and p.error:
        status += f"\n{esc(p.error[:300])}"
    lines.append(status)
    if note:
        lines.append(f"<i>{esc(note)}</i>")
    return "\n\n".join(lines)


def buttons(p: Publication, conf: dict, menu: str = "") -> dict | None:
    k = p.id
    if p.status == "awaiting":
        if menu == "later":
            first = publishing.fmt_time(publishing.next_slot(conf), conf)
            return telegram.keyboard([
                [("Через 1 час", f"p:l1:{k}"), ("Через 3 часа", f"p:l3:{k}")],
                [(f"В слот {first}", f"p:slot:{k}"), ("Завтра", f"p:l24:{k}")],
                [("← Назад", f"p:back:{k}")],
            ])
        return telegram.keyboard([
            [("✅ Опубликовать", f"p:ok:{k}"), ("⏰ Позже", f"p:later:{k}")],
            [("✏️ Своя подпись", f"p:edit:{k}"), ("✨ Другая подпись", f"p:cap:{k}")],
            [("🔁 Переделать ролик", f"p:redo:{k}"), ("🗑 Отклонить", f"p:no:{k}")],
        ])
    if p.status == "scheduled":
        return telegram.keyboard([[("🚀 Сейчас", f"p:ok:{k}"), ("↩️ Отменить", f"p:undo:{k}")]])
    if p.status in ("failed", "partial"):
        return telegram.keyboard([[("🔁 Повторить", f"p:retry:{k}")]])
    return None


async def send_for_approval(session, token: str, p: Publication) -> None:
    user = await session.get(User, p.user_id)
    chat = linked_chat(user)
    if not chat:
        return
    gen = await session.get(Generation, p.generation_id)
    conf = publishing.publish_settings(user)
    video = next((f for f in (gen.files if gen else []) or [] if f.get("kind") == "video"), None)
    storage = get_storage()
    path = storage.path(video["key"]) if video else None
    msg = await telegram.send_video(token, chat, path, caption_text(p, gen, conf), buttons(p, conf),
                                    fallback_url=storage.public_url(video["key"]) if video else "")
    p.tg_chat_id, p.tg_message_id = chat, msg.get("message_id")
    p.options = dict(p.options or {}) | {"_tg_media": bool(msg.get("video"))}


async def refresh(session, token: str, p: Publication, note: str = "", menu: str = "") -> None:
    if not p.tg_message_id or not p.tg_chat_id:
        return
    user = await session.get(User, p.user_id)
    gen = await session.get(Generation, p.generation_id)
    conf = publishing.publish_settings(user)
    try:
        await telegram.edit(token, p.tg_chat_id, p.tg_message_id, caption_text(p, gen, conf, note),
                            buttons(p, conf, menu), is_media=(p.options or {}).get("_tg_media", True))
    except telegram.TelegramError as exc:
        log.warning("Не удалось обновить сообщение: %s", exc)


async def notify(session, token: str | None, user: User | None, kind: str, text: str) -> None:
    """Короткое уведомление, если оно включено в настройках."""
    chat = linked_chat(user)
    if not token or not chat or not publishing.alert_settings(user).get(kind, True):
        return
    try:
        await telegram.send_text(token, chat, text)
    except telegram.TelegramError as exc:
        log.warning("Уведомление не отправлено: %s", exc)


async def handle_events(session, token: str | None, events: list[tuple[str, Publication]]) -> None:
    """После прохода публикаций: новые ролики на одобрение, обновление сообщений, уведомления."""
    for kind, p in events:
        if not token:
            return
        try:
            if kind == "awaiting" and not p.tg_message_id:
                await send_for_approval(session, token, p)
                await session.commit()
                continue
            if p.tg_message_id:
                await refresh(session, token, p)
            if kind in ("published", "partial", "failed"):
                user = await session.get(User, p.user_id)
                names = ", ".join(uploadpost.PLATFORMS.get(x, x) for x in p.platforms)
                title = telegram.esc(p.title or "ролик")
                if kind == "failed":
                    await notify(session, token, user, "pub_failed",
                                 f"❌ «{title}» не опубликован ({names}): {telegram.esc(p.error[:300])}")
                elif kind == "partial":
                    await notify(session, token, user, "pub_failed",
                                 f"⚠️ «{title}» опубликован не везде: {telegram.esc(p.error[:300])}")
                else:
                    await notify(session, token, user, "published", f"✅ «{title}» опубликован: {names}")
        except telegram.TelegramError as exc:
            log.warning("Telegram: %s", exc)


async def deliver_pending(session, token: str) -> None:
    """Ролики на одобрении, которые ещё не ушли в Telegram (например, бот подключили позже)."""
    rows = (await session.scalars(select(Publication).where(Publication.status == "awaiting",
                                                            Publication.tg_message_id.is_(None))
                                  .order_by(Publication.created_at).limit(5))).all()
    for p in rows:
        user = await session.get(User, p.user_id)
        if not linked_chat(user):
            continue
        try:
            await send_for_approval(session, token, p)
            await session.commit()
        except telegram.TelegramError as exc:
            log.warning("Ролик не отправлен в Telegram: %s", exc)
            return


# ------------------------------------------------------------------ входящие

async def on_callback(session, token: str, cb: dict) -> None:
    data = str(cb.get("data") or "")
    chat_id = str(((cb.get("message") or {}).get("chat") or {}).get("id") or "")
    parts = data.split(":")
    if parts[0] == "ss":  # монитор ss.lv
        user = await user_by_chat(session, chat_id)
        if user is None:
            await telegram.answer(token, cb["id"], "Сначала привяжите аккаунт в настройках сайта")
            return
        await ss_bot.on_callback(session, token, user, chat_id, cb)
        return
    if len(parts) != 3 or parts[0] != "p":
        await telegram.answer(token, cb["id"])
        return
    _, action, pub_id = parts
    p = await session.get(Publication, pub_id, with_for_update=True)
    user = await session.get(User, p.user_id) if p else None
    if p is None or linked_chat(user) != chat_id:
        await telegram.answer(token, cb["id"], "Эта публикация недоступна")
        return
    conf = publishing.publish_settings(user)
    note, reply, menu = "", "", ""
    if action == "later" and p.status == "awaiting":
        menu = "later"
    elif action == "back":
        pass
    elif action in ("ok", "slot", "l1", "l3", "l24") and p.status in ("awaiting", "scheduled"):
        if action == "ok":
            publishing.approve(p, conf, "now")
            reply = "Публикую"
        elif action == "slot":
            publishing.approve(p, conf, "slot")
        elif action == "l24":
            publishing.approve(p, conf, "at", publishing.tomorrow_first_slot(conf))
        else:
            publishing.approve(p, conf, "at", now() + timedelta(hours=1 if action == "l1" else 3))
        reply = reply or f"Опубликую {publishing.fmt_time(p.scheduled_at, conf)}"
    elif action == "undo" and p.status == "scheduled":
        p.status = "awaiting"
        reply = "Публикация отменена, ролик снова ждёт решения"
    elif action == "no" and p.status == "awaiting":
        p.status = "rejected"
        reply = "Отклонено"
    elif action == "edit" and p.status == "awaiting":
        state = await get_setting(session, "tg_edit")
        state[chat_id] = p.id
        await put_setting(session, "tg_edit", state)
        await ss_bot.set_wait(session, chat_id, None)
        await telegram.answer(token, cb["id"])
        await telegram.send_text(token, chat_id, "Пришлите новую подпись одним сообщением. Хештеги можно написать "
                                                 "в конце через #. Отмена: /cancel")
        return
    elif action == "cap" and p.status == "awaiting":
        await telegram.answer(token, cb["id"], "Пишу другую подпись…")
        gen = await session.get(Generation, p.generation_id)
        try:
            c = await publishing.write_caption(session, user, gen, conf, previous=p.caption)
            p.title, p.caption, p.hashtags = c["title"], c["caption"], c["hashtags"]
        except Exception as exc:  # noqa: BLE001
            note = f"Не получилось: {str(exc)[:200]}"
        await session.commit()
        await refresh(session, token, p, note)
        return
    elif action == "redo" and p.status == "awaiting":
        try:
            await publishing.redo(session, user, p)
            reply = "Переделываю ролик"
        except ValueError as exc:
            note = str(exc)
            reply = "Не получилось"
    elif action == "retry" and p.status in ("failed", "partial"):
        retry(p)
        reply = "Пробую ещё раз"
    else:
        reply = "Уже обработано"
    await session.commit()
    await telegram.answer(token, cb["id"], reply)
    await refresh(session, token, p, note, menu)


def retry(p: Publication) -> None:
    """Повтор: только площадки, где не получилось."""
    if p.status == "partial":
        done = {r.get("platform") for r in p.results or [] if r.get("success")}
        p.platforms = [x for x in p.platforms if x not in done]
    p.request_id, p.results, p.error, p.attempts = new_id(), [], "", 0
    p.status, p.scheduled_at = "scheduled", now()


def split_hashtags(text: str) -> tuple[str, list[str]]:
    words = text.strip().split()
    tags = []
    while words and words[-1].startswith("#"):
        tags.insert(0, words.pop().lstrip("#"))
    caption = text.strip()
    if tags:
        cut = caption.rfind("#" + tags[0])
        caption = caption[:cut].rstrip() if cut > 0 else " ".join(words)
    return caption, tags


async def on_message(session, token: str, msg: dict) -> None:
    chat = msg.get("chat") or {}
    if chat.get("type") != "private":
        return
    text = (msg.get("text") or "").strip()
    chat_id = str(chat.get("id"))
    if text.startswith("/start"):
        code = text.split(maxsplit=1)[1].strip() if " " in text else ""
        if code:
            await link(session, token, chat, msg.get("from") or {}, code)
        elif await user_by_chat(session, chat_id):
            await telegram.send_text(token, chat_id, "Аккаунт уже привязан. Ролики на одобрение придут сюда.")
        else:
            await telegram.send_text(token, chat_id, "Привет! Чтобы привязать бота, откройте сайт → Настройки → "
                                                     "«Привязать Telegram».")
        return
    user = await user_by_chat(session, chat_id)
    if user is None:
        return
    state = await get_setting(session, "tg_edit")
    if text == "/cancel":
        if state.pop(chat_id, None):
            await put_setting(session, "tg_edit", state)
        if await ss_bot.on_text(session, token, user, chat_id, text):
            return
        await telegram.send_text(token, chat_id, "Хорошо, ничего не меняю.")
        return
    if text == "/queue":
        rows = (await session.scalars(select(Publication).where(Publication.user_id == user.id,
                                                                Publication.status.in_(("awaiting", "scheduled")))
                                      .order_by(Publication.created_at))).all()
        conf = publishing.publish_settings(user)
        lines = [f"• {telegram.esc(p.title or 'без названия')}: "
                 + ("ждёт решения" if p.status == "awaiting" else f"в {publishing.fmt_time(p.scheduled_at, conf)}")
                 for p in rows]
        await telegram.send_text(token, chat_id, "\n".join(lines) or "Очередь пуста.")
        return
    pub_id = state.get(chat_id)
    if pub_id and text:
        state.pop(chat_id, None)
        await put_setting(session, "tg_edit", state)
        p = await session.get(Publication, pub_id, with_for_update=True)
        if p is None or p.user_id != user.id or p.status != "awaiting":
            await telegram.send_text(token, chat_id, "Эта публикация уже обработана.")
            return
        p.caption, tags = split_hashtags(text[:3000])
        if tags:
            p.hashtags = tags
        await session.commit()
        await refresh(session, token, p, "Подпись обновлена")
        await telegram.send_text(token, chat_id, "Подпись обновлена ✅")
        return
    if text and await ss_bot.on_text(session, token, user, chat_id, text):
        return
    if msg.get("voice"):
        await ss_bot.on_voice(session, token, user, chat_id, msg["voice"])
        return
    await telegram.send_text(token, chat_id, "Команды: /queue — очередь публикаций, /ss — поиски на ss.lv, /cancel — "
                                             "отменить ввод.\n\nЧтобы следить за ss.lv, напишите, например: айфон 14 про "
                                             "до 400")


async def handle_update(token: str, update: dict) -> None:
    async with db.SessionLocal() as session:
        try:
            if "callback_query" in update:
                await on_callback(session, token, update["callback_query"])
            elif "message" in update:
                await on_message(session, token, update["message"])
        except telegram.TelegramError as exc:
            log.warning("Telegram: %s", exc)


async def run() -> None:
    """Бесконечный цикл получения сообщений. Токен перечитывается — бота можно добавить или сменить в админке."""
    webhook_cleared_for = None
    while True:
        async with db.SessionLocal() as session:
            token = await get_key(session, "telegram")
            offset = int((await get_setting(session, "tg_offset")).get("offset") or 0)
        if not token:
            await asyncio.sleep(10)
            continue
        try:
            if webhook_cleared_for != token:
                await telegram.call(token, "deleteWebhook", {"drop_pending_updates": "false"})
                webhook_cleared_for = token
                await ss_bot.menu_button(token)
            items = await telegram.updates(token, offset)
        except telegram.TelegramError as exc:
            log.warning("Telegram: %s", exc)
            await asyncio.sleep(15)
            continue
        for update in items:
            offset = max(offset, int(update.get("update_id", 0)) + 1)
            await handle_update(token, update)
        if items:
            async with db.SessionLocal() as session:
                await put_setting(session, "tg_offset", {"offset": offset})
