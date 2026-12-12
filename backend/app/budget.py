"""Бюджет: оценка цены до запуска и проверка лимитов на день, месяц и одну генерацию."""
from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import CatalogModel, Generation, SpendEntry
from .store import get_setting

PENDING = ("queued", "submitted")


def estimate(model: CatalogModel, params: dict) -> Decimal:
    """Цена по ставке из админки. Нет ставки — 0 (в интерфейсе это видно как «цена не задана»)."""
    if model.price_per_run is not None:
        runs = params.get("num_images") or params.get("batch_size") or 1
        try:
            runs = max(1, int(runs))
        except (TypeError, ValueError):
            runs = 1
        return Decimal(model.price_per_run) * runs
    if model.price_per_second is not None:
        duration = params.get("duration")
        if duration is None:
            duration = (model.input_schema.get("properties", {}).get("duration") or {}).get("default", 5)
        try:
            seconds = Decimal(str(duration))
        except Exception:  # noqa: BLE001
            seconds = Decimal(5)
        return Decimal(model.price_per_second) * seconds
    return Decimal(0)


def _starts(at: datetime | None = None) -> tuple[datetime, datetime]:
    at = at or datetime.now(UTC)
    day = at.replace(hour=0, minute=0, second=0, microsecond=0)
    return day, day.replace(day=1)


async def spent(session: AsyncSession, since: datetime) -> Decimal:
    total = await session.scalar(select(func.coalesce(func.sum(SpendEntry.amount), 0)).where(SpendEntry.created_at >= since))
    return Decimal(total or 0)


async def reserved(session: AsyncSession, since: datetime) -> Decimal:
    """Генерации, которые уже запущены, но ещё не оплачены."""
    total = await session.scalar(select(func.coalesce(func.sum(Generation.estimated_cost), 0))
                                 .where(Generation.status.in_(PENDING), Generation.created_at >= since))
    return Decimal(total or 0)


async def summary(session: AsyncSession) -> dict:
    day, month = _starts()
    limits = await get_setting(session, "budget")
    return {
        "today": float(await spent(session, day)), "month": float(await spent(session, month)),
        "reserved_today": float(await reserved(session, day)),
        "daily_limit": limits.get("daily_usd"), "monthly_limit": limits.get("monthly_usd"),
        "per_generation_limit": limits.get("per_generation_usd"),
    }


async def check(session: AsyncSession, cost: Decimal) -> str | None:
    """Текст ошибки, если запуск выйдет за лимит; None — можно запускать."""
    limits = await get_setting(session, "budget")
    day, month = _starts()
    per = limits.get("per_generation_usd")
    if per is not None and cost > Decimal(str(per)):
        return f"Оценка ${cost:.2f} больше лимита на одну генерацию (${per})"
    daily = limits.get("daily_usd")
    if daily is not None:
        used = await spent(session, day) + await reserved(session, day)
        if used + cost > Decimal(str(daily)):
            return f"Дневной бюджет ${daily} будет превышен (уже ${used:.2f})"
    monthly = limits.get("monthly_usd")
    if monthly is not None:
        used = await spent(session, month) + await reserved(session, month)
        if used + cost > Decimal(str(monthly)):
            return f"Месячный бюджет ${monthly} будет превышен (уже ${used:.2f})"
    return None
