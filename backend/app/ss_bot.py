"""Монитор ss.lv в Telegram: карточки объявлений, сводки, создание и настройка поисков кнопками и текстом.

Работает в том же боте, что и публикации. Все кнопки начинаются с «ss:»."""
from __future__ import annotations

import asyncio
import logging
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select

from . import db, publishing, ss_ai, ss_filters, ss_monitor, ss_parse, telegram, transcribe
from .config import settings as config
from .models import SpendEntry, SsAd, SsHit, SsSearch, SsSection, User, now
from .ss_filters import money
from .store import get_key, get_setting, put_setting, stopped

log = logging.getLogger("ways.ss.bot")
esc = telegram.esc

DEFAULT_CONF = {"quiet_on": True, "quiet_from": "23:00", "quiet_to": "08:00", "digest_at": "19:00"}
CHUNK = 12          # объявлений в одном сообщении-списке: лимит Telegram 4096 знаков
BURST = 6           # больше стольких новых объявлений за раз — одним списком
STATE_TTL = timedelta(hours=1)
HELP = ("🔎 <b>Монитор ss.lv</b>\n\nНапишите, что искать, обычными словами:\n"
        "• <code>айфон 14 про 128 до 400</code>\n• <code>гольф дизель от 2003 года до 1000</code>\n"
        "или пришлите ссылку на раздел ss.lv. Можно и голосом.\n\n/ss — мои поиски\n/fav — избранное\n/quiet — тихие часы и сводка")


def settings(user: User) -> dict:
    return DEFAULT_CONF | ((user.prefs or {}).get("ss") or {})


def clean_time(raw: str) -> str:
    m = re.fullmatch(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*", raw)
    if not m or int(m.group(1)) > 23 or int(m.group(2) or 0) > 59:
        raise ValueError("Время пишется так: 23:00")
    return f"{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}"


def is_quiet(user: User, at: datetime | None = None) -> bool:
    conf = settings(user)
    if not conf["quiet_on"] or conf["quiet_from"] == conf["quiet_to"]:
        return False
    local = (at or now()).astimezone(publishing.zone(publishing.publish_settings(user))).strftime("%H:%M")
    a, b = conf["quiet_from"], conf["quiet_to"]
    return a <= local < b if a < b else local >= a or local < b


def digest_due(user: User, s: SsSearch, oldest: datetime, at: datetime | None = None) -> bool:
    """Пора ли слать сводку. oldest — когда появилась самая старая неотправленная находка."""
    at = at or now()
    if s.mode == "hourly":
        return s.digest_at is None or at - s.digest_at >= timedelta(hours=1)
    tz = publishing.zone(publishing.publish_settings(user))
    local = at.astimezone(tz)
    h, m = map(int, settings(user)["digest_at"].split(":"))
    slot = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if local < slot:
        slot -= timedelta(days=1)
    # то, что нашлось после назначенного времени, ждёт следующего
    return (s.digest_at or s.created_at) < slot and oldest <= slot


# ------------------------------------------------------------------ тексты

def ad_name(ad: SsAd, s: SsSearch | None = None) -> str:
    """«iPhone 14 Pro, 128 GB» или «Golf 4, 2003, 1.9D». Если модели в таблице нет, берём название раздела."""
    base = next((x["name"] for x in (s.sections if s else []) if x["path"] == ad.section), "") or ad.model or ad.title[:60]
    if ad.model and ss_filters.kind_of(ad.section) == "cars" and re.search(r"\d", ad.model):
        base = f"{base.split()[0]} {ad.model}"  # раздел «BMW 3-я серия», модель «320»
    parts = [base]
    if ad.memory:
        parts.append(f"{ad.memory} GB")
    if ad.year:
        parts.append(str(ad.year))
    if ad.engine:
        parts.append(ad.engine)
    return ", ".join(parts)


def card(ad: SsAd, hit: SsHit, s: SsSearch, body_len: int = 350) -> str:
    head = "📉 Подешевело" if hit.kind == "drop" else "🔔 Новое"
    price = f"<b>{money(ad.price)}</b>"
    if hit.kind == "drop" and hit.old_price and ad.price is not None and hit.old_price > ad.price:
        price += f" <s>{money(hit.old_price)}</s> (−{money(hit.old_price - ad.price)})"
    lines = [f"{head} · {esc(s.name)}", f"{price}\n<b>{esc(ad_name(ad, s))}</b>"]
    facts = [x for x in (ad.city, ad.condition, f"{ad.mileage // 1000} тыс. км" if ad.mileage else "",
                         ss_filters.GEARBOX_NAMES.get(ad.gearbox, "")) if x]
    if facts:
        lines.append(esc(" · ".join(facts)))
    body = ad.text or ad.title
    if body:
        lines.append(esc(body[:body_len]) + ("…" if len(body) > body_len else ""))
    if hit.cheap:
        lines.append("⚠️ Подозрительно дёшево: возможны обман, блокировка или неисправность")
    if missing := ss_filters.unknown(ad, s.filters):
        lines.append(f"❔ Не указано: {', '.join(missing)}")
    text = "\n\n".join(lines)
    # подпись к фото — до 1024 знаков; обрезать готовый HTML нельзя, поэтому укорачиваем описание
    return text if len(text) <= 1024 or body_len <= 50 else card(ad, hit, s, body_len - 100)


def app_url(path: str = "") -> str:
    """Адрес мини-приложения. Telegram открывает только https."""
    base = config.public_base_url.rstrip("/")
    return f"{base}/ss{path}" if base.startswith("https://") else ""


def with_app(markup: dict, text: str, path: str = "") -> dict:
    if url := app_url(path):
        markup["inline_keyboard"].append([{"text": text, "web_app": {"url": url}}])
    return markup


async def menu_button(token: str) -> None:
    """Кнопка приложения рядом с полем ввода."""
    if url := app_url():
        try:
            await telegram.call(token, "setChatMenuButton", {"menu_button": {
                "type": "web_app", "text": "ss.lv", "web_app": {"url": url}}})
        except telegram.TelegramError as exc:
            log.warning("Кнопка приложения не поставлена: %s", exc)


CSDD_URL = "https://e.csdd.lv/"


def card_buttons(ad: SsAd, hit: SsHit, ai: bool = False) -> dict:
    rows = telegram.keyboard([[("★ В избранном" if hit.favorite else "☆ В избранное", f"ss:fav:{hit.id}"),
                               ("🙈 Скрыть", f"ss:hide:{hit.id}")]])
    rows["inline_keyboard"].insert(0, [{"text": "Открыть на ss.lv", "url": ad.url}])
    if ai:
        rows["inline_keyboard"].append([{"text": "🤖 Разбор и торг", "callback_data": f"ss:ai:{hit.id}"}])
    if ss_filters.kind_of(ad.section) == "cars":
        rows["inline_keyboard"].append([{"text": "🚗 Проверить пробег на CSDD", "url": CSDD_URL}])
    return with_app(rows, "📝 Подробнее: цена, статус, заметки", f"/ad/{hit.id}")


def ad_line(ad: SsAd, hit: SsHit | None = None, s: SsSearch | None = None) -> str:
    mark = "📉 " if hit and hit.kind == "drop" and hit.old_price else ""
    where = f" · {esc(ad.city)}" if ad.city else ""
    gone = " · <i>снято</i>" if not ad.active else ""
    return f'{mark}<b>{money(ad.price)}</b> <a href="{esc(ad.url)}">{esc(ad_name(ad, s))}</a>{where}{gone}'


def search_text(s: SsSearch, checked: datetime | None, total: int) -> str:
    lines = [f"<b>{esc(s.name)}</b>" + (" · ⏸ на паузе" if s.paused else "")]
    if d := ss_filters.describe(s.filters):
        lines.append(esc(d))
    names = ", ".join(x["name"] for x in s.sections)
    lines.append(f"Разделы: {esc(names)}")
    if s.filters.get("words_not"):
        lines.append(f"Не показываю: {esc(', '.join(s.filters['words_not']))}")
    lines.append(f"Уведомления: {ss_filters.MODES[s.mode]}"
                 + (", о снижении цены" if s.notify_drop else "")
                 + (f"; дешевле {money(s.urgent_below)} — даже ночью" if s.urgent_below else ""))
    ago = f"проверено {max(0, int((now() - checked).total_seconds() // 60))} мин назад" if checked else "ещё не проверялся"
    lines.append(f"Сейчас подходит: {total} · {ago}")
    return "\n".join(lines)


def search_buttons(s: SsSearch) -> dict:
    k = s.id
    return telegram.keyboard([
        [("📋 Показать подходящие", f"ss:show:{k}")],
        [("💶 Цена", f"ss:price:{k}"), ("🚫 Стоп-слова", f"ss:stop:{k}")],
        [("🔔 " + ss_filters.MODES[s.mode].capitalize(), f"ss:mode:{k}"),
         ("📉 Снижение: " + ("да" if s.notify_drop else "нет"), f"ss:drop:{k}")],
        [("🌙 Срочно, если дешевле", f"ss:urgent:{k}"), ("📄 Копия", f"ss:copy:{k}")],
        [("▶️ Включить" if s.paused else "⏸ Пауза", f"ss:pause:{k}"), ("🗑 Удалить", f"ss:del:{k}")],
        [("← Все поиски", "ss:list:0")],
    ])


async def search_view(session, s: SsSearch) -> tuple[str, dict]:
    checked = await session.scalar(select(func.min(SsSection.checked_at))
                                   .where(SsSection.path.in_([x["path"] for x in s.sections])))
    total = await session.scalar(select(func.count()).select_from(SsHit).join(SsAd, SsAd.id == SsHit.ad_id)
                                 .where(SsHit.search_id == s.id, SsHit.hidden.is_(False), SsAd.active.is_(True)))
    return search_text(s, checked, total or 0), search_buttons(s)


async def list_view(session, user: User) -> tuple[str, dict]:
    rows = (await session.scalars(select(SsSearch).where(SsSearch.user_id == user.id).order_by(SsSearch.id))).all()
    if not rows:
        return HELP, with_app(telegram.keyboard([]), "📱 Открыть приложение")
    buttons = []
    for s in rows:
        limit = s.filters.get("price_max")
        buttons.append([(("⏸ " if s.paused else "🔎 ") + s.name[:40] + (f" · до {money(limit)}" if limit else ""),
                         f"ss:open:{s.id}")])
    return "<b>Мои поиски</b>\n\nНовый поиск: просто напишите, что искать, например " \
           "<code>айфон 14 про до 400</code>", with_app(telegram.keyboard(buttons), "📱 Открыть приложение")


# ------------------------------------------------------------------ отправка

async def send_card(token: str, chat: str, ad: SsAd, hit: SsHit, s: SsSearch, ai: bool = False) -> None:
    text, markup = card(ad, hit, s), card_buttons(ad, hit, ai)
    if ad.images:
        try:
            await telegram.call(token, "sendPhoto", {"chat_id": chat, "photo": ad.images[0], "caption": text[:1024],
                                                     "parse_mode": "HTML", "reply_markup": markup})
            return
        except telegram.TelegramError as exc:
            log.info("Фото не ушло, отправляю текстом: %s", exc)
    await telegram.send_text(token, chat, text, markup)


async def baseline_done(session, token: str, user: User, chat: str, s: SsSearch) -> None:
    """Первая проверка закончена: одна сводка вместо пачки сообщений."""
    rows = (await session.execute(select(SsHit, SsAd).join(SsAd, SsAd.id == SsHit.ad_id)
                                  .where(SsHit.search_id == s.id, SsHit.hidden.is_(False), SsAd.active.is_(True))
                                  .order_by(SsAd.price.nulls_last()))).all()
    if rows:
        lines = [("⚠️ " if hit.cheap else "") + ad_line(ad, None, s) for hit, ad in rows[:5]]
        more = f"\n…и ещё {len(rows) - 5}" if len(rows) > 5 else ""
        text = (f"✅ <b>{esc(s.name)}</b>: слежу. Сейчас подходит объявлений: {len(rows)}, самые дешёвые:\n\n"
                + "\n".join(lines) + more + ("\n\n⚠️ подозрительно дёшево" if any(h.cheap for h, _ in rows[:5]) else "") + "\n\nДальше пишу только о новых и подешевевших.")
    else:
        fit = await ss_monitor.fitting(session, s.sections, s.filters)
        text = (f"✅ <b>{esc(s.name)}</b>: слежу. Сейчас ничего не подходит (просмотрено: {fit['known']})."
                + (f"\n💡 {esc(fit['hint'])}" if fit["hint"] else ""))
    await telegram.send_text(token, chat, text, telegram.keyboard([[("⚙️ Настроить", f"ss:open:{s.id}")]]))


async def deliver(session, token: str, user: User, chat: str) -> None:
    quiet = is_quiet(user)
    ai = await ss_ai.available(session)
    searches = (await session.scalars(select(SsSearch).where(SsSearch.user_id == user.id, SsSearch.paused.is_(False))
                                      .order_by(SsSearch.id))).all()
    for s in searches:
        if s.announce and not s.baseline:
            # сначала снимаем отметку: лучше пропустить сводку, чем слать её по кругу
            s.announce = False
            await session.commit()
            await baseline_done(session, token, user, chat, s)
        rows = (await session.execute(select(SsHit, SsAd).join(SsAd, SsAd.id == SsHit.ad_id)
                                      .where(SsHit.search_id == s.id, SsHit.status == "pending")
                                      .order_by(SsHit.id))).all()
        ready = []
        for hit, ad in rows:
            if hit.hidden or not ad.active:
                hit.status = "silent"
            else:
                ready.append((hit, ad))
        urgent = [(h, a) for h, a in ready if s.urgent_below and a.price is not None and a.price < s.urgent_below]
        if s.mode == "instant":
            batch = urgent if quiet else ready
        elif not quiet and ready and digest_due(user, s, min(h.updated_at for h, _ in ready)):
            batch, s.digest_at = ready, now()
        else:
            batch = urgent
        if not batch:
            await session.commit()
            continue
        single = s.mode == "instant" and len(batch) <= BURST or batch is urgent
        if single:
            for hit, ad in batch[:BURST]:
                await send_card(token, chat, ad, hit, s, ai)
                hit.status, hit.sent_at = "sent", now()
                await session.commit()
        else:
            for start in range(0, len(batch), CHUNK):
                part = batch[start:start + CHUNK]
                text = (f"🔔 <b>{esc(s.name)}</b>: {len(batch)}\n\n" if not start else "") \
                    + "\n".join(ad_line(a, h, s) for h, a in part)
                await telegram.send_text(token, chat, text, telegram.keyboard([[("⚙️ Поиск", f"ss:open:{s.id}")]]))
                for hit, _ in part:
                    hit.status, hit.sent_at = "sent", now()
                await session.commit()


async def reminders(session, token: str, user: User, chat: str) -> None:
    rows = (await session.execute(select(SsHit, SsAd, SsSearch).join(SsAd, SsAd.id == SsHit.ad_id)
                                  .join(SsSearch, SsSearch.id == SsHit.search_id)
                                  .where(SsSearch.user_id == user.id, SsHit.remind_at <= now()).limit(10))).all()
    for hit, ad, s in rows:
        text = f"⏰ <b>Напоминание</b>\n\n{ad_line(ad, None, s)}"
        if hit.stage:
            text += f"\nСтатус: {ss_filters.STAGES[hit.stage]}"
        if hit.note:
            text += f"\n\n{esc(hit.note[:1000])}"
        await telegram.send_text(token, chat, text, card_buttons(ad, hit, await ss_ai.available(session)))
        hit.remind_at = None
        await session.commit()


async def alerts(session, token: str, user: User, chat: str) -> None:
    """Раз в сутки на раздел: не открывается или вдруг пустой."""
    state = await get_setting(session, "ss_state")
    sent = dict(state.get("alerts") or {})
    used = {x["path"] for s in (await session.scalars(select(SsSearch).where(
        SsSearch.user_id == user.id, SsSearch.paused.is_(False)))).all() for x in s.sections}
    changed = False
    for sec in (await session.scalars(select(SsSection).where(SsSection.path.in_(list(used))))).all():
        broken = sec.errors >= 3 or sec.empty_streak >= ss_monitor.EMPTY_ALERT
        key = f"{user.id}:{sec.path}"
        if not broken:
            changed |= sent.pop(key, None) is not None
            continue
        if key in sent and now() - datetime.fromisoformat(sent[key]) < timedelta(days=1):
            continue
        sent[key], changed = now().isoformat(), True
        why = sec.error or "страница открывается, но объявлений на ней не видно: возможно, ss.lv сменил вёрстку"
        await telegram.send_text(token, chat, f"⚠️ Не могу проверить раздел ss.lv\n{esc(sec.path)}\n{esc(why)}\n\n"
                                              "Продолжаю пробовать.")
    if changed:
        await put_setting(session, "ss_state", (await get_setting(session, "ss_state")) | {"alerts": sent})


async def deliver_all(session, token: str) -> None:
    from .bot import linked_chat
    for user_id in (await session.scalars(select(User.id).order_by(User.id))).all():
        user = await session.get(User, user_id)
        chat = linked_chat(user)
        if not chat:
            continue
        try:
            await reminders(session, token, user, chat)
            await deliver(session, token, user, chat)
            await alerts(session, token, user, chat)
        except telegram.TelegramError as exc:
            await session.rollback()
            log.warning("Уведомления ss.lv не ушли, попробую позже: %s", exc)


# ------------------------------------------------------------------ ввод текста

async def set_wait(session, chat: str, value: dict | None) -> None:
    state = await get_setting(session, "ss_wait")
    state.pop(chat, None)
    if value:
        state[chat] = value | {"at": now().isoformat()}
        edit = await get_setting(session, "tg_edit")
        if edit.pop(chat, None):  # бот ждёт ответа только на последний вопрос, иначе «400» станет подписью ролика
            await put_setting(session, "tg_edit", edit)
    await put_setting(session, "ss_wait", state)


async def get_wait(session, chat: str) -> dict | None:
    value = (await get_setting(session, "ss_wait")).get(chat)
    if value and now() - datetime.fromisoformat(value["at"]) < STATE_TTL:
        return value
    return None


async def propose(session, token: str, chat: str, draft: dict) -> None:
    await set_wait(session, chat, {"do": "draft", "draft": draft})
    lines = [f"Создать поиск <b>{esc(draft['name'])}</b>?"]
    if d := ss_filters.describe(draft["filters"]):
        lines.append(esc(d))
    lines.append("Разделы: " + esc(", ".join(x["name"] for x in draft["sections"])))
    if draft["filters"].get("words_not"):
        lines.append("Не показывать: " + esc(", ".join(draft["filters"]["words_not"])))
    if draft["filters"].get("price_max") is None and not draft["filters"].get("price_by_memory"):
        lines.append("💡 Цена не ограничена. Можно написать заново с ценой, например «до 400».")
    await telegram.send_text(token, chat, "\n".join(lines),
                             telegram.keyboard([[("✅ Создать", "ss:new:0"), ("✖️ Отмена", "ss:cancel:0")]]))


def looks_like_search(text: str) -> bool:
    if re.search(r"(?:^|[\s/.])ss\.(?:lv|com)/", text.lower()):
        return True
    q = ss_filters.parse_query(text)
    f = q.filters
    return bool(q.model) and len(text) <= 200 and bool(q.brand or f["price_max"] or f["year_min"])


async def draft_from(session, text: str) -> dict:
    """Фраза или ссылка → черновик поиска. ValueError — с понятным ответом."""
    link = re.search(r"\S*ss\.(?:lv|com)/\S+", text, re.I)
    if link:
        path = ss_parse.section_path(link.group(0))
        q = ss_filters.parse_query(text.replace(link.group(0), " "))
        parts = path.strip("/").split("/")
        kind = ss_filters.kind_of(path)
        name = " ".join(p.replace("-", " ") for p in parts[-2:]) if kind != "other" else parts[-1].replace("-", " ")
        if not q.kind:
            q.filters["words_not"] += [w for w in ss_filters.STOP_WORDS[kind] if w not in q.filters["words_not"]]
        # слова рядом со ссылкой уточняют модель внутри раздела
        return {"name": (q.model or name).title()[:120], "sections": [{"path": path, "name": name.title()}],
                "filters": ss_filters.clean(q.filters | {"model": q.model})}
    return await draft_query(session, ss_filters.parse_query(text))


async def draft_query(session, q: ss_filters.Query) -> dict:
    sections, problem = await ss_monitor.resolve(session, q)
    if not sections:
        raise ValueError(problem)
    if not q.filters["words_not"]:
        q.filters["words_not"] = list(ss_filters.STOP_WORDS[q.kind])
    name = sections[0]["name"] if len(sections) == 1 else q.model.title()
    if q.filters.get("model"):  # номер внутри серии: «BMW 320», а не «BMW 3-я серия»
        name = f"{name.split()[0]} {q.filters['model'].replace(' ', '').upper()}"
    return {"name": name, "sections": sections, "filters": q.filters}  # модель задана разделом, фильтр не нужен


def has_link(text: str) -> bool:
    return bool(re.search(r"ss\.(?:lv|com)/", text, re.I))


async def smart_draft(session, user_id: int, text: str) -> dict | None:
    """Черновик через ИИ. None — человек не просил ничего искать."""
    q = await ss_ai.understand(session, text, user_id)
    return await draft_query(session, q) if q else None


_tasks: set[asyncio.Task] = set()


def later(token: str, chat: str, work) -> None:
    """ИИ отвечает долго, а бот читает сообщения по одному. Поэтому работа идёт отдельно, со своей сессией базы."""
    async def run() -> None:
        async with db.SessionLocal() as session:
            try:
                try:
                    await work(session)
                except (ss_ai.AiError, transcribe.TranscribeError, ss_parse.SsError, ValueError) as exc:
                    await telegram.send_text(token, chat, f"Не получилось: {esc(str(exc))}")
            except telegram.TelegramError as exc:
                log.warning("Telegram: %s", exc)
            except Exception:
                log.exception("Монитор ss.lv: сбой ИИ")

    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def on_voice(session, token: str, user: User, chat: str, voice: dict) -> None:
    key = await get_key(session, "openai")
    if not key or await stopped(session):
        await telegram.send_text(token, chat, "Голос пока не распознаю: " + (
            "включён «Стоп всё»." if key else "нужен ключ OpenAI (сайт → Админка → Ключи).") + " Напишите текстом.")
        return
    seconds = int(voice.get("duration") or 0)
    if seconds > 60:
        await telegram.send_text(token, chat, "Слишком длинно. Скажите, что искать, за минуту или короче.")
        return
    user_id = user.id

    async def work(s) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "voice.ogg"
            await telegram.download(token, voice["file_id"], path)
            result = await transcribe.transcribe_file(key, path)
        s.add(SpendEntry(user_id=user_id, service="openai", model=transcribe.MODEL, amount=transcribe.cost(seconds),
                         note="ss.lv: голосовой поиск"))
        await s.commit()
        text = " ".join(x["text"] for x in result["segments"]).strip()[:500]
        if not text:
            await telegram.send_text(token, chat, "Ничего не расслышал. Повторите или напишите текстом.")
            return
        await telegram.send_text(token, chat, f"🎙 {esc(text)}")
        if text.startswith("/") or not await on_text(s, token, await s.get(User, user_id), chat, text):
            await telegram.send_text(token, chat, HELP)

    later(token, chat, work)


def ai_texts(ad: SsAd, r: dict, s: SsSearch) -> list[str]:
    """Разбор двумя сообщениями: в одно (4096 знаков) перевод и тексты продавцу не всегда помещаются."""
    def block(title: str, items: list[str]) -> str:
        return f"<b>{title}</b>\n" + "\n".join(f"• {esc(x[:140])}" for x in items) if items else ""

    first = [f"🤖 <b>{esc(ad_name(ad, s))}</b>, {money(ad.price)}", esc(r["summary"][:500]), block("Плюсы", r["pros"]),
             block("Минусы", r["cons"]), block("Проверить", r["risks"]),
             f"<b>На фото</b>\n{esc(r['photos'][:400])}" if r["photos"] else "", block("Спросить", r["questions"])]
    second = [f"<b>Перевод</b>\n{esc(r['translation'][:1500])}" if r["translation"] else "",
              f"💶 Начните торг с <b>{money(r['offer'])}</b>" if r["offer"] else "",
              *(f"<b>Продавцу {name}</b> (нажмите, чтобы скопировать)\n<code>{esc(r[k][:700])}</code>"
                for k, name in (("message_lv", "по-латышски"), ("message_ru", "по-русски")) if r[k])]
    second = [x for x in second if x]
    return ["\n\n".join(x for x in first if x)] + (["\n\n".join(second)] if second else [])


async def on_text(session, token: str, user: User, chat: str, text: str) -> bool:
    """True — сообщение обработано монитором."""
    command = text.split()[0].split("@")[0] if text.startswith("/") else ""
    if command in ("/ss", "/search"):
        await telegram.send_text(token, chat, *await list_view(session, user))
        return True
    if command == "/fav":
        rows = (await session.execute(select(SsHit, SsAd, SsSearch).join(SsAd, SsAd.id == SsHit.ad_id)
                                      .join(SsSearch, SsSearch.id == SsHit.search_id)
                                      .where(SsSearch.user_id == user.id, SsHit.favorite.is_(True))
                                      .order_by(SsHit.updated_at.desc()).limit(CHUNK))).all()
        text = "\n".join(ad_line(ad, hit, s) for hit, ad, s in rows)
        await telegram.send_text(token, chat, f"★ <b>Избранное</b>\n\n{text}" if rows else "В избранном пока пусто.")
        return True
    if command == "/quiet":
        await quiet_menu(token, user, chat)
        return True
    if command:
        if command == "/cancel" and await get_wait(session, chat):
            await set_wait(session, chat, None)
            await telegram.send_text(token, chat, "Хорошо, ничего не меняю.")
            return True
        return False
    wait = await get_wait(session, chat)
    if wait and wait.get("do") not in (None, "draft"):
        try:
            await answer_wait(session, token, user, chat, wait, text)
        except ValueError as exc:
            await telegram.send_text(token, chat, f"{esc(str(exc))}\nПопробуйте ещё раз или /cancel")
        return True
    problem = HELP
    if looks_like_search(text):
        try:
            await propose(session, token, chat, await draft_from(session, text))
            return True
        except ss_parse.SsError as exc:
            await telegram.send_text(token, chat, esc(str(exc)))
            return True
        except ValueError as exc:
            problem = esc(str(exc))
            if has_link(text) or not await ss_ai.available(session):
                await telegram.send_text(token, chat, problem)
                return True
    elif not 2 <= len(text.split()) <= 80 or not await ss_ai.available(session):
        return False
    user_id = user.id

    async def work(s) -> None:
        try:
            draft = await smart_draft(s, user_id, text)
        except ss_ai.AiError as exc:
            log.info("ИИ не помог с поиском: %s", exc)
            await telegram.send_text(token, chat, problem if problem != HELP else esc(str(exc)))
            return
        if draft:
            await propose(s, token, chat, draft)
        else:
            await telegram.send_text(token, chat, problem)

    later(token, chat, work)
    return True


async def answer_wait(session, token: str, user: User, chat: str, wait: dict, text: str) -> None:
    what = wait["do"]
    if what in ("quiet", "digest"):
        prefs = dict(user.prefs or {})
        conf = settings(user)
        if what == "quiet":
            parts = re.split(r"\s*[-–—]\s*|\s+", text.strip())
            if len(parts) != 2:
                raise ValueError("Напишите два времени, например 23:00-08:00")
            conf |= {"quiet_on": True, "quiet_from": clean_time(parts[0]), "quiet_to": clean_time(parts[1])}
        else:
            conf["digest_at"] = clean_time(text)
        prefs["ss"] = conf
        user.prefs = prefs
        await set_wait(session, chat, None)
        await quiet_menu(token, user, chat)
        return
    s = await session.get(SsSearch, wait.get("id"))
    if s is None or s.user_id != user.id:
        await set_wait(session, chat, None)
        raise ValueError("Этот поиск уже удалён")
    if what == "price":
        f = dict(s.filters)
        pairs = re.findall(r"(\d{2,4})\s*(?:gb|гб)?\s*(?::|=|до|-)\s*(\d+)", text.lower())
        if len(pairs) >= 2:
            f["price_by_memory"] = {m: int(p) for m, p in pairs}
        else:
            nums = [int(re.sub(r"\s", "", x)) for x in re.findall(r"\d[\d\s]*", text)]
            if not nums or len(nums) > 2:
                raise ValueError("Напишите число, например 400, или «200-400»")
            f["price_max"], f["price_by_memory"] = nums[-1], {}
            f["price_min"] = nums[0] if len(nums) == 2 else None
        await ss_monitor.update_search(session, s, filters=f)
    elif what == "stop":
        words = [] if text.strip().lower() in ("нет", "убрать", "-") else ss_filters._words(text)
        await ss_monitor.update_search(session, s, filters=dict(s.filters) | {"words_not": words})
    elif what == "urgent":
        value = ss_parse.number(text)
        if value is None:
            raise ValueError("Пришлите число или 0, чтобы выключить")
        s.urgent_below = value or None
        await session.commit()
    await set_wait(session, chat, None)
    await telegram.send_text(token, chat, *await search_view(session, s))


async def quiet_menu(token: str, user: User, chat: str) -> None:
    c = settings(user)
    quiet = f"с {c['quiet_from']} до {c['quiet_to']}" if c["quiet_on"] else "выключены"
    await telegram.send_text(token, chat, f"🌙 Тихие часы: {quiet}\n📋 Ежедневная сводка: в {c['digest_at']}\n\n"
                                          "В тихие часы находки копятся и приходят утром.",
                             telegram.keyboard([[("Выключить тихие часы" if c["quiet_on"] else "Включить тихие часы",
                                                  "ss:qt:0")],
                                                [("Изменить время", "ss:qset:0"), ("Время сводки", "ss:dset:0")]]))


# ------------------------------------------------------------------ кнопки

ASK = {
    "price": "Пришлите новую цену: «400», «200-400» или по памяти: «128: 380, 256: 430». Отмена: /cancel",
    "stop": "Пришлите стоп-слова через запятую. Они заменят текущие. Чтобы убрать все, напишите «нет». Отмена: /cancel",
    "urgent": "Дешевле какой цены писать даже в тихие часы? Пришлите число или 0, чтобы выключить. Отмена: /cancel",
}


async def on_callback(session, token: str, user: User, chat: str, cb: dict) -> None:
    parts = str(cb.get("data") or "").split(":")
    if len(parts) != 3 or not parts[2].isdigit():
        await telegram.answer(token, cb["id"])
        return
    action, key = parts[1], int(parts[2])
    message = cb.get("message") or {}
    mid = message.get("message_id")

    async def show(text: str, markup: dict) -> None:
        await telegram.edit(token, chat, mid, text, markup, is_media=bool(message.get("photo")))

    if action in ("fav", "hide", "ai"):
        hit = await session.get(SsHit, key)
        s = await session.get(SsSearch, hit.search_id) if hit else None
        if s is None or s.user_id != user.id:
            await telegram.answer(token, cb["id"], "Объявление недоступно")
            return
        ad = await session.get(SsAd, hit.ad_id)
        if action == "ai":
            await telegram.answer(token, cb["id"], "Разбираю объявление, это займёт до минуты")
            ad_id, search_id, user_id = ad.id, s.id, user.id

            async def work(own) -> None:
                item = await own.get(SsAd, ad_id)
                result = await ss_ai.analyze(own, item, user_id)
                for part in ai_texts(item, result, await own.get(SsSearch, search_id)):
                    await telegram.send_text(token, chat, part)

            later(token, chat, work)
            return
        if action == "fav":
            hit.favorite = not hit.favorite
            reply = "Добавлено в избранное" if hit.favorite else "Убрано из избранного"
        else:
            # скрываем во всех своих поисках сразу
            mine = select(SsSearch.id).where(SsSearch.user_id == user.id)
            for h in (await session.scalars(select(SsHit).where(SsHit.ad_id == hit.ad_id,
                                                                SsHit.search_id.in_(mine)))).all():
                h.hidden, h.favorite = True, False
            reply = "Больше не покажу"
        await session.commit()
        await telegram.answer(token, cb["id"], reply)
        if action == "fav":
            await show(card(ad, hit, s), card_buttons(ad, hit, await ss_ai.available(session)))
        else:
            try:
                await telegram.call(token, "deleteMessage", {"chat_id": chat, "message_id": mid})
            except telegram.TelegramError:
                await show("🙈 Скрыто", telegram.keyboard([]))
        return
    if action in ("new", "cancel", "list", "qt", "qset", "dset"):
        await telegram.answer(token, cb["id"])
        if action == "list":
            await show(*await list_view(session, user))
        elif action == "cancel":
            await set_wait(session, chat, None)
            await show("Хорошо, поиск не создан.", telegram.keyboard([]))
        elif action == "new":
            wait = await get_wait(session, chat)
            if not wait or wait.get("do") != "draft":
                await show("Черновик устарел. Напишите запрос ещё раз.", telegram.keyboard([]))
                return
            await set_wait(session, chat, None)
            try:
                s = await ss_monitor.create_search(session, user.id, **wait["draft"])
            except ValueError as exc:
                await show(esc(str(exc)), telegram.keyboard([]))
                return
            await show(f"✅ Поиск <b>{esc(s.name)}</b> создан. Просматриваю, что уже есть на ss.lv, и пришлю сводку.",
                       telegram.keyboard([[("⚙️ Настроить", f"ss:open:{s.id}")]]))
        elif action == "qt":
            user.prefs = dict(user.prefs or {}) | {"ss": settings(user) | {"quiet_on": not settings(user)["quiet_on"]}}
            await session.commit()
            await quiet_menu(token, user, chat)
        else:
            await set_wait(session, chat, {"do": "quiet" if action == "qset" else "digest"})
            await telegram.send_text(token, chat, "Пришлите тихие часы, например 23:00-08:00. Отмена: /cancel"
                                     if action == "qset" else "Во сколько присылать сводку? Например 19:00. Отмена: /cancel")
        return
    s = await session.get(SsSearch, key)
    if s is None or s.user_id != user.id:
        await telegram.answer(token, cb["id"], "Поиск не найден")
        return
    if action in ASK:
        await telegram.answer(token, cb["id"])
        await set_wait(session, chat, {"do": action, "id": s.id})
        await telegram.send_text(token, chat, ASK[action])
        return
    if action == "del":
        await telegram.answer(token, cb["id"])
        await show(f"Удалить поиск <b>{esc(s.name)}</b> вместе с его находками и избранным?",
                   telegram.keyboard([[("🗑 Да, удалить", f"ss:del2:{s.id}"), ("← Нет", f"ss:open:{s.id}")]]))
        return
    if action == "del2":
        await session.delete(s)
        await session.commit()
        await telegram.answer(token, cb["id"], "Удалено")
        await show(*await list_view(session, user))
        return
    if action == "show":
        await telegram.answer(token, cb["id"])
        rows = (await session.execute(select(SsHit, SsAd).join(SsAd, SsAd.id == SsHit.ad_id)
                                      .where(SsHit.search_id == s.id, SsHit.hidden.is_(False), SsAd.active.is_(True))
                                      .order_by(SsAd.price.nulls_last()).limit(CHUNK))).all()
        if rows:
            text = f"<b>{esc(s.name)}</b>, от дешёвых:\n\n" + "\n".join(ad_line(a, h, s) for h, a in rows)
        else:
            fit = await ss_monitor.fitting(session, s.sections, s.filters)
            text = "Сейчас ничего не подходит." + (f"\n💡 {esc(fit['hint'])}" if fit["hint"] else "")
        await telegram.send_text(token, chat, text)
        return
    reply = ""
    if action == "pause":
        await ss_monitor.update_search(session, s, paused=not s.paused)
        reply = "На паузе" if s.paused else "Снова слежу"
    elif action == "mode":
        order = list(ss_filters.MODES)
        s.mode = order[(order.index(s.mode) + 1) % len(order)]
        reply = "Уведомления: " + ss_filters.MODES[s.mode]
    elif action == "drop":
        s.notify_drop = not s.notify_drop
    elif action == "copy":
        try:
            s = await ss_monitor.create_search(session, user.id, name=f"{s.name} (копия)"[:120], sections=s.sections,
                                               filters=s.filters, mode=s.mode, notify_drop=s.notify_drop, paused=True)
            reply = "Копия создана и стоит на паузе: измените её и включите"
        except ValueError as exc:
            reply = str(exc)
    await session.commit()
    await telegram.answer(token, cb["id"], reply)
    await show(*await search_view(session, s))
