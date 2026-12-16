"""Сценарии: триггер → цепочка шагов. Утренний автопилот, новости, товары, праздники и тренды — это шаблоны.

Триггеры: расписание, интервал, RSS-лента, вебхук, календарь праздников, ручной запуск.
Шаги: идея от ИИ, условие, генерация в Higgsfield, видео из ссылки, UGC, нарезка, публикация, сообщение в
Telegram, пауза. Шаги, которые ждут ролик, возвращают «подождать» — запуск продолжается на следующем проходе
воркера с того же шага, поэтому после перезапуска ничего не оплачивается повторно."""
from __future__ import annotations

import copy
import html
import logging
import re
import secrets
import xml.etree.ElementTree as ET
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import budget, db, llm, publishing, telegram, trends
from .models import CatalogModel, Generation, Job, Preset, Scenario, ScenarioRun, TrendItem, User, new_id, now
from .store import get_key, stopped

log = logging.getLogger("ways.scenarios")

TRIGGERS = {
    "schedule": "По расписанию",
    "interval": "Каждые N часов",
    "rss": "Новая запись в RSS",
    "webhook": "Вебхук (запрос с другого сайта)",
    "calendar": "Праздник из календаря",
    "trends": "Новый тренд",
    "manual": "Только вручную",
}

STEPS = {
    "idea": "Идея от ИИ",
    "condition": "Условие",
    "generate": "Ролик в Higgsfield",
    "link_video": "Видео из ссылки",
    "ugc": "UGC-реклама",
    "clips": "Нарезка длинного видео",
    "publish": "Публикация",
    "notify": "Сообщение в Telegram",
    "delay": "Пауза",
}

SOURCES = {"manual": "вручную", "schedule": "по расписанию", "interval": "по интервалу", "rss": "новая запись в ленте",
           "webhook": "вебхук", "calendar": "праздник", "trends": "тренд"}

ACTIVE = ("queued", "running", "waiting")
FINAL_GEN = ("completed", "failed", "nsfw", "canceled")
MAX_STEPS = 40
WAIT_TIMEOUT = timedelta(hours=6)

DEFAULT_LIMITS = {"max_runs_per_day": 3, "max_cost_per_run": 3.0}

TRENDS_TRIGGER = {"type": "trends", "sources": [], "kinds": [], "regions": [], "words": [], "only_new": True,
                  "check_minutes": 60, "max_per_check": 1}

HOLIDAYS = [
    {"date": "01-01", "name": "Новый год"},
    {"date": "01-07", "name": "Рождество"},
    {"date": "02-14", "name": "День святого Валентина"},
    {"date": "02-23", "name": "День защитника Отечества"},
    {"date": "03-08", "name": "Международный женский день"},
    {"date": "04-01", "name": "День смеха"},
    {"date": "04-12", "name": "День космонавтики"},
    {"date": "05-01", "name": "Праздник весны и труда"},
    {"date": "05-09", "name": "День Победы"},
    {"date": "06-01", "name": "День защиты детей"},
    {"date": "06-12", "name": "День России"},
    {"date": "09-01", "name": "День знаний"},
    {"date": "10-31", "name": "Хэллоуин"},
    {"date": "11-04", "name": "День народного единства"},
    {"date": "12-31", "name": "Канун Нового года"},
]


class StepError(Exception):
    """Понятная ошибка шага: запуск завершается с этим текстом."""


class Stop(Exception):
    """Условие не прошло: запуск завершается без ошибки."""


# ------------------------------------------------------------------ шаблоны

def _step(type_: str, **config) -> dict:
    return {"id": new_id()[:8], "type": type_, "config": config}


def templates() -> dict[str, dict]:
    publish = {"approval": True, "when": "slot", "platforms": [], "use_idea_text": True}
    return {
        "autopilot": {
            "name": "Утренний автопилот",
            "description": "Каждое утро ИИ придумывает идею, Higgsfield делает ролик, он приходит в Telegram на одобрение.",
            "trigger": {"type": "schedule", "times": ["09:00"], "days": []},
            "steps": [
                _step("idea", brief="", topics=[], rotate=True, style="", language="русский", extra=""),
                _step("generate", endpoint_id="", preset_id=None, prompt="{{idea.prompt}}", variants=1),
                _step("publish", **publish),
            ],
        },
        "trend_autopilot": {
            "name": "Автопилот по трендам",
            "description": "Каждый день ИИ смотрит свежие тренды Google, YouTube и TikTok, выбирает подходящий вашему "
                           "каналу и делает по нему ролик на одобрение.",
            "trigger": {"type": "schedule", "times": ["10:00"], "days": []},
            "steps": [
                _step("idea", brief="", topics=[], rotate=True, style="", language="русский", extra="",
                      use_trends=True, trend_sources=[], trend_kinds=[], trend_count=15),
                _step("generate", endpoint_id="", preset_id=None, prompt="{{idea.prompt}}", variants=1),
                _step("publish", **publish),
            ],
        },
        "news": {
            "name": "Новость → видео",
            "description": "Новая запись в RSS-ленте сайта или канала превращается в ролик-пересказ.",
            "trigger": {"type": "rss", "url": "", "check_minutes": 30, "max_per_check": 1},
            "steps": [
                _step("condition", kind="ai", question="Эта новость подходит для моего канала?", words=[]),
                _step("link_video", url="{{trigger.link}}", style="news", seconds=30, endpoint_id="", voice=True,
                      subtitles=True),
                _step("publish", **publish),
            ],
        },
        "product": {
            "name": "Новый товар → видео",
            "description": "Ваш сайт или магазин присылает ссылку на новый товар — получается рекламный ролик.",
            "trigger": {"type": "webhook"},
            "steps": [
                _step("link_video", url="{{trigger.link}}", style="ad", seconds=30, endpoint_id="", voice=True,
                      subtitles=True),
                _step("publish", **publish),
            ],
        },
        "holiday": {
            "name": "Праздник → видео",
            "description": "К праздникам из календаря ИИ готовит тематический ролик заранее.",
            "trigger": {"type": "calendar", "time": "10:00", "days_before": 0, "dates": HOLIDAYS},
            "steps": [
                _step("idea", brief="", topics=[], rotate=False, style="праздничное поздравление от бренда",
                      language="русский", extra="Тема: {{trigger.title}}"),
                _step("generate", endpoint_id="", preset_id=None, prompt="{{idea.prompt}}", variants=1),
                _step("publish", **publish),
            ],
        },
        "trend": {
            "name": "Новый тренд → видео",
            "description": "Появился новый тренд в Google, YouTube или TikTok — ИИ проверяет, подходит ли он, и делает "
                           "по нему ролик.",
            "trigger": copy.deepcopy(TRENDS_TRIGGER),
            "steps": [
                _step("condition", kind="ai", question="Можно ли по этому тренду сделать ролик для моего канала?",
                      words=[]),
                _step("idea", brief="", topics=[], rotate=False, style="", language="русский",
                      extra="Сделай ролик на тему тренда: {{trigger.title}}. {{trigger.text}} "
                            "Хэштеги тренда: {{trigger.hashtags}}"),
                _step("generate", endpoint_id="", preset_id=None, prompt="{{idea.prompt}}", variants=1),
                _step("publish", **publish),
            ],
            "limits": {"max_runs_per_day": 2, "max_cost_per_run": 3.0},
        },
        "youtube_clips": {
            "name": "Новое видео на YouTube → нарезка",
            "description": "Когда на канале выходит видео, оно режется на короткие ролики с субтитрами.",
            "trigger": {"type": "rss", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=",
                        "check_minutes": 60, "max_per_check": 1},
            "steps": [
                _step("clips", url="{{trigger.link}}", count=3, min_seconds=15, max_seconds=60, layout="crop",
                      subtitles=True),
                _step("publish", **publish),
            ],
        },
        "blank": {
            "name": "Свой сценарий",
            "description": "Пустой сценарий: выберите триггер и шаги сами.",
            "trigger": {"type": "manual"},
            "steps": [],
        },
    }


def from_template(key: str, user: User) -> Scenario:
    t = templates().get(key)
    if t is None:
        raise ValueError("Нет такого шаблона")
    tz = publishing.publish_settings(user).get("timezone") or "UTC"
    trigger = dict(t["trigger"]) | {"timezone": tz}
    return Scenario(id=new_id(), user_id=user.id, name=t["name"], description=t["description"], template=key,
                    enabled=False, trigger=trigger, steps=[dict(s, id=new_id()[:8]) for s in t["steps"]],
                    limits=dict(DEFAULT_LIMITS) | t.get("limits", {}), state={"token": secrets.token_urlsafe(18)})


# ------------------------------------------------------------------ время запуска

def _zone(trigger: dict):
    return publishing.zone({"timezone": trigger.get("timezone") or "UTC"})


def _times(values) -> list[time]:
    out = []
    for raw in values or []:
        try:
            h, m = (int(x) for x in str(raw).split(":")[:2])
            out.append(time(h, m))
        except (ValueError, TypeError):
            continue
    return sorted(out)


def holidays_on(trigger: dict, day: date) -> list[dict]:
    target = day + timedelta(days=int(trigger.get("days_before") or 0))
    key = f"{target.month:02d}-{target.day:02d}"
    return [d for d in trigger.get("dates") or [] if str(d.get("date")) == key]


def next_fire(trigger: dict, after: datetime) -> datetime | None:
    """Когда сценарий сработает в следующий раз (для расписания, интервала, календаря и проверки RSS)."""
    kind = trigger.get("type")
    if kind == "interval":
        hours = max(1, float(trigger.get("hours") or 24))
        return after + timedelta(hours=hours)
    if kind in ("rss", "trends"):
        return after + timedelta(minutes=max(10, int(trigger.get("check_minutes") or 30)))
    tz = _zone(trigger)
    local = after.astimezone(tz)
    if kind == "schedule":
        times = _times(trigger.get("times")) or [time(9, 0)]
        days = {int(d) for d in trigger.get("days") or [] if str(d).isdigit()}
        for offset in range(0, 15):
            day = (local + timedelta(days=offset)).date()
            if days and day.isoweekday() not in days:
                continue
            for t in times:
                candidate = datetime.combine(day, t, tzinfo=tz)
                if candidate > local:
                    return candidate.astimezone(UTC)
        return None
    if kind == "calendar":
        t = (_times([trigger.get("time") or "10:00"]) or [time(10, 0)])[0]
        for offset in range(0, 400):
            day = (local + timedelta(days=offset)).date()
            candidate = datetime.combine(day, t, tzinfo=tz)
            if candidate > local and holidays_on(trigger, day):
                return candidate.astimezone(UTC)
        return None
    return None


def reschedule(sc: Scenario, after: datetime | None = None) -> None:
    sc.next_run_at = next_fire(sc.trigger or {}, after or now()) if sc.enabled else None


# ------------------------------------------------------------------ подстановки

VAR = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")


def lookup(data: dict, path: str):
    cur = data
    for part in path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def render(text, data: dict) -> str:
    if not isinstance(text, str):
        return text
    return VAR.sub(lambda m: "" if lookup(data, m.group(1)) is None else str(lookup(data, m.group(1))), text).strip()


def clean_text(value: str, limit: int = 3000) -> str:
    value = re.sub(r"<[^>]+>", " ", html.unescape(value or ""))
    return re.sub(r"\s+", " ", value).strip()[:limit]


# ------------------------------------------------------------------ RSS

class FeedError(Exception):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_feed(xml_text: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise FeedError("Это не RSS-лента") from exc
    items = []
    for el in root.iter():
        name = _local(el.tag)
        if name not in ("item", "entry"):
            continue
        data: dict = {"title": "", "link": "", "text": "", "id": "", "image": "", "extra": []}
        for child in el:
            cname, value = _local(child.tag), (child.text or "").strip()
            if cname == "title":
                data["title"] = clean_text(value, 300)
            elif cname == "link":
                data["link"] = child.attrib.get("href") or value or data["link"]
            elif cname in ("description", "summary", "content", "encoded") and not data["text"]:
                data["text"] = clean_text(value)
            elif cname in ("guid", "id", "videoId"):
                data["id"] = data["id"] or value
            elif cname in ("thumbnail", "content") and child.attrib.get("url"):
                data["image"] = child.attrib["url"]
            elif cname == "group":  # YouTube: media:group с описанием
                for sub in child:
                    if _local(sub.tag) == "description" and not data["text"]:
                        data["text"] = clean_text(sub.text or "")
            elif cname in ("news_item_title", "approx_traffic") and value:
                data["extra"].append(clean_text(value, 200))
        if data["extra"] and not data["text"]:
            data["text"] = "; ".join(data["extra"])[:1000]
        data.pop("extra")
        data["id"] = data["id"] or data["link"] or data["title"]
        if data["id"]:
            items.append(data)
    return items


async def fetch_feed(url: str) -> list[dict]:
    if not url.lower().startswith(("http://", "https://")):
        raise FeedError("Адрес ленты должен начинаться с http:// или https://")
    async with httpx.AsyncClient(timeout=20, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; WaysBot/1.0)"}) as client:
        try:
            resp = await client.get(url)
        except httpx.HTTPError as exc:
            raise FeedError(f"Лента не открылась ({exc.__class__.__name__})") from exc
    if resp.status_code != 200:
        raise FeedError(f"Лента ответила {resp.status_code}")
    return parse_feed(resp.text[:3_000_000])


# ------------------------------------------------------------------ запуск

async def runs_today(session: AsyncSession, sc: Scenario) -> int:
    start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return await session.scalar(select(func.count()).select_from(ScenarioRun).where(
        ScenarioRun.scenario_id == sc.id, ScenarioRun.created_at >= start,
        ScenarioRun.status.notin_(("skipped",)))) or 0


async def start_run(session: AsyncSession, sc: Scenario, source: str, data: dict | None = None,
                    force: bool = False) -> ScenarioRun | None:
    """Новый запуск. Без force — с учётом лимита запусков в день."""
    limits = DEFAULT_LIMITS | (sc.limits or {})
    if not force and await runs_today(session, sc) >= int(limits.get("max_runs_per_day") or 0):
        log.info("Сценарий %s: лимит запусков на сегодня", sc.id)
        return None
    run = ScenarioRun(id=new_id(), scenario_id=sc.id, user_id=sc.user_id, source=source,
                      trigger_data=data or {}, vars={}, log=[], status="queued")
    tz = _zone(sc.trigger or {})
    local = now().astimezone(tz)
    run.vars = {"trigger": data or {}, "date": local.strftime("%d.%m.%Y"), "weekday": local.isoweekday()}
    add_log(run, f"Запуск: {SOURCES.get(source, source)}" + (f" — {(data or {}).get('title')}" if (data or {}).get("title") else ""))
    session.add(run)
    sc.last_run_at = now()
    return run


def add_log(run: ScenarioRun, message: str, level: str = "info", step: int | None = None,
            step_id: str | None = None) -> None:
    entry = {"at": now().isoformat(), "level": level, "message": message[:1000]}
    if step is not None:
        entry["step"] = step
    if step_id:
        entry["step_id"] = step_id
    run.log = [*(run.log or []), entry][-200:]


async def fire_due(session: AsyncSession) -> int:
    """Сработавшие по времени сценарии: расписание, интервал, календарь, проверка RSS."""
    rows = (await session.scalars(select(Scenario).where(Scenario.enabled.is_(True), Scenario.next_run_at.isnot(None),
                                                         Scenario.next_run_at <= now())
                                  .limit(20).with_for_update(skip_locked=True))).all()
    started = 0
    for sc in rows:
        kind = (sc.trigger or {}).get("type")
        fired_at = sc.next_run_at
        try:
            if kind == "rss":
                started += await check_rss(session, sc)
            elif kind == "trends":
                started += await check_trends(session, sc)
            elif kind == "calendar":
                day = fired_at.astimezone(_zone(sc.trigger)).date()
                for h in holidays_on(sc.trigger, day)[:2]:
                    if await start_run(session, sc, "calendar", {"title": h.get("name", ""), "date": h.get("date"),
                                                                 "text": f"Праздник: {h.get('name', '')}"}):
                        started += 1
            elif kind in ("schedule", "interval"):
                if await start_run(session, sc, kind, {"title": ""}):
                    started += 1
        except FeedError as exc:
            sc.state = dict(sc.state or {}) | {"last_error": str(exc), "last_error_at": now().isoformat()}
        reschedule(sc, max(now(), fired_at or now()))
        await session.commit()
    return started


async def check_rss(session: AsyncSession, sc: Scenario) -> int:
    trig = sc.trigger or {}
    items = await fetch_feed(str(trig.get("url") or ""))
    state = dict(sc.state or {})
    seen = list(state.get("seen") or [])
    fresh = [i for i in items if i["id"] not in seen]
    state["seen"] = ([i["id"] for i in items] + seen)[:300]
    state.pop("last_error", None)
    first = not state.get("seeded")
    state["seeded"] = True
    sc.state = state
    if first:
        # первая проверка только запоминает, что уже есть в ленте — иначе сразу посыпались бы ролики по старым записям
        return 0
    started = 0
    for item in fresh[: max(1, int(trig.get("max_per_check") or 1))]:
        if await start_run(session, sc, "rss", item):
            started += 1
    return started


# ------------------------------------------------------------------ тренды

async def trend_candidates(session: AsyncSession, sc: Scenario, skip: str = "seen_trends") -> list[TrendItem]:
    trig = sc.trigger or {}
    items = await trends.current(session, trig.get("sources") or None, trig.get("kinds") or None,
                                 trig.get("regions") or None, limit=300)
    words = [str(w).lower().strip() for w in trig.get("words") or [] if str(w).strip()]
    if words:
        items = [t for t in items if any(w in f"{t.title} {t.text}".lower() for w in words)]
    seen = set((sc.state or {}).get(skip) or [])
    return [t for t in items if t.id not in seen]


def _mark_seen(sc: Scenario, ids: list[str], used: bool = True) -> None:
    """seen_trends — уже известные проверке триггера, used_trends_ids — по которым уже был запуск."""
    state = dict(sc.state or {})
    for name in ("seen_trends", "used_trend_ids") if used else ("seen_trends",):
        state[name] = (list(ids) + [x for x in state.get(name) or [] if x not in ids])[:1500]
    sc.state = state


async def check_trends(session: AsyncSession, sc: Scenario) -> int:
    """Новые тренды под фильтр сценария. С «только новые» первая проверка запоминает уже известные тренды."""
    trig = sc.trigger or {}
    fresh = await trend_candidates(session, sc)
    state = dict(sc.state or {})
    first = not state.get("seeded")
    state["seeded"] = True
    state.pop("last_error", None)
    sc.state = state
    if first and trig.get("only_new", True):
        _mark_seen(sc, [t.id for t in fresh], used=False)
        return 0
    started = 0
    for t in fresh[: max(1, int(trig.get("max_per_check") or 1))]:
        if not await start_run(session, sc, "trends", trends.trigger_data(t)):
            break
        _mark_seen(sc, [t.id])
        started += 1
    return started


async def pick_trend(session: AsyncSession, sc: Scenario) -> dict | None:
    """Для ручного запуска: самый верхний ещё не использованный тренд под фильтр."""
    fresh = await trend_candidates(session, sc, skip="used_trend_ids")
    if not fresh:
        return None
    _mark_seen(sc, [fresh[0].id])
    return trends.trigger_data(fresh[0])


# ------------------------------------------------------------------ шаги

class Ctx:
    def __init__(self, session: AsyncSession, sc: Scenario, run: ScenarioRun, user: User, index: int, step: dict):
        self.session, self.sc, self.run, self.user, self.index, self.step = session, sc, run, user, index, step
        self.config = step.get("config") or {}
        self.key = step.get("id") or str(index)

    @property
    def data(self) -> dict:
        return self.run.vars or {}

    def get(self, name: str, default=None):
        value = self.config.get(name, default)
        return render(value, self.data) if isinstance(value, str) else value

    def mem(self) -> dict:
        return (self.run.vars or {}).get("_steps", {}).get(self.key, {})

    def remember(self, **values) -> None:
        v = dict(self.run.vars or {})
        steps = dict(v.get("_steps") or {})
        steps[self.key] = {**steps.get(self.key, {}), **values}
        v["_steps"] = steps
        self.run.vars = v

    def set_var(self, name: str, value) -> None:
        self.run.vars = {**(self.run.vars or {}), name: value}

    def log(self, message: str, level: str = "info") -> None:
        add_log(self.run, message, level, self.index, self.key)


IDEA_SYSTEM = (
    "Ты продюсер коротких вертикальных роликов (TikTok, Reels, Shorts), которые делает нейросеть Higgsfield из "
    "текстового описания. Придумай одну идею ролика на 5–10 секунд: зрелищную, понятную без слов, с крючком в "
    "первую секунду. Не повторяй прошлые идеи. Не используй реальных знаменитостей, чужие бренды и логотипы.\n"
    "Ответь только JSON: {\"title\": \"короткое название\", \"prompt\": \"подробный промпт для видеомодели на "
    "английском: что в кадре, действие, движение камеры, свет, стиль\", \"caption\": \"подпись к публикации\", "
    "\"hashtags\": [\"тег\"]}"
)


async def step_idea(ctx: Ctx):
    if ctx.mem().get("done"):
        return None
    state = dict(ctx.sc.state or {})
    recent = list(state.get("recent_ideas") or [])
    topics = [t for t in ctx.config.get("topics") or [] if str(t).strip()]
    topic = ""
    if topics:
        if ctx.config.get("rotate", True):
            index = int(state.get("topic_index") or 0) % len(topics)
            topic = topics[index]
            state["topic_index"] = index + 1
        else:
            topic = topics[secrets.randbelow(len(topics))]
    trig = ctx.data.get("trigger") or {}
    prompt = ""
    if ctx.get("brief"):
        prompt += f"О канале: {ctx.get('brief')}\n"
    if topic:
        prompt += f"Рубрика сегодня: {topic}\n"
    if ctx.get("style"):
        prompt += f"Стиль: {ctx.get('style')}\n"
    if trig.get("title") or trig.get("text"):
        prompt += f"Повод: {trig.get('title', '')}. {str(trig.get('text', ''))[:1500]}\n"
    if ctx.get("extra"):
        prompt += f"Пожелания: {ctx.get('extra')}\n"
    if ctx.config.get("use_trends"):
        items = await trends.current(ctx.session, ctx.config.get("trend_sources") or None,
                                     ctx.config.get("trend_kinds") or None, ctx.config.get("trend_regions") or None,
                                     limit=max(3, min(40, int(ctx.config.get("trend_count") or 15))))
        used = set(state.get("used_trends") or [])
        items = [t for t in items if not any(t.title.lower() in u.lower() for u in used)] or items
        if items:
            prompt += ("Что сейчас в трендах (выбери один, который подходит каналу, и обыграй его в ролике; если "
                       "это хэштег — добавь его в hashtags; укажи выбранный тренд в поле \"trend\" ответа):\n"
                       + "\n".join(f"{i + 1}. {trends.describe(t)}" for i, t in enumerate(items)) + "\n")
        else:
            ctx.log("Тренды ещё не собраны — идея без них", "warn")
    prompt += f"Язык названия и подписи: {ctx.get('language') or 'русский'}\n"
    if recent:
        prompt += "Прошлые идеи (не повторяй): " + "; ".join(recent[:15]) + "\n"
    try:
        result = await llm.ask(ctx.session, "idea", IDEA_SYSTEM, prompt, user_id=ctx.user.id)
        idea = publishing.parse_caption(result.text) | {"prompt": _json_field(result.text, "prompt")}
    except llm.LLMError as exc:
        raise StepError(f"ИИ не придумал идею: {exc}") from exc
    if not idea.get("prompt"):
        raise StepError("ИИ вернул идею без промпта")
    idea["topic"] = topic
    trend = _json_field(result.text, "trend")[:300]
    if trend:
        idea["trend"] = trend
        state["used_trends"] = [trend, *(state.get("used_trends") or [])][:40]
    state["recent_ideas"] = [idea["title"], *recent][:30]
    ctx.sc.state = state
    ctx.set_var("idea", idea)
    ctx.remember(done=True)
    ctx.log(f"Идея: {idea['title']}" + (f" (тренд: {trend})" if trend else ""))
    return None


def _json_field(text: str, name: str) -> str:
    import json
    start, end = text.find("{"), text.rfind("}")
    try:
        return str(json.loads(text[start:end + 1]).get(name) or "")[:4000]
    except (ValueError, AttributeError):
        return ""


FILTER_SYSTEM = (
    "Ты помогаешь решить, запускать ли производство ролика. Ответь одним словом: ДА или НЕТ, а через тире — "
    "короткая причина."
)


async def step_condition(ctx: Ctx):
    if ctx.mem().get("done"):
        return None
    kind = ctx.config.get("kind") or "contains"
    trig = ctx.data.get("trigger") or {}
    text = f"{trig.get('title', '')} {trig.get('text', '')}".lower()
    words = [str(w).lower().strip() for w in ctx.config.get("words") or [] if str(w).strip()]
    if kind == "contains":
        if words and not any(w in text for w in words):
            raise Stop("Нет нужных слов")
    elif kind == "not_contains":
        hit = next((w for w in words if w in text), None)
        if hit:
            raise Stop(f"Есть стоп-слово «{hit}»")
    elif kind == "weekday":
        days = {int(d) for d in ctx.config.get("days") or []}
        if days and int(ctx.data.get("weekday") or 0) not in days:
            raise Stop("Не тот день недели")
    elif kind == "budget":
        summary = await budget.summary(ctx.session)
        left = (summary.get("daily_limit") or 0) - summary["today"] - summary["reserved_today"]
        need = float(ctx.config.get("min_usd") or 0)
        if summary.get("daily_limit") is not None and left < need:
            raise Stop(f"В дневном бюджете осталось ${left:.2f}, нужно ${need:.2f}")
    elif kind == "ai":
        question = ctx.get("question") or "Подходит ли это для ролика?"
        brief = ""
        for s in ctx.sc.steps or []:
            if s.get("type") == "idea" and (s.get("config") or {}).get("brief"):
                brief = s["config"]["brief"]
        prompt = (f"О канале: {brief}\n" if brief else "") + f"Вопрос: {question}\n" \
                 f"Материал: {trig.get('title', '')}. {str(trig.get('text', ''))[:2000]}"
        try:
            result = await llm.ask(ctx.session, "idea", FILTER_SYSTEM, prompt, user_id=ctx.user.id)
        except llm.LLMError as exc:
            raise StepError(f"ИИ не ответил на условие: {exc}") from exc
        answer = result.text.strip()
        if not answer.upper().startswith(("ДА", "YES")):
            raise Stop(f"ИИ: {answer[:200]}")
        ctx.log(f"ИИ: {answer[:200]}")
    ctx.remember(done=True)
    return None


async def _gens_state(ctx: Ctx, ids: list[str]) -> tuple[list[Generation], bool]:
    rows = (await ctx.session.scalars(select(Generation).where(Generation.id.in_(ids)))).all() if ids else []
    return list(rows), all(g.status in FINAL_GEN for g in rows)


def _timeout(ctx: Ctx) -> bool:
    started = ctx.mem().get("started_at")
    return bool(started) and now() - datetime.fromisoformat(started) > WAIT_TIMEOUT


async def step_generate(ctx: Ctx):
    mem = ctx.mem()
    if not mem.get("ids"):
        from .api.studio import clean_params
        endpoint = ctx.config.get("endpoint_id") or ""
        params: dict = {}
        preset_id = ctx.config.get("preset_id")
        if preset_id:
            preset = await ctx.session.get(Preset, int(preset_id))
            if preset is None or preset.user_id != ctx.user.id:
                raise StepError("Пресет не найден")
            endpoint, params = preset.endpoint_id, dict(preset.params or {})
        model = await ctx.session.get(CatalogModel, endpoint) if endpoint else None
        if model is None or not model.enabled:
            raise StepError("Не выбрана модель Higgsfield или она выключена")
        if not await get_key(ctx.session, "higgsfield"):
            raise StepError("Нет ключа Higgsfield")
        params.update(ctx.config.get("params") or {})
        prompt = ctx.get("prompt") or render("{{idea.prompt}}", ctx.data)
        if not prompt:
            raise StepError("Пустой промпт: добавьте перед этим шагом «Идею от ИИ» или впишите промпт")
        params["prompt"] = prompt
        params = clean_params(model.input_schema, params)
        missing = [r for r in (model.input_schema or {}).get("required") or [] if r not in params]
        if missing:
            raise StepError("Модели не хватает параметров: " + ", ".join(missing) + ". Сохраните пресет с ними.")
        variants = max(1, min(4, int(ctx.config.get("variants") or 1)))
        cost = budget.estimate(model, params)
        limit = Decimal(str((DEFAULT_LIMITS | (ctx.sc.limits or {})).get("max_cost_per_run") or 0))
        if limit and Decimal(ctx.run.cost or 0) + cost * variants > limit:
            raise StepError(f"Запуск выйдет дороже лимита сценария (${limit})")
        error = await budget.check(ctx.session, cost * variants)
        if error:
            raise StepError(error)
        idea = ctx.data.get("idea") or {}
        ids = []
        for _ in range(variants):
            g = Generation(id=new_id(), user_id=ctx.user.id, endpoint_id=model.endpoint_id, model_title=model.title,
                           category=model.category, prompt=prompt[:5000], params=params, estimated_cost=cost,
                           ai_label=bool(ctx.config.get("ai_label", (ctx.user.prefs or {}).get("ai_label", True))),
                           preset_name=(idea.get("title") or ctx.sc.name)[:100], run_id=ctx.run.id)
            ctx.session.add(g)
            ids.append(g.id)
        ctx.run.cost = Decimal(ctx.run.cost or 0) + cost * variants
        ctx.remember(ids=ids, started_at=now().isoformat())
        ctx.log(f"Заказано роликов: {variants} ({model.title}), оценка ${float(cost * variants):.2f}")
        return 15
    gens, done = await _gens_state(ctx, mem["ids"])
    if not done:
        if _timeout(ctx):
            raise StepError("Ролик не готов за 6 часов")
        return 20
    ok = [g for g in gens if g.status == "completed"]
    if not ok:
        raise StepError("Ролик не получился: " + "; ".join(g.error or g.status for g in gens)[:300])
    ctx.set_var("videos", [g.id for g in ok])
    ctx.log(f"Готово роликов: {len(ok)} из {len(gens)}")
    return None


JOB_OPTIONS = {
    "link_video": ("style", "seconds", "language", "endpoint_id", "voice", "voice_name", "voice_style", "subtitles",
                   "instructions", "ai_label", "notes"),
    "ugc": ("tone", "seconds", "language", "actor_key", "actor_notes", "image_endpoint_id", "endpoint_id",
            "subtitles", "instructions", "ai_label", "notes"),
    "clips": ("count", "min_seconds", "max_seconds", "layout", "subtitles", "language", "instructions", "ai_label"),
}

JOB_DEFAULTS = {
    "link_video": {"style": "review", "seconds": 30, "language": "русский", "voice": True, "voice_name": "nova",
                   "voice_style": "", "subtitles": True, "instructions": "", "ai_label": True, "image_keys": [],
                   "notes": ""},
    "ugc": {"tone": "honest", "seconds": 15, "language": "русский", "actor_key": "", "actor_notes": "",
            "image_endpoint_id": "", "subtitles": True, "instructions": "", "ai_label": True, "image_keys": [],
            "notes": ""},
    "clips": {"count": 3, "min_seconds": 15, "max_seconds": 60, "layout": "crop", "subtitles": True, "language": "",
              "instructions": "", "ai_label": False, "keep_source": False, "upload_key": ""},
}


async def step_job(ctx: Ctx):
    kind = ctx.step["type"]
    mem = ctx.mem()
    if not mem.get("job_id"):
        url = ctx.get("url") or render("{{trigger.link}}", ctx.data)
        if not url or not url.lower().startswith(("http://", "https://")):
            raise StepError("Нет ссылки: укажите её в шаге или используйте триггер со ссылкой (RSS, вебхук)")
        if not await get_key(ctx.session, "higgsfield" if kind != "clips" else "openai"):
            raise StepError("Нет ключа " + ("Higgsfield" if kind != "clips" else "OpenAI (распознавание речи)"))
        options = dict(JOB_DEFAULTS[kind])
        for name in JOB_OPTIONS[kind]:
            if name in ctx.config and ctx.config[name] not in (None, ""):
                options[name] = ctx.get(name)
        if kind in ("link_video", "ugc") and not options.get("endpoint_id"):
            raise StepError("Не выбрана видеомодель для шага")
        if kind == "ugc" and not options.get("actor_key") and not options.get("image_endpoint_id"):
            raise StepError("Для UGC нужно фото героя или модель, которая его нарисует")
        wants_openai = options.get("subtitles") or (kind == "link_video" and options.get("voice"))
        if wants_openai and kind != "clips" and not await get_key(ctx.session, "openai"):
            raise StepError("Для озвучки и субтитров нужен ключ OpenAI — добавьте его или выключите их в шаге")
        trig = ctx.data.get("trigger") or {}
        options["url"] = url
        options["title"] = (trig.get("title") or "")[:300]
        if trig.get("text") and kind != "clips":
            options["notes"] = f"{options.get('notes') or ''}\n{trig['text']}".strip()[:3000]
        job = Job(id=new_id(), user_id=ctx.user.id, kind=kind, title=options["title"] or ctx.sc.name,
                  options=options, state={}, result={}, stage="В очереди", run_id=ctx.run.id)
        ctx.session.add(job)
        ctx.remember(job_id=job.id, started_at=now().isoformat())
        ctx.log(f"Запущена задача «{STEPS[kind]}»")
        return 30
    job = await ctx.session.get(Job, mem["job_id"])
    if job is None:
        raise StepError("Задача удалена")
    if job.status in ("queued", "running"):
        if _timeout(ctx):
            raise StepError("Задача не закончилась за 6 часов")
        return 30
    if job.status != "completed":
        raise StepError(f"Задача не получилась: {job.error or job.status}")
    ctx.run.cost = Decimal(ctx.run.cost or 0) + Decimal(job.cost or 0)
    gens = (await ctx.session.scalars(select(Generation).where(Generation.job_id == job.id,
                                                               Generation.endpoint_id.startswith("ways/"),
                                                               Generation.status == "completed"))).all()
    if not gens:
        raise StepError("Задача не дала роликов")
    ctx.set_var("videos", [g.id for g in gens])
    first = gens[0].params or {}
    if first.get("caption") and not (ctx.data.get("idea") or {}).get("caption"):
        ctx.set_var("idea", {**(ctx.data.get("idea") or {}), "title": gens[0].prompt, "caption": first["caption"]})
    ctx.log(f"Готово роликов: {len(gens)}")
    return None


async def step_publish(ctx: Ctx):
    if ctx.mem().get("done"):
        return None
    ids = list(ctx.data.get("videos") or [])
    if not ids:
        raise StepError("Нечего публиковать: перед этим шагом нужен шаг, который делает ролик")
    conf = publishing.publish_settings(ctx.user)
    idea = ctx.data.get("idea") or {}
    use_idea = ctx.config.get("use_idea_text", True)
    when = ctx.config.get("when") or conf.get("when") or "now"
    max_videos = max(1, int(ctx.config.get("max_videos") or 10))
    made = []
    for gen_id in ids[:max_videos]:
        gen = await ctx.session.get(Generation, gen_id)
        if gen is None or gen.status != "completed":
            continue
        fields: dict = {"approval": bool(ctx.config.get("approval", True)), "when": when if when != "at" else "now",
                        "platforms": [p for p in ctx.config.get("platforms") or [] if p] or None}
        if use_idea:
            caption = gen.params.get("caption") if gen.job_id else None
            fields |= {"title": (idea.get("title") or gen.prompt or "")[:300],
                       "caption": caption or idea.get("caption") or "", "hashtags": idea.get("hashtags") or []}
        if ctx.config.get("delay_minutes"):
            fields["when"], fields["scheduled_at"] = "at", now() + timedelta(minutes=int(ctx.config["delay_minutes"]))
        p = publishing.new_publication(ctx.user, gen, conf, source="scenario", **fields)
        ctx.session.add(p)
        made.append(p.id)
    if not made:
        raise StepError("Ролики не готовы для публикации")
    ctx.set_var("publications", made)
    ctx.remember(done=True)
    ctx.log("Отправлено " + ("на одобрение" if ctx.config.get("approval", True) else "в публикацию")
            + f": {len(made)}")
    return None


async def step_notify(ctx: Ctx):
    if ctx.mem().get("done"):
        return None
    from . import bot
    token = await get_key(ctx.session, "telegram")
    chat = bot.linked_chat(ctx.user)
    text = ctx.get("text") or f"Сценарий «{ctx.sc.name}» дошёл до этого шага"
    if token and chat:
        try:
            await telegram.send_text(token, chat, telegram.esc(text))
        except telegram.TelegramError as exc:
            ctx.log(f"Telegram: {exc}", "warn")
    else:
        ctx.log("Telegram не привязан — сообщение не отправлено", "warn")
    ctx.remember(done=True)
    return None


async def step_delay(ctx: Ctx):
    mem = ctx.mem()
    if not mem.get("until"):
        minutes = max(1, int(ctx.config.get("minutes") or 60))
        until = now() + timedelta(minutes=minutes)
        ctx.remember(until=until.isoformat())
        ctx.log(f"Пауза {minutes} мин")
        return minutes * 60
    left = (datetime.fromisoformat(mem["until"]) - now()).total_seconds()
    return int(left) + 1 if left > 0 else None


HANDLERS = {"idea": step_idea, "condition": step_condition, "generate": step_generate, "link_video": step_job,
            "ugc": step_job, "clips": step_job, "publish": step_publish, "notify": step_notify, "delay": step_delay}


# ------------------------------------------------------------------ граф шагов
# Сценарий из конструктора — граф: у триггера есть start, у шага next, у условия ещё else (ветка «нет»).
# Старые сценарии без связей идут по порядку списка.

MAX_HOPS = 60


def is_graph(sc: Scenario) -> bool:
    return "start" in (sc.trigger or {}) or any("next" in s for s in sc.steps or [])


def start_id(sc: Scenario) -> str | None:
    steps = sc.steps or []
    if is_graph(sc):
        return (sc.trigger or {}).get("start") or None
    return steps[0]["id"] if steps else None


def next_id(sc: Scenario, step: dict, branch: str = "next") -> str | None:
    if is_graph(sc):
        return step.get(branch) or None
    if branch != "next":
        return None
    ids = [s.get("id") for s in sc.steps or []]
    i = ids.index(step.get("id")) if step.get("id") in ids else -1
    return ids[i + 1] if 0 <= i < len(ids) - 1 else None


def find_cycle(trigger: dict, steps: list[dict]) -> bool:
    """Есть ли петля в связях (петли запрещены: запуск шёл бы бесконечно)."""
    edges = {s["id"]: [x for x in (s.get("next"), s.get("else")) if x] for s in steps}
    state: dict[str, int] = {}

    def visit(node: str) -> bool:
        if state.get(node) == 1:
            return True
        if state.get(node) == 2 or node not in edges:
            return False
        state[node] = 1
        if any(visit(n) for n in edges[node]):
            return True
        state[node] = 2
        return False

    return any(visit(n) for n in edges)


async def advance(session: AsyncSession, run: ScenarioRun) -> None:
    """Выполнить шаги запуска, пока не придётся ждать."""
    sc = await session.get(Scenario, run.scenario_id)
    user = await session.get(User, run.user_id)
    if sc is None or user is None:
        run.status, run.finished_at, run.error = "failed", now(), "Сценарий удалён"
        return
    run.status = "running"
    steps = sc.steps or []
    by_id = {s.get("id"): (i, s) for i, s in enumerate(steps)}
    vars_ = dict(run.vars or {})
    if "_at" not in vars_:
        vars_["_at"] = start_id(sc)
        vars_["_path"] = []
        run.vars = vars_
    while (cur := (run.vars or {}).get("_at")):
        if cur not in by_id:
            raise StepError("Связь ведёт к удалённому шагу — проверьте сценарий")
        if len((run.vars or {}).get("_path") or []) >= MAX_HOPS:
            raise StepError("Слишком много шагов в одном запуске")
        index, step = by_id[cur]
        handler = HANDLERS.get(step.get("type"))
        if handler is None:
            raise StepError(f"Неизвестный шаг: {step.get('type')}")
        ctx = Ctx(session, sc, run, user, index, step)
        branch = "next"
        try:
            wait = await handler(ctx)
        except Stop as exc:
            target = next_id(sc, step, "else")
            if not target:
                raise
            ctx.log(f"Условие: нет ({exc}) → ветка «нет»", "warn")
            wait, branch = None, "else"
        if wait:
            run.status, run.next_run_at = "waiting", now() + timedelta(seconds=wait)
            return
        v = dict(run.vars or {})
        v["_path"] = [*(v.get("_path") or []), cur]
        v["_at"] = next_id(sc, step, branch)
        run.vars = v
        run.step_index = len(v["_path"])
    run.status, run.finished_at, run.next_run_at = "completed", now(), None
    add_log(run, "Готово")


async def process_runs(session: AsyncSession) -> list[ScenarioRun]:
    """Продвинуть запуски. Возвращает те, что упали — для уведомления."""
    due = (ScenarioRun.next_run_at.is_(None)) | (ScenarioRun.next_run_at <= now())
    rows = (await session.scalars(select(ScenarioRun).where(ScenarioRun.status.in_(("queued", "waiting")), due)
                                  .order_by(ScenarioRun.created_at).limit(10).with_for_update(skip_locked=True))).all()
    failed = []
    for run in rows:
        run.attempts += 1
        try:
            await advance(session, run)
        except Stop as exc:
            run.status, run.finished_at, run.next_run_at = "skipped", now(), None
            add_log(run, f"Остановлено условием: {exc}", "warn")
        except StepError as exc:
            run.status, run.finished_at, run.error, run.next_run_at = "failed", now(), str(exc)[:1000], None
            add_log(run, str(exc), "error", step_id=(run.vars or {}).get("_at"))
            failed.append(run)
        except Exception as exc:  # noqa: BLE001
            log.exception("Сценарий, запуск %s", run.id)
            await session.rollback()
            run = await session.get(ScenarioRun, run.id)
            if run.attempts >= 5:
                run.status, run.finished_at, run.error = "failed", now(), f"Сбой: {str(exc)[:300]}"
                failed.append(run)
            else:
                run.status, run.next_run_at = "waiting", now() + timedelta(seconds=60 * run.attempts)
            add_log(run, f"Сбой: {str(exc)[:300]}", "error")
        await session.commit()
    return failed


async def tick() -> None:
    """Один проход: сработавшие триггеры и продвижение запусков. «Стоп всё» ставит сценарии на паузу."""
    async with db.SessionLocal() as session:
        if await stopped(session):
            return
        await fire_due(session)
        failed = await process_runs(session)
        if failed:
            from . import bot
            token = await get_key(session, "telegram")
            for run in failed:
                sc = await session.get(Scenario, run.scenario_id)
                user = await session.get(User, run.user_id)
                await bot.notify(session, token, user, "gen_failed",
                                 f"⚠️ Сценарий «{telegram.esc(sc.name if sc else '')}»: {telegram.esc(run.error[:300])}")


async def cancel_run(session: AsyncSession, run: ScenarioRun) -> None:
    """Остановить запуск: незапущенные ролики отменяются, публикации на одобрении остаются."""
    for mem in ((run.vars or {}).get("_steps") or {}).values():
        for gen_id in mem.get("ids") or []:
            g = await session.get(Generation, gen_id)
            if g and g.status == "queued":
                g.status, g.finished_at, g.error = "canceled", now(), "Запуск сценария отменён"
        if mem.get("job_id"):
            job = await session.get(Job, mem["job_id"])
            if job and job.status in ("queued", "running"):
                job.cancel_requested = True
    run.status, run.finished_at, run.next_run_at = "canceled", now(), None
    add_log(run, "Отменено вручную", "warn")


def run_view(run: ScenarioRun, full: bool = False) -> dict:
    data = {"id": run.id, "scenario_id": run.scenario_id, "status": run.status, "source": run.source,
            "title": (run.trigger_data or {}).get("title") or ((run.vars or {}).get("idea") or {}).get("title") or "",
            "step_index": run.step_index, "path": (run.vars or {}).get("_path") or [],
            "current": (run.vars or {}).get("_at"), "error": run.error, "cost": float(run.cost or 0),
            "videos": (run.vars or {}).get("videos") or [], "publications": (run.vars or {}).get("publications") or [],
            "created_at": run.created_at.isoformat() if run.created_at else None,
            "finished_at": run.finished_at.isoformat() if run.finished_at else None}
    if full:
        data |= {"log": run.log or [], "trigger_data": run.trigger_data or {},
                 "idea": (run.vars or {}).get("idea")}
    return data


def scenario_view(sc: Scenario, base_url: str = "") -> dict:
    state = sc.state or {}
    data = {"id": sc.id, "name": sc.name, "description": sc.description, "template": sc.template,
            "enabled": sc.enabled, "trigger": sc.trigger or {}, "steps": sc.steps or [],
            "limits": DEFAULT_LIMITS | (sc.limits or {}),
            "next_run_at": sc.next_run_at.isoformat() if sc.next_run_at else None,
            "last_run_at": sc.last_run_at.isoformat() if sc.last_run_at else None,
            "last_error": state.get("last_error") or "",
            "recent_ideas": (state.get("recent_ideas") or [])[:10]}
    if (sc.trigger or {}).get("type") == "webhook":
        data["webhook_url"] = f"{base_url.rstrip('/')}/api/hooks/{sc.id}?token={state.get('token', '')}"
    return data


async def has_active(session: AsyncSession, sc: Scenario) -> bool:
    return bool(await session.scalar(select(func.count()).select_from(ScenarioRun).where(
        ScenarioRun.scenario_id == sc.id, ScenarioRun.status.in_(ACTIVE))))

