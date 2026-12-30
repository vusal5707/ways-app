"""Настройки сервиса в базе (меняются из админки) и ключи сервисов."""
from __future__ import annotations

import copy
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import AppSetting, ServiceKey, now
from .security import decrypt, encrypt, mask

SERVICES = {
    "higgsfield": "Higgsfield",
    "anthropic": "Claude (Anthropic)",
    "openai": "GPT (OpenAI)",
    "gemini": "Gemini (Google)",
    # для скачивания видео по ссылке (нарезка): YouTube часто не отдаёт видео серверам без них
    "youtube_cookies": "Cookies YouTube (cookies.txt)",
    "download_proxy": "Прокси для скачивания видео",
    "uploadpost": "Upload-Post (публикация)",
    "telegram": "Telegram-бот",
    "youtube": "YouTube Data API (тренды)",
    "apify": "Apify (тренды TikTok)",
}

# Эти «ключи» не проверяются запросом — только сохраняются (проверка будет при скачивании).
PLAIN_SECRETS = {"youtube_cookies", "download_proxy"}

# Задачи, для которых выбирается ИИ. Новые задачи следующих этапов добавляются сюда.
LLM_TASKS = {
    "prompt": "Помощник промптов",
    "clips": "Нарезка: выбор лучших моментов",
    "link_video": "Видео из ссылки: сценарий",
    "ugc": "UGC-реклама: реплики и герой",
    "caption": "Подписи к роликам",
    "idea": "Сценарии: идеи роликов и фильтр",
    "ss": "Монитор ss.lv: поиск словами и разбор объявлений",
}

DEFAULTS: dict[str, dict] = {
    "budget": {"daily_usd": 5.0, "monthly_usd": 60.0, "per_generation_usd": 2.0},
    "llm": {
        task: {"provider": "anthropic", "model": "claude-opus-5-5", "fallback_provider": "", "fallback_model": ""}
        for task in LLM_TASKS
    },
    "system": {"stop_all": False, "stopped_at": None, "stopped_by": ""},
    "defaults": {"ai_label": True},
    # нарезка длинного видео: лимиты исходника
    "clips": {"max_minutes": 180, "max_gb": 4},
}


async def get_setting(session: AsyncSession, key: str) -> dict:
    row = await session.get(AppSetting, key)
    value = copy.deepcopy(DEFAULTS.get(key, {}))
    if row and isinstance(row.value, dict):
        if key == "llm":
            for task, conf in row.value.items():
                value.setdefault(task, {}).update(conf or {})
        else:
            value.update(row.value)
    return value


async def put_setting(session: AsyncSession, key: str, value: dict) -> dict:
    row = await session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    await session.commit()
    return await get_setting(session, key)


async def stopped(session: AsyncSession) -> bool:
    return bool((await get_setting(session, "system")).get("stop_all"))


# ------------------------------------------------------------------ ключи сервисов

async def get_key(session: AsyncSession, service: str) -> str | None:
    row = await session.get(ServiceKey, service)
    return decrypt(row.secret) if row else None


async def set_key(session: AsyncSession, service: str, value: str) -> ServiceKey:
    if service not in SERVICES:
        raise ValueError("Неизвестный сервис")
    value = value.strip()
    hint = f"задано, {len(value)} симв." if service in PLAIN_SECRETS else mask(value)
    row = await session.get(ServiceKey, service)
    if row is None:
        row = ServiceKey(service=service, secret=encrypt(value), hint=hint)
        session.add(row)
    else:
        row.secret, row.hint, row.updated_at = encrypt(value), hint, now()
        row.check_ok, row.checked_at, row.check_message = None, None, ""
    await session.commit()
    return row


async def delete_key(session: AsyncSession, service: str) -> None:
    row = await session.get(ServiceKey, service)
    if row:
        await session.delete(row)
        await session.commit()


async def record_check(session: AsyncSession, service: str, ok: bool, message: str) -> None:
    row = await session.get(ServiceKey, service)
    if row:
        row.check_ok, row.check_message, row.checked_at = ok, message[:1000], now()
        await session.commit()


def key_view(service: str, row: ServiceKey | None) -> dict:
    def iso(value: datetime | None):
        return value.isoformat() if value else None
    return {
        "service": service, "name": SERVICES[service], "set": row is not None,
        "hint": row.hint if row else "", "updated_at": iso(row.updated_at) if row else None,
        "checked_at": iso(row.checked_at) if row else None,
        "check_ok": row.check_ok if row else None, "check_message": row.check_message if row else "",
    }


async def list_keys(session: AsyncSession) -> list[dict]:
    rows = {r.service: r for r in (await session.scalars(select(ServiceKey))).all()}
    return [key_view(s, rows.get(s)) for s in SERVICES]
