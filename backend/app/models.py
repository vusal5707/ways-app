"""Таблицы. Всё, что принадлежит человеку, привязано к user_id — чтобы потом открыть сервис для всех
без переделки базы."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import JSON, BigInteger, Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def now() -> datetime:
    return datetime.now(UTC)


def new_id() -> str:
    return uuid.uuid4().hex


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20), default="owner")  # owner | user
    # тема, метка ИИ по умолчанию и прочие личные настройки
    prefs: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ServiceKey(Base):
    """Ключи внешних сервисов. Хранятся зашифрованными; наружу отдаётся только маска."""
    __tablename__ = "service_keys"
    service: Mapped[str] = mapped_column(String(40), primary_key=True)  # higgsfield | anthropic | openai | gemini
    secret: Mapped[str] = mapped_column(Text)
    hint: Mapped[str] = mapped_column(String(40), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    check_message: Mapped[str] = mapped_column(Text, default="")


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class CatalogModel(Base):
    """Модель Higgsfield из каталога документации: адрес запроса и JSON-схема параметров."""
    __tablename__ = "catalog_models"
    endpoint_id: Mapped[str] = mapped_column(String(200), primary_key=True)
    family: Mapped[str] = mapped_column(String(100), index=True)
    family_name: Mapped[str] = mapped_column(String(200), default="")
    title: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(20), default="video")  # video | image
    description: Mapped[str] = mapped_column(Text, default="")
    input_schema: Mapped[dict] = mapped_column(JSON, default=dict)
    usage_notes: Mapped[list] = mapped_column(JSON, default=list)
    # Цена задаётся в админке: за секунду видео или за один запуск (картинки).
    price_per_second: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    price_per_run: Mapped[Decimal | None] = mapped_column(Numeric(10, 4), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    docs_url: Mapped[str] = mapped_column(String(400), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Generation(Base):
    __tablename__ = "generations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint_id: Mapped[str] = mapped_column(String(200))
    model_title: Mapped[str] = mapped_column(String(300), default="")
    category: Mapped[str] = mapped_column(String(20), default="video")
    prompt: Mapped[str] = mapped_column(Text, default="")
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    # queued → submitted (у Higgsfield: queued/in_progress) → completed | failed | nsfw | canceled
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status_url: Mapped[str | None] = mapped_column(String(400), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    estimated_cost: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    cost: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    files: Mapped[list] = mapped_column(JSON, default=list)  # пути в хранилище
    ai_label: Mapped[bool] = mapped_column(Boolean, default=True)
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    preset_name: Mapped[str] = mapped_column(String(100), default="")
    # ролик сделан задачей (нарезка, видео из ссылки, UGC), а не напрямую в Higgsfield
    job_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    # ролик заказан сценарием: публикует его сам сценарий, автоотправка на одобрение не срабатывает
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_poll_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Preset(Base):
    __tablename__ = "presets"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    endpoint_id: Mapped[str] = mapped_column(String(200))
    params: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SpendEntry(Base):
    """Каждый потраченный доллар: генерации Higgsfield и запросы к ИИ."""
    __tablename__ = "spend"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    service: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(200), default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    generation_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    note: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class Job(Base):
    """Многошаговая задача: нарезка длинного видео, ролик из ссылки, UGC-реклама. Выполняет воркер по шагам;
    промежуточные данные (расшифровка, сценарий) лежат в state, чтобы после перезапуска не платить заново."""
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)  # clips | link_video | ugc
    title: Mapped[str] = mapped_column(String(300), default="")
    # queued → running → completed | failed | canceled
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    stage: Mapped[str] = mapped_column(String(200), default="")
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0–100
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    cost: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)  # запуск сценария
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
class Publication(Base):
    """Публикация ролика в соцсети через Upload-Post.

    new (ждёт ролик и подпись) → awaiting (на одобрении в Telegram или на сайте) → scheduled (одобрено, ждёт время)
    → publishing (отправлено в Upload-Post) → published | partial | failed.
    Ещё: rejected (отклонено), canceled (отменено), replaced (ролик переделан, вместо неё новая публикация).
    """
    __tablename__ = "publications"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    generation_id: Mapped[str] = mapped_column(ForeignKey("generations.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="new", index=True)
    profile: Mapped[str] = mapped_column(String(200), default="")  # профиль в Upload-Post
    platforms: Mapped[list] = mapped_column(JSON, default=list)
    title: Mapped[str] = mapped_column(String(300), default="")
    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    # свои тексты для отдельных площадок: {"tiktok": "...", "youtube": "..."}
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)
    # приватность TikTok/YouTube, тип ролика Instagram и т.п.
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    ai_label: Mapped[bool] = mapped_column(Boolean, default=True)
    approval: Mapped[bool] = mapped_column(Boolean, default=True)
    # когда публиковать после одобрения: now | slot | время в scheduled_at
    when: Mapped[str] = mapped_column(String(20), default="now")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    request_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    results: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    tg_chat_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tg_message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    replaced_by: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")  # manual | auto | redo
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Scenario(Base):
    """Сценарий: что его запускает (trigger) и цепочка шагов (steps). Шаблоны — готовые наборы того же."""
    __tablename__ = "scenarios"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    template: Mapped[str] = mapped_column(String(40), default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # {"type": "schedule" | "interval" | "rss" | "webhook" | "calendar" | "manual", ...настройки}
    trigger: Mapped[dict] = mapped_column(JSON, default=dict)
    # [{"id": "...", "type": "idea" | "generate" | ..., "name": "...", "config": {...}}]
    steps: Mapped[list] = mapped_column(JSON, default=list)
    # ограничения: запусков в день, денег на запуск
    limits: Mapped[dict] = mapped_column(JSON, default=dict)
    # служебное: виденные записи RSS, прошлые идеи, токен вебхука
    state: Mapped[dict] = mapped_column(JSON, default=dict)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class ScenarioRun(Base):
    """Один запуск сценария: данные триггера, переменные шагов, журнал."""
    __tablename__ = "scenario_runs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    scenario_id: Mapped[str] = mapped_column(ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # queued → running → waiting (ждёт ролик) → completed | skipped (условие не прошло) | failed | canceled
    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    source: Mapped[str] = mapped_column(String(40), default="")  # schedule | rss | webhook | manual ...
    trigger_data: Mapped[dict] = mapped_column(JSON, default=dict)
    vars: Mapped[dict] = mapped_column(JSON, default=dict)
    step_index: Mapped[int] = mapped_column(Integer, default=0)
    log: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")
    cost: Mapped[Decimal] = mapped_column(Numeric(10, 4), default=0)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class BrandStyle(Base):
    """Фирменный стиль роликов: логотип, цвета, субтитры (config — JSON, см. app/style.py).
    Сейчас у человека один стиль (is_default); таблица уже готова к нескольким брендам."""
    __tablename__ = "brand_styles"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100), default="Мой стиль")
    is_default: Mapped[bool] = mapped_column(Boolean, default=True)
    config: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class TrendItem(Base):
    """Тренд из внешнего источника: тема Google Trends, популярное видео YouTube, хэштег или звук TikTok.
    Общий для всех: собирается по расписанию из админки. active — был в последнем сборе."""
    __tablename__ = "trend_items"
    __table_args__ = (UniqueConstraint("source", "kind", "region", "key", name="uq_trend_items_key"),)
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    source: Mapped[str] = mapped_column(String(20), index=True)  # google | youtube | tiktok
    kind: Mapped[str] = mapped_column(String(20))  # topic | video | hashtag | sound
    region: Mapped[str] = mapped_column(String(8))
    key: Mapped[str] = mapped_column(String(300))
    title: Mapped[str] = mapped_column(String(500), default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    metric: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rank: Mapped[int] = mapped_column(Integer, default=0)
    extra: Mapped[dict] = mapped_column(JSON, default=dict)
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SsSearch(Base):
    """Поиск на ss.lv: разделы, фильтры (см. app/ss_filters.py) и правила уведомлений."""
    __tablename__ = "ss_searches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(10), default="other")  # phones | cars | other
    sections: Mapped[list] = mapped_column(JSON, default=list)
    filters: Mapped[dict] = mapped_column(JSON, default=dict)
    mode: Mapped[str] = mapped_column(String(10), default="instant")  # instant | hourly | daily
    notify_drop: Mapped[bool] = mapped_column(Boolean, default=True)
    urgent_below: Mapped[int | None] = mapped_column(Integer, nullable=True)  # дешевле — пишем и в тихие часы
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    # разделы, которые ещё не просмотрены: что там уже есть, запоминаем молча и показываем одной сводкой
    baseline: Mapped[list] = mapped_column(JSON, default=list)
    announce: Mapped[bool] = mapped_column(Boolean, default=True)  # после первого просмотра прислать сводку
    digest_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SsSection(Base):
    """Раздел ss.lv. Запрашивается один раз на все поиски."""
    __tablename__ = "ss_sections"
    path: Mapped[str] = mapped_column(String(300), primary_key=True)
    polls: Mapped[int] = mapped_column(Integer, default=0)
    pages: Mapped[int] = mapped_column(Integer, default=1)
    count: Mapped[int] = mapped_column(Integer, default=0)
    empty_streak: Mapped[int] = mapped_column(Integer, default=0)
    errors: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)


class SsAd(Base):
    __tablename__ = "ss_ads"
    id: Mapped[str] = mapped_column(String(20), primary_key=True)  # номер объявления на ss.lv
    section: Mapped[str] = mapped_column(String(300), index=True)
    url: Mapped[str] = mapped_column(String(500))
    title: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[str] = mapped_column(Text, default="")  # полное описание, если открывали объявление
    model: Mapped[str] = mapped_column(String(100), default="")
    price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    price_note: Mapped[str] = mapped_column(String(10), default="")  # "" | monthly | none
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mileage: Mapped[int | None] = mapped_column(Integer, nullable=True)
    memory: Mapped[int | None] = mapped_column(Integer, nullable=True)
    engine: Mapped[str] = mapped_column(String(40), default="")
    fuel: Mapped[str] = mapped_column(String(10), default="")
    gearbox: Mapped[str] = mapped_column(String(10), default="")
    condition: Mapped[str] = mapped_column(String(100), default="")
    city: Mapped[str] = mapped_column(String(100), default="")
    images: Mapped[list] = mapped_column(JSON, default=list)
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    ai: Mapped[dict] = mapped_column(JSON, default=dict)  # разбор ИИ: общий для всех, кто видит объявление
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    detailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SsPrice(Base):
    __tablename__ = "ss_prices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ad_id: Mapped[str] = mapped_column(ForeignKey("ss_ads.id", ondelete="CASCADE"), index=True)
    price: Mapped[int] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class SsHit(Base):
    """Объявление подошло поиску. Одна запись на пару, поэтому повторов нет."""
    __tablename__ = "ss_hits"
    __table_args__ = (UniqueConstraint("search_id", "ad_id", name="uq_ss_hits_pair"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(ForeignKey("ss_searches.id", ondelete="CASCADE"), index=True)
    ad_id: Mapped[str] = mapped_column(ForeignKey("ss_ads.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(10), default="new")  # new | drop
    # silent — было до создания поиска или повтор; pending — ждёт отправки; sent — отправлено
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    price: Mapped[int | None] = mapped_column(Integer, nullable=True)  # самая низкая цена, о которой уже знаем
    old_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cheap: Mapped[bool] = mapped_column(Boolean, default=False)  # подозрительно дёшево
    favorite: Mapped[bool] = mapped_column(Boolean, default=False)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    seen: Mapped[bool] = mapped_column(Boolean, default=False)  # видели в приложении: снимает метку «Новое»
    # ведение покупки: "" | wrote | agreed | viewed | bought | refused
    stage: Mapped[str] = mapped_column(String(10), default="")
    note: Mapped[str] = mapped_column(Text, default="")
    checklist: Mapped[list] = mapped_column(JSON, default=list)  # отмеченные пункты осмотра
    costs: Mapped[dict] = mapped_column(JSON, default=dict)  # калькулятор перепродажи: buy, repair, other, sell
    remind_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
