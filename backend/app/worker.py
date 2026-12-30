"""Фоновый обработчик: отправляет генерации в Higgsfield, следит за статусом, скачивает готовые файлы
в хранилище и записывает расход. Запуск: python -m app.worker"""
from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select

from . import bot, catalog, db, higgsfield, jobs, publishing, scenarios, ss_bot, ss_monitor, style, trends
from .config import settings
from .models import CatalogModel, Generation, SpendEntry, User, now
from .storage import get_storage
from .store import get_key, get_setting, put_setting, stopped

log = logging.getLogger("ways.worker")

MAX_SUBMIT_ATTEMPTS = 5
MAX_POLL_ERRORS = 30
TIMEOUT = timedelta(hours=3)


def _poll_delay(g: Generation) -> timedelta:
    age = (datetime.now(UTC) - g.created_at).total_seconds() if g.created_at else 0
    return timedelta(seconds=5 if age < 300 else 15 if age < 1800 else 60)


def public_inputs(params: dict) -> dict:
    """Ссылки на свои загрузки (/media/...) превращаем в публичные — Higgsfield качает их сам."""
    base = settings.public_base_url.rstrip("/")

    def fix(value):
        if isinstance(value, str) and value.startswith("/media/"):
            return base + value
        if isinstance(value, list):
            return [fix(v) for v in value]
        if isinstance(value, dict):
            return {k: fix(v) for k, v in value.items()}
        return value
    return {k: fix(v) for k, v in params.items()}


async def submit_one(session, g: Generation, key: str) -> None:
    g.attempts += 1
    try:
        resp = await higgsfield.submit(key, g.endpoint_id, public_inputs(g.params), idempotency_key=g.id)
    except higgsfield.HiggsfieldError as exc:
        if exc.retryable and g.attempts < MAX_SUBMIT_ATTEMPTS:
            g.error = str(exc)[:1000]
            g.next_poll_at = now() + timedelta(seconds=15 * g.attempts)
        else:
            g.status, g.error, g.finished_at = "failed", str(exc)[:1000], now()
        return
    g.request_id = resp.get("request_id")
    g.status_url = resp.get("status_url") or (
        f"{settings.higgsfield_api_url.rstrip('/')}/requests/{g.request_id}/status" if g.request_id else None)
    g.status, g.error, g.attempts = "submitted", "", 0
    g.next_poll_at = now() + timedelta(seconds=5)


async def finish(session, g: Generation, data: dict) -> None:
    storage = get_storage()
    files = []
    for index, (url, kind) in enumerate(higgsfield.outputs(data)):
        ext = {"video": ".mp4", "image": ".png", "audio": ".mp3"}[kind]
        name = url.split("?")[0].rsplit("/", 1)[-1]
        if "." in name and len(name.rsplit(".", 1)[1]) <= 5:
            ext = "." + name.rsplit(".", 1)[1].lower()
        key = f"generations/{g.user_id}/{g.id}-{index}{ext}"
        await storage.download(url, key)
        files.append({"key": key, "kind": kind})
    if g.job_id is None:  # сцены задач студии не трогаем: логотип ставится на готовый ролик
        files = await apply_style(session, g, files)
    g.files = files
    g.status, g.finished_at, g.error = "completed", now(), "" if files else "Higgsfield не вернул файлов"
    g.cost = g.estimated_cost
    session.add(SpendEntry(user_id=g.user_id, service="higgsfield", model=g.endpoint_id, amount=g.cost,
                           generation_id=g.id, note=g.model_title))


async def apply_style(session, g: Generation, files: list[dict]) -> list[dict]:
    """Логотип из фирменного стиля поверх видео. Брендированный файл идёт первым (его видно в библиотеке
    и его публикуем), исходник остаётся рядом с kind=original. Сбой ffmpeg не губит генерацию."""
    brand = await style.load(session, g.user_id)
    if brand.logo_path("generations") is None:
        return files
    storage = get_storage()
    out: list[dict] = []
    for f in files:
        if f["kind"] != "video":
            out.append(f)
            continue
        src = storage.path(f["key"])
        key = f["key"].rsplit(".", 1)[0] + "-brand.mp4"
        try:
            if await style.brand_video(src, storage.path(key), brand):
                out += [{"key": key, "kind": "video"}, {"key": f["key"], "kind": "original"}]
                continue
        except Exception as exc:  # noqa: BLE001
            log.warning("Логотип на %s не наложен: %s", g.id, exc)
        out.append(f)
    return out


async def poll_one(session, g: Generation, key: str) -> None:
    if g.created_at and datetime.now(UTC) - g.created_at > TIMEOUT:
        g.status, g.error, g.finished_at = "failed", "Higgsfield не ответил за 3 часа", now()
        return
    try:
        data = await higgsfield.status(key, g.status_url)
    except higgsfield.HiggsfieldError as exc:
        g.attempts += 1
        g.error = str(exc)[:1000]
        if g.attempts >= MAX_POLL_ERRORS:
            g.status, g.finished_at = "failed", now()
        g.next_poll_at = now() + timedelta(seconds=30)
        return
    state = data.get("status")
    if state == "completed":
        try:
            await finish(session, g, data)
        except Exception as exc:  # noqa: BLE001
            g.attempts += 1
            g.error = f"Не удалось скачать результат: {str(exc)[:300]}"
            g.next_poll_at = now() + timedelta(seconds=30)
            if g.attempts >= MAX_POLL_ERRORS:
                g.status, g.finished_at = "failed", now()
        return
    if state in ("failed", "nsfw", "canceled"):
        messages = {"nsfw": "Отклонено модерацией Higgsfield", "canceled": "Отменено"}
        g.status, g.finished_at = state, now()
        g.error = messages.get(state) or str(data.get("error") or "Генерация не удалась")[:1000]
        return
    g.attempts = 0
    g.next_poll_at = now() + _poll_delay(g)


async def generations(session) -> list[Generation]:
    """Отправка и проверка генераций. Возвращает те, что только что завершились."""
    key = await get_key(session, "higgsfield")
    if not key:
        return []
    halted = await stopped(session)
    due = or_(Generation.next_poll_at.is_(None), Generation.next_poll_at <= now())
    states = ("submitted",) if halted else ("queued", "submitted")
    rows = (await session.scalars(select(Generation).where(Generation.status.in_(states), due)
                                  .order_by(Generation.created_at).limit(20).with_for_update(skip_locked=True))).all()
    finished = []
    for g in rows:
        if g.status == "queued":
            await submit_one(session, g, key)
        else:
            await poll_one(session, g, key)
        if g.status == "completed":
            await publishing.auto_create(session, g)
        if g.status not in ("queued", "submitted"):
            finished.append(g)
        await session.commit()
    return finished


DISK_ALERT_EVERY = timedelta(hours=6)


async def disk_alert(session, token: str | None) -> None:
    """Предупреждение владельцу, когда на диске сервера остаётся мало места."""
    if not token:
        return
    state = await get_setting(session, "alerts_state")
    last = state.get("disk_at")
    if last and datetime.now(UTC) - datetime.fromisoformat(last) < DISK_ALERT_EVERY:
        return
    usage = get_storage().usage()
    total, free = usage.get("total") or 0, usage.get("free") or 0
    if not total or (free / total > 0.1 and free > 2 * 1024**3):
        return
    owner_user = await session.scalar(select(User).where(User.role == "owner").order_by(User.id).limit(1))
    await bot.notify(session, token, owner_user, "system",
                     f"💾 На сервере мало места: свободно {free / 1024**3:.1f} ГБ из {total / 1024**3:.0f} ГБ. "
                     "Удалите лишние ролики в библиотеке или увеличьте диск.")
    await put_setting(session, "alerts_state", state | {"disk_at": datetime.now(UTC).isoformat()})


async def tick() -> None:
    async with db.SessionLocal() as session:
        await put_setting(session, "worker", {"at": now().isoformat()})
        finished = await generations(session)
        events = await publishing.process(session)
        token = await get_key(session, "telegram")
        for g in finished:
            if g.status in ("failed", "nsfw"):
                user = await session.get(User, g.user_id)
                await bot.notify(session, token, user, "gen_failed",
                                 f"❌ Ролик не получился ({g.model_title}): {g.error[:300]}")
        await bot.handle_events(session, token, events)
        if token:
            await bot.deliver_pending(session, token)
        await disk_alert(session, token)


async def ensure_catalog() -> None:
    async with db.SessionLocal() as session:
        if await session.scalar(select(func.count()).select_from(CatalogModel)):
            return
        try:
            result = await catalog.sync(session)
            log.info("Каталог Higgsfield загружен: %s", result)
        except Exception as exc:  # noqa: BLE001
            log.warning("Каталог Higgsfield не загружен: %s", exc)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    await ensure_catalog()
    await jobs.reset_interrupted()
    log.info("Обработчик запущен")
    # задачи (нарезка и т. п.) идут отдельным циклом: долгий ffmpeg не задерживает генерации и Telegram
    await asyncio.gather(loop(), telegram_loop(), job_loop(), scenario_loop(), trend_loop(), ss_loop())


async def loop() -> None:
    while True:
        try:
            await tick()
        except Exception:  # noqa: BLE001
            log.exception("Ошибка обработчика")
        await asyncio.sleep(settings.worker_interval)


async def job_loop() -> None:
    while True:
        try:
            busy = await jobs.tick()
        except Exception:  # noqa: BLE001
            log.exception("Ошибка задачи")
            busy = False
        if not busy:
            await asyncio.sleep(settings.worker_interval)


async def scenario_loop() -> None:
    # сценарии отдельно: загрузка RSS-лент и ответы ИИ не задерживают генерации
    while True:
        try:
            await scenarios.tick()
        except Exception:  # noqa: BLE001
            log.exception("Ошибка сценариев")
        await asyncio.sleep(settings.worker_interval)


async def trend_loop() -> None:
    # тренды отдельно: сбор из TikTok через Apify идёт минутами и не должен держать сценарии
    while True:
        try:
            async with db.SessionLocal() as session:
                if not await stopped(session):
                    await trends.tick(session)
        except Exception:  # noqa: BLE001
            log.exception("Ошибка сбора трендов")
        await asyncio.sleep(max(settings.worker_interval, 20))


async def ss_loop() -> None:
    # монитор ss.lv отдельно: между запросами к сайту есть паузы, они не должны держать остальное
    cleaned = None
    while True:
        try:
            async with db.SessionLocal() as session:
                if not await stopped(session):
                    await ss_monitor.tick(session)
                    if token := await get_key(session, "telegram"):
                        await ss_bot.deliver_all(session, token)
                    if cleaned != now().date():
                        await ss_monitor.cleanup(session)
                        cleaned = now().date()
        except Exception:  # noqa: BLE001
            log.exception("Ошибка монитора ss.lv")
        await asyncio.sleep(max(settings.worker_interval, 5))


async def telegram_loop() -> None:
    while True:
        try:
            await bot.run()
        except Exception:  # noqa: BLE001
            log.exception("Ошибка Telegram-бота")
            await asyncio.sleep(15)


if __name__ == "__main__":
    asyncio.run(main())
