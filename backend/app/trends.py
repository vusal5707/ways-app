"""Тренды: что сейчас популярно в Google, YouTube и TikTok. Собираются воркером по расписанию из админки и
служат источником идей: страница «Тренды», триггер сценария «Новый тренд» и шаг «Идея от ИИ» с трендами.

Источники:
- Google Trends — открытая RSS-лента «Сейчас в тренде» по стране, без ключа.
- YouTube — официальный YouTube Data API (chart=mostPopular), ключ "youtube" из админки. Из тегов популярных
  видео дополнительно собираются популярные хэштеги.
- TikTok — официального API трендов нет, поэтому платный сервис Apify с актором, который читает TikTok
  Creative Center (хэштеги) и Explore (звуки, видео). Ключ "apify" из админки, актор меняется в настройках."""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import quote_plus

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from .models import TrendItem, new_id, now
from .store import get_key, get_setting, put_setting

log = logging.getLogger("ways.trends")

SOURCES = {"google": "Google Trends", "youtube": "YouTube", "tiktok": "TikTok"}
KINDS = {"topic": "Тема", "video": "Видео", "hashtag": "Хэштег", "sound": "Звук"}
TIKTOK_KINDS = ("hashtag", "sound", "video")
DEFAULT_ACTOR = "automation-lab~tiktok-trends-scraper"
KEEP_DAYS = 30

DEFAULTS = {
    "enabled": True,
    "regions": {"google": ["RU"], "youtube": ["RU"], "tiktok": ["US"]},
    "every_hours": {"google": 2, "youtube": 6, "tiktok": 24},
    "sources": {"google": True, "youtube": True, "tiktok": False},
    "tiktok_kinds": ["hashtag", "sound"],
    "tiktok_actor": DEFAULT_ACTOR,
    "youtube_category": "",
}


class TrendError(Exception):
    pass


async def get_settings(session: AsyncSession) -> dict:
    raw = await get_setting(session, "trends")
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    for k, v in raw.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k].update(v)
        elif k in out:
            out[k] = v
    return out


def clean_settings(data: dict) -> dict:
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    out["enabled"] = bool(data.get("enabled", True))
    for src in SOURCES:
        regions = (data.get("regions") or {}).get(src) or []
        regions = [str(r).strip().upper()[:2] for r in regions if re.fullmatch(r"\s*[A-Za-z]{2}\s*", str(r))]
        out["regions"][src] = list(dict.fromkeys(regions))[:5] or DEFAULTS["regions"][src]
        hours = (data.get("every_hours") or {}).get(src, DEFAULTS["every_hours"][src])
        try:
            out["every_hours"][src] = max(1, min(24 * 7, int(hours)))
        except (TypeError, ValueError):
            out["every_hours"][src] = DEFAULTS["every_hours"][src]
        out["sources"][src] = bool((data.get("sources") or {}).get(src, DEFAULTS["sources"][src]))
    out["tiktok_kinds"] = [k for k in data.get("tiktok_kinds") or [] if k in TIKTOK_KINDS] or ["hashtag"]
    actor = str(data.get("tiktok_actor") or DEFAULT_ACTOR).strip().replace("/", "~")
    if not re.fullmatch(r"[\w.-]+~[\w.-]+", actor):
        raise ValueError("Актор Apify — в виде автор~название, например " + DEFAULT_ACTOR)
    out["tiktok_actor"] = actor[:200]
    cat = str(data.get("youtube_category") or "").strip()
    out["youtube_category"] = cat if cat.isdigit() else ""
    return out


# ------------------------------------------------------------------ разбор чисел

def parse_count(raw) -> int | None:
    """«2K+», «1,5 млн», «200+», «12000» → число."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    text = str(raw).strip().lower().replace(" ", "").replace(" ", "").rstrip("+")
    m = re.match(r"^([\d.,]+)(k|m|b|тыс\.?|млн|млрд)?", text)
    if not m:
        return None
    num = m.group(1)
    num = num.replace(",", ".") if num.count(",") == 1 and "." not in num and m.group(2) else num.replace(",", "")
    try:
        value = float(num)
    except ValueError:
        return None
    mult = {"k": 1e3, "тыс": 1e3, "тыс.": 1e3, "m": 1e6, "млн": 1e6, "b": 1e9, "млрд": 1e9}.get(m.group(2) or "", 1)
    return int(value * mult)


def iso_seconds(raw: str) -> int | None:
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", raw or "")
    if not m:
        return None
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


# ------------------------------------------------------------------ Google Trends

def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_google(xml_text: str, region: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise TrendError("Google Trends вернул не RSS") from exc
    out = []
    for el in root.iter():
        if _local(el.tag) != "item":
            continue
        item = {"title": "", "traffic": None, "picture": "", "news": []}
        for child in el:
            name, value = _local(child.tag), (child.text or "").strip()
            if name == "title":
                item["title"] = value
            elif name == "approx_traffic":
                item["traffic"] = parse_count(value)
            elif name == "picture":
                item["picture"] = value
            elif name == "news_item":
                news = {_local(n.tag): (n.text or "").strip() for n in child}
                if news.get("news_item_title"):
                    item["news"].append({"title": news["news_item_title"], "url": news.get("news_item_url", ""),
                                         "source": news.get("news_item_source", "")})
        if not item["title"]:
            continue
        out.append({
            "source": "google", "kind": "topic", "region": region, "key": item["title"].lower()[:300],
            "title": item["title"][:500],
            "url": item["news"][0]["url"] if item["news"] else
            "https://www.google.com/search?q=" + quote_plus(item["title"]),
            "text": "; ".join(n["title"] for n in item["news"][:3])[:2000],
            "metric": item["traffic"], "extra": {"image": item["picture"], "news": item["news"][:3]},
        })
    return out


async def fetch_google(client: httpx.AsyncClient, region: str) -> list[dict]:
    resp = await client.get("https://trends.google.com/trending/rss", params={"geo": region})
    if resp.status_code != 200:
        raise TrendError(f"Google Trends ответил {resp.status_code}")
    return parse_google(resp.text, region)


# ------------------------------------------------------------------ YouTube

def parse_youtube(data: dict, region: str) -> list[dict]:
    out, tags, tag_views = [], Counter(), Counter()
    for item in data.get("items") or []:
        sn, st = item.get("snippet") or {}, item.get("statistics") or {}
        vid = item.get("id")
        if not vid or not sn.get("title"):
            continue
        views = parse_count(st.get("viewCount"))
        seconds = iso_seconds((item.get("contentDetails") or {}).get("duration") or "")
        video_tags = [t for t in sn.get("tags") or [] if isinstance(t, str)][:30]
        video_tags += re.findall(r"#([\w\d_]+)", f"{sn.get('title', '')} {sn.get('description', '')}")
        for t in {t.lower().lstrip("#") for t in video_tags if 1 < len(t) <= 40}:
            tags[t] += 1
            tag_views[t] += views or 0
        thumbs = sn.get("thumbnails") or {}
        out.append({
            "source": "youtube", "kind": "video", "region": region, "key": vid,
            "title": sn["title"][:500], "url": f"https://www.youtube.com/watch?v={vid}",
            "text": (sn.get("description") or "")[:1500], "metric": views,
            "extra": {"channel": sn.get("channelTitle", ""), "image": (thumbs.get("medium") or thumbs.get("default") or {}).get("url", ""),
                      "seconds": seconds, "short": bool(seconds and seconds <= 180),
                      "likes": parse_count(st.get("likeCount")), "comments": parse_count(st.get("commentCount")),
                      "hashtags": list(dict.fromkeys(t.lower().lstrip("#") for t in video_tags))[:10]},
        })
    for tag, count in tags.most_common(30):
        if count < 2:
            break
        out.append({"source": "youtube", "kind": "hashtag", "region": region, "key": tag, "title": f"#{tag}",
                    "url": f"https://www.youtube.com/hashtag/{tag}", "text": f"Встречается в {count} популярных видео",
                    "metric": tag_views[tag], "extra": {"videos": count}})
    return out


async def fetch_youtube(client: httpx.AsyncClient, key: str, region: str, category: str = "") -> list[dict]:
    params = {"part": "snippet,statistics,contentDetails", "chart": "mostPopular", "regionCode": region,
              "maxResults": 50, "key": key}
    if category:
        params["videoCategoryId"] = category
    resp = await client.get("https://www.googleapis.com/youtube/v3/videos", params=params)
    if resp.status_code != 200:
        try:
            message = resp.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = resp.text[:200]
        raise TrendError(f"YouTube: {message}")
    return parse_youtube(resp.json(), region)


async def check_youtube(key: str) -> tuple[bool, str]:
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            items = await fetch_youtube(client, key, "US")
        except (TrendError, httpx.HTTPError) as exc:
            return False, str(exc) or exc.__class__.__name__
    return True, f"Ключ работает, популярных видео: {len([i for i in items if i['kind'] == 'video'])}"


# ------------------------------------------------------------------ TikTok через Apify

def parse_tiktok(rows: list[dict], region: str) -> list[dict]:
    out = []
    for r in rows:
        kind = r.get("type")
        name = str(r.get("name") or "").strip()
        if kind == "hashtag" and name:
            tag = name.lstrip("#")
            out.append({"source": "tiktok", "kind": "hashtag", "region": region, "key": tag.lower()[:300],
                        "title": f"#{tag}", "url": r.get("hashtagUrl") or f"https://www.tiktok.com/tag/{tag}",
                        "text": ", ".join(r.get("industries") or [])[:500],
                        "metric": parse_count(r.get("videoViews")),
                        "extra": {"posts": parse_count(r.get("publishedVideoCount")),
                                  "stage": r.get("trendStage") or r.get("trend") or "",
                                  "momentum": r.get("momentumPct"), "rank": r.get("rank")}})
        elif kind == "sound" and name:
            sid = str(r.get("soundId") or name)
            author = r.get("soundAuthor") or ""
            out.append({"source": "tiktok", "kind": "sound", "region": region, "key": sid[:300],
                        "title": f"{name} — {author}" if author else name,
                        "url": r.get("linkedVideoUrl") or r.get("exampleVideoUrl") or "",
                        "text": "", "metric": parse_count(r.get("videosInSample")),
                        "extra": {"image": r.get("soundCover") or "", "seconds": r.get("duration"),
                                  "commercial": r.get("isCommercial"), "example": r.get("exampleVideoUrl") or ""}})
        elif kind == "video" and (r.get("videoId") or r.get("videoUrl")):
            vid = str(r.get("videoId") or r.get("videoUrl"))
            out.append({"source": "tiktok", "kind": "video", "region": region, "key": vid[:300],
                        "title": (r.get("videoDesc") or name or "Видео TikTok")[:500], "url": r.get("videoUrl") or "",
                        "text": (r.get("videoDesc") or "")[:1500], "metric": parse_count(r.get("playCount")),
                        "extra": {"image": r.get("videoCoverUrl") or "", "channel": r.get("authorHandle") or "",
                                  "hashtags": [h.lstrip("#") for h in r.get("hashtags") or []][:10],
                                  "sound": r.get("soundName") or "", "seconds": r.get("durationSeconds"),
                                  "likes": parse_count(r.get("likeCountVideo"))}})
    return out


async def fetch_tiktok(client: httpx.AsyncClient, key: str, actor: str, kind: str, region: str) -> list[dict]:
    url = f"https://api.apify.com/v2/acts/{actor}/run-sync-get-dataset-items"
    payload = {"trendType": kind, "countryCode": region, "period": 7, "maxResults": 50}
    resp = await client.post(url, params={"timeout": 280}, json=payload, headers={"Authorization": f"Bearer {key}"},
                             timeout=300)
    if resp.status_code not in (200, 201):
        try:
            message = resp.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = resp.text[:200]
        raise TrendError(f"Apify ({resp.status_code}): {message}")
    rows = resp.json()
    if not isinstance(rows, list):
        raise TrendError("Apify вернул не список")
    return parse_tiktok(rows, region)


async def check_apify(key: str) -> tuple[bool, str]:
    async with httpx.AsyncClient(timeout=20) as client:
        try:
            resp = await client.get("https://api.apify.com/v2/users/me", headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as exc:
            return False, f"Apify недоступен ({exc.__class__.__name__})"
    if resp.status_code != 200:
        return False, f"Apify ответил {resp.status_code}: ключ не подходит"
    name = ((resp.json() or {}).get("data") or {}).get("username") or ""
    return True, f"Ключ работает{', аккаунт ' + name if name else ''}"


# ------------------------------------------------------------------ сохранение и сбор

async def store(session: AsyncSession, source: str, kind: str, region: str, items: list[dict]) -> int:
    """Записать свежий список: новые добавляются, знакомые обновляются, пропавшие становятся неактивными."""
    existing = {t.key: t for t in (await session.scalars(select(TrendItem).where(
        TrendItem.source == source, TrendItem.kind == kind, TrendItem.region == region))).all()}
    seen = set()
    ranked = [i for i in items if i["kind"] == kind]
    for index, item in enumerate(ranked):
        if item["key"] in seen:
            continue
        seen.add(item["key"])
        row = existing.get(item["key"])
        if row is None:
            row = TrendItem(id=new_id(), source=source, kind=kind, region=region, key=item["key"], first_seen_at=now())
            session.add(row)
        row.title, row.url, row.text = item["title"], (item.get("url") or "")[:1000], item.get("text") or ""
        row.metric, row.extra = item.get("metric"), item.get("extra") or {}
        row.rank = int(item.get("rank") or index + 1)
        row.active, row.last_seen_at = True, now()
    for key, row in existing.items():
        if key not in seen:
            row.active = False
    return len(seen)


def _due(state: dict, name: str, hours: int) -> bool:
    at = (state.get(name) or {}).get("at")
    if not at:
        return True
    return now() - datetime.fromisoformat(at) >= timedelta(hours=hours) - timedelta(minutes=2)


async def collect(session: AsyncSession, force: bool = False, only: str | None = None) -> dict:
    """Собрать тренды, у которых подошло время (или все включённые — с force). Возвращает состояние."""
    conf = await get_settings(session)
    state = await get_setting(session, "trends_state")
    keys = {"youtube": await get_key(session, "youtube"), "tiktok": await get_key(session, "apify")}
    async with httpx.AsyncClient(timeout=30, follow_redirects=True,
                                 headers={"User-Agent": "Mozilla/5.0 (compatible; WaysBot/1.0)"}) as client:
        for source in SOURCES:
            if only and source != only:
                continue
            if not conf["sources"].get(source):
                continue
            for region in conf["regions"].get(source) or []:
                name = f"{source}:{region}"
                if not force and not _due(state, name, conf["every_hours"][source]):
                    continue
                entry = {"at": now().isoformat(), "ok": True, "message": "", "count": 0}
                try:
                    if source == "google":
                        items = await fetch_google(client, region)
                        entry["count"] = await store(session, "google", "topic", region, items)
                    elif source == "youtube":
                        if not keys["youtube"]:
                            raise TrendError("Нет ключа YouTube Data API — добавьте его в админке")
                        items = await fetch_youtube(client, keys["youtube"], region, conf["youtube_category"])
                        for kind in ("video", "hashtag"):
                            entry["count"] += await store(session, "youtube", kind, region, items)
                    else:
                        if not keys["tiktok"]:
                            raise TrendError("Нет ключа Apify — добавьте его в админке")
                        for kind in conf["tiktok_kinds"]:
                            items = await fetch_tiktok(client, keys["tiktok"], conf["tiktok_actor"], kind, region)
                            entry["count"] += await store(session, "tiktok", kind, region, items)
                except (TrendError, httpx.HTTPError) as exc:
                    entry.update(ok=False, message=str(exc)[:300] or exc.__class__.__name__)
                    log.warning("Тренды %s: %s", name, entry["message"])
                state[name] = entry
                await session.commit()
                await put_setting(session, "trends_state", state)
    await session.execute(delete(TrendItem).where(TrendItem.active.is_(False),
                                                  TrendItem.last_seen_at < now() - timedelta(days=KEEP_DAYS)))
    state.pop("force", None)
    state["checked_at"] = now().isoformat()
    await put_setting(session, "trends_state", state)
    return state


async def tick(session: AsyncSession) -> None:
    conf = await get_settings(session)
    state = await get_setting(session, "trends_state")
    force = bool(state.get("force"))
    if not conf["enabled"] and not force:
        return
    await collect(session, force=force)


# ------------------------------------------------------------------ выборка

def view(t: TrendItem) -> dict:
    return {"id": t.id, "source": t.source, "kind": t.kind, "region": t.region, "title": t.title, "url": t.url,
            "text": t.text, "metric": t.metric, "rank": t.rank, "extra": t.extra or {}, "active": t.active,
            "first_seen_at": t.first_seen_at.isoformat() if t.first_seen_at else None,
            "last_seen_at": t.last_seen_at.isoformat() if t.last_seen_at else None}


async def current(session: AsyncSession, sources: list[str] | None = None, kinds: list[str] | None = None,
                  regions: list[str] | None = None, limit: int = 50) -> list[TrendItem]:
    q = select(TrendItem).where(TrendItem.active.is_(True))
    if sources:
        q = q.where(TrendItem.source.in_(sources))
    if kinds:
        q = q.where(TrendItem.kind.in_(kinds))
    if regions:
        q = q.where(TrendItem.region.in_([r.upper() for r in regions]))
    rows = (await session.scalars(q.order_by(TrendItem.first_seen_at.desc()).limit(2000))).all()
    # по каждому источнику — сначала верх списка; источники чередуются, чтобы один не забивал всё
    groups: dict[tuple, list[TrendItem]] = {}
    for r in sorted(rows, key=lambda r: r.rank):
        groups.setdefault((r.source, r.kind, r.region), []).append(r)
    out, i = [], 0
    while len(out) < limit and any(i < len(g) for g in groups.values()):
        out += [g[i] for g in groups.values() if i < len(g)]
        i += 1
    return out[:limit]


def fmt_count(n: int | None) -> str:
    if not n:
        return ""
    for div, suffix in ((1e9, " млрд"), (1e6, " млн"), (1e3, " тыс.")):
        if n >= div:
            return f"{n / div:.1f}".rstrip("0").rstrip(".") + suffix
    return str(n)


def describe(t: TrendItem) -> str:
    """Одна строка о тренде для промпта ИИ."""
    parts = [f"{SOURCES.get(t.source, t.source)}, {KINDS.get(t.kind, t.kind).lower()}: {t.title}"]
    metric = fmt_count(t.metric)
    if metric:
        parts.append(f"{'запросов' if t.source == 'google' else 'просмотров'} ~{metric}")
    if t.extra.get("stage"):
        parts.append(f"стадия: {t.extra['stage']}")
    if t.text and t.kind in ("topic", "video"):
        parts.append(t.text[:200])
    return " · ".join(parts)


def trigger_data(t: TrendItem) -> dict:
    tags = t.extra.get("hashtags") or ([t.title.lstrip("#")] if t.kind == "hashtag" else [])
    return {"id": t.id, "title": t.title, "link": t.url, "text": describe(t), "source": SOURCES.get(t.source, t.source),
            "kind": KINDS.get(t.kind, t.kind), "hashtags": " ".join(f"#{h}" for h in tags), "region": t.region,
            "image": t.extra.get("image") or ""}

