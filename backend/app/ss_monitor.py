"""Монитор ss.lv: проверка разделов по расписанию, база объявлений и история цен, подбор под поиски."""
from __future__ import annotations

import logging
import random
import statistics
from datetime import datetime, timedelta

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError, InvalidRequestError

from . import ss_filters, ss_parse
from .models import SsAd, SsHit, SsPrice, SsSearch, SsSection, now
from .store import get_setting, put_setting

log = logging.getLogger("ways.ss")

EVERY = timedelta(minutes=5)
SOON = timedelta(minutes=1)  # первая проверка не уместилась в один проход
JITTER = 90            # секунд: запросы не уходят строго по часам
DEEP_EVERY = 6         # каждый шестой проход читает все страницы раздела: ищем подешевевшие и снятые
MAX_PAGES = 5
MAX_SECTIONS = 10      # на один поиск
MAX_SEARCHES = 50
FIRST_DETAILS = 5       # столько самых дешёвых проверяем по полному описанию перед первой сводкой
MAX_DETAILS = 15       # страниц объявлений за один проход раздела
EMPTY_ALERT = 3        # столько пустых проверок подряд — похоже, сменилась вёрстка
CATALOG_TTL = timedelta(days=7)
KEEP_GONE = timedelta(days=90)


# ------------------------------------------------------------------ каталог

async def catalog(session, path: str) -> list[dict]:
    """Марки или модели раздела. Хранится неделю, чтобы не ходить на сайт при каждом новом поиске."""
    key = "ss_cat:" + path.removeprefix("/ru/")[:50]
    saved = await get_setting(session, key)
    if saved.get("path") == path and saved.get("items") and datetime.fromisoformat(saved["at"]) > now() - CATALOG_TTL:
        return saved["items"]
    items = ss_parse.parse_catalog(await ss_parse.fetch(ss_parse.BASE + path), path)
    if items:
        await put_setting(session, key, {"path": path, "items": items, "at": now().isoformat()})
    return items


async def resolve(session, q: ss_filters.Query) -> tuple[list[dict], str]:
    """Фраза → разделы ss.lv. Второе значение — что ответить, если не нашли."""
    if not q.model:
        return [], "Не понял, что искать. Напишите модель, например: айфон 14 про до 400"
    for kind in ([q.kind] if q.kind else ["cars", "phones"]):
        brand = ss_filters.find_brand(q, await catalog(session, ss_filters.root_path(kind)))
        if brand is None:
            continue
        q.kind = kind
        models = await catalog(session, brand["path"])
        found = ss_filters.find_models(q, brand, models)
        if found:
            return [{"path": m["path"], "name": ss_filters.section_name(brand, m)} for m in found], ""
        hint = ", ".join(m["name"] for m in models[:12])
        return [], f"В разделе {brand['name']} не нашёл такую модель. Там есть: {hint}…"
    return [], ("Не нашёл такой марки на ss.lv. Напишите марку и модель латиницей или пришлите ссылку на раздел "
                "ss.lv, я буду следить за ним.")


# ------------------------------------------------------------------ поиски

def clean_sections(items: list) -> list[dict]:
    out: dict[str, str] = {}
    for x in items:
        raw = x.get("path") if isinstance(x, dict) else x
        raw = str(raw or "")
        path = ss_parse.section_path(ss_parse.BASE + raw if raw.startswith("/") else raw)
        name = str((x.get("name") if isinstance(x, dict) else "") or path.strip("/").split("/")[-1])[:100]
        out.setdefault(path, name)
    if not out:
        raise ValueError("Не выбран раздел ss.lv")
    if len(out) > MAX_SECTIONS:
        raise ValueError(f"Не больше {MAX_SECTIONS} разделов в одном поиске")
    return [{"path": p, "name": n} for p, n in out.items()]


async def rebaseline(session, s: SsSearch) -> None:
    """Условия изменились: подходящее сейчас запоминаем молча, дальше сообщаем только о новом."""
    s.baseline = [x["path"] for x in s.sections]
    s.announce = True
    for path in s.baseline:
        sec = await session.get(SsSection, path)
        if sec is None:
            session.add(SsSection(path=path, next_at=now()))
        else:
            sec.next_at = min(sec.next_at, now())


async def create_search(session, user_id: int, *, name: str, sections: list, filters: dict, **options) -> SsSearch:
    total = len((await session.scalars(select(SsSearch.id).where(SsSearch.user_id == user_id))).all())
    if total >= MAX_SEARCHES:
        raise ValueError(f"Не больше {MAX_SEARCHES} поисков")
    sections = clean_sections(sections)
    s = SsSearch(user_id=user_id, name=(" ".join(name.split()) or sections[0]["name"])[:120],
                 kind=ss_filters.kind_of(sections[0]["path"]), sections=sections, filters=ss_filters.clean(filters),
                 **options)
    session.add(s)
    await session.flush()
    await rebaseline(session, s)
    await session.commit()
    return s


async def update_search(session, s: SsSearch, *, filters: dict | None = None, sections: list | None = None,
                        **options) -> SsSearch:
    changed = False
    if sections is not None and (new := clean_sections(sections)) != s.sections:
        s.sections, s.kind, changed = new, ss_filters.kind_of(new[0]["path"]), True
    if filters is not None and (new_f := ss_filters.clean(filters)) != s.filters:
        s.filters, changed = new_f, True
    if options.get("paused") is False and s.paused:
        changed = True  # после паузы не засыпаем всем, что накопилось
    for k, v in options.items():
        setattr(s, k, v)
    if changed:
        await prune_hits(session, s)
        await rebaseline(session, s)
    await session.commit()
    return s


async def prune_hits(session, s: SsSearch) -> None:
    """Убираем находки, которые больше не подходят. Избранное и скрытое не трогаем."""
    rows = (await session.execute(select(SsHit, SsAd).join(SsAd, SsAd.id == SsHit.ad_id)
                                  .where(SsHit.search_id == s.id, SsHit.favorite.is_(False),
                                         SsHit.hidden.is_(False)))).all()
    paths = {x["path"] for x in s.sections}
    for hit, ad in rows:
        if ad.section not in paths or ss_filters.failures(ad, s.filters):
            if not (hit.stage or hit.note or hit.remind_at):  # с начатой покупкой не расстаёмся
                await session.delete(hit)


# ------------------------------------------------------------------ объявления

LIST_FIELDS = ("year", "mileage", "memory", "engine", "fuel", "condition", "city", "model")


async def set_price(session, ad: SsAd, price: int | None, note: str) -> None:
    ad.price_note = note
    if price is not None and price != ad.price:
        session.add(SsPrice(ad_id=ad.id, price=price))
    ad.price = price


async def store(session, path: str, items: list[ss_parse.Listing]) -> None:
    ids = [x.id for x in items]
    known = {a.id: a for a in (await session.scalars(select(SsAd).where(SsAd.id.in_(ids)))).all()}
    for x in items:
        ad = known.get(x.id)
        if ad is None:
            ad = known[x.id] = SsAd(id=x.id, section=path, url=x.url, title=x.title, text="", images=[], options={},
                                    model="", price=None, first_seen_at=now())
            session.add(ad)
            await session.flush()
        ad.title, ad.url, ad.active, ad.last_seen_at = x.title or ad.title, x.url, True, now()
        for k in LIST_FIELDS:
            if value := getattr(x, k):
                setattr(ad, k, value)
        if x.image and not ad.images:
            ad.images = [x.image]
        await set_price(session, ad, x.price, x.price_note)


async def load_detail(session, ad: SsAd) -> bool:
    """Полное описание, город, коробка, фото. False — объявление уже снято."""
    try:
        d = ss_parse.parse_detail(await ss_parse.fetch(ad.url))
    except ss_parse.Gone:
        ad.active = False
        return False
    except ss_parse.SsError as exc:
        log.warning("Объявление %s не открылось: %s", ad.id, exc)
        return True  # уведомим и без подробностей
    if not d.text and not d.options:
        return True
    ad.text, ad.options, ad.detailed_at = d.text, d.options, now()
    if d.images:
        ad.images = d.images
    for k in ("city", "gearbox", "condition", "year", "mileage"):
        if value := getattr(d, k):
            setattr(ad, k, value)
    if not ad.fuel and d.fuel:
        ad.fuel = d.fuel
    ad.memory = ad.memory or d.memory or ss_parse.parse_memory(d.text)
    if d.price is not None and ad.price is None:
        await set_price(session, ad, d.price, d.price_note)
    return True


def peer_prices(ad: SsAd, others: list[SsAd]) -> list[int]:
    """Цены похожих: та же память, модель внутри серии и близкий год."""
    return [a.price for a in others if a.id != ad.id and a.price and not a.price_note
            and (not ad.model or not a.model or a.model == ad.model)
            and (not ad.memory or not a.memory or a.memory == ad.memory)
            and (not ad.year or not a.year or abs(a.year - ad.year) <= 3)]


def too_cheap(ad: SsAd, others: list[SsAd]) -> bool:
    """Цена меньше 45% медианы похожих, у машин меньше 30%: разброс больше. Это подсказка, а не вывод: похожих нужно хотя бы пять."""
    if ad.price is None or ad.price_note:
        return False
    same = peer_prices(ad, others)
    return len(same) >= 5 and ad.price < statistics.median(same) * (0.3 if ss_filters.kind_of(ad.section) == "cars" else 0.45)


def fingerprint(ad: SsAd) -> str:
    text = ss_filters.norm(ad.title)
    return f"{text}|{ad.model}|{ad.year}|{ad.memory}" if len(text) >= 40 else ""


async def match(session, sec: SsSection, searches: list[SsSearch]) -> bool:
    """True — первая проверка какого-то поиска ещё не закончена."""
    ads = (await session.scalars(select(SsAd).where(SsAd.section == sec.path, SsAd.active.is_(True)))).all()
    details_left, unfinished = MAX_DETAILS, False
    for s in searches:
        try:
            await session.refresh(s)  # пока грузились страницы, поиск могли изменить или удалить
        except InvalidRequestError:
            continue
        if s.paused or sec.path not in [x["path"] for x in s.sections]:
            continue
        first, waiting = sec.path in (s.baseline or []), False
        by_text = bool(s.filters.get("words_all") or s.filters.get("words_any"))  # нужен полный текст
        hits = {h.ad_id: h for h in (await session.scalars(select(SsHit).where(SsHit.search_id == s.id))).all()}
        # тот же текст под новым номером — перезалив; о нём пишем, только если стало дешевле
        prints: dict[str, SsHit] = {}
        if hits:
            for old in (await session.scalars(select(SsAd).where(SsAd.id.in_(list(hits))))).all():
                if fp := fingerprint(old):
                    prints.setdefault(fp, hits[old.id])
        if first:  # среди самых дешёвых больше всего «на запчасти», а в списке видно только начало текста
            fit = [a for a in ads if a.id not in hits and a.price is not None and not ss_filters.failures(a, s.filters)]
            for ad in sorted(fit, key=lambda a: a.price)[:FIRST_DETAILS]:
                if ad.detailed_at is None:
                    await load_detail(session, ad)
        for ad in ads:
            hit = hits.get(ad.id)
            if hit is not None:
                if ad.price is not None and hit.price is None:
                    hit.price = ad.price
                elif ad.price is not None and hit.price is not None and ad.price < hit.price:
                    if ss_filters.failures(ad, s.filters):
                        continue
                    if s.notify_drop and not hit.hidden and not first:
                        if hit.status != "pending" or hit.kind == "drop":
                            hit.old_price = hit.old_price if hit.status == "pending" else hit.price
                            hit.kind, hit.status = "drop", "pending"
                    hit.price, hit.updated_at, hit.seen = ad.price, now(), False
                    hit.cheap = too_cheap(ad, ads)
                continue
            if not ad.active or ss_filters.failures(ad, s.filters):
                continue
            if (not first or by_text) and ad.detailed_at is None:
                if details_left <= 0:
                    waiting = True
                    continue  # возьмём в следующий проход
                details_left -= 1
                if not await load_detail(session, ad) or ss_filters.failures(ad, s.filters):
                    continue
            prev = (await session.scalars(select(SsPrice.price).where(SsPrice.ad_id == ad.id)
                                          .order_by(SsPrice.at.desc(), SsPrice.id.desc()).limit(2))).all()
            dropped = len(prev) == 2 and prev[0] < prev[1]
            old_price = prev[1] if dropped else None
            status, twin = "silent" if first else "pending", prints.get(fingerprint(ad) or "-")
            if twin is not None and not first:
                if twin.hidden or ad.price is None or twin.price is None or ad.price >= twin.price:
                    status = "silent"
                else:
                    dropped, old_price = True, twin.price
            if dropped and not s.notify_drop and not first:
                status = "silent"
            hit = SsHit(search_id=s.id, ad_id=ad.id, kind="drop" if dropped and not first else "new", status=status,
                        price=ad.price, old_price=None if first else old_price, cheap=too_cheap(ad, ads),
                        favorite=False, hidden=bool(twin and twin.hidden), seen=status == "silent")
            session.add(hit)
            hits[ad.id] = hit
        if first and waiting:
            unfinished = True
        elif first:
            s.baseline = [p for p in s.baseline if p != sec.path]
    return unfinished


# ------------------------------------------------------------------ проход

async def poll(session, sec: SsSection, searches: list[SsSearch]) -> bool:
    deep = sec.polls % DEEP_EVERY == 0 or any(sec.path in (s.baseline or []) for s in searches)
    items: dict[str, ss_parse.Listing] = {}
    html = await ss_parse.fetch(ss_parse.list_url(sec.path))
    pages = ss_parse.page_count(html)
    for x in ss_parse.parse_list(html):
        items.setdefault(x.id, x)
    if deep:
        for page in range(2, min(pages, MAX_PAGES) + 1):
            for x in ss_parse.parse_list(await ss_parse.fetch(ss_parse.list_url(sec.path, page))):
                items.setdefault(x.id, x)
    await store(session, sec.path, list(items.values()))
    if deep:
        sec.pages, sec.count = pages, len(items)
        if items and pages <= MAX_PAGES:  # видели раздел целиком — остальные объявления сняты
            for ad in (await session.scalars(select(SsAd).where(SsAd.section == sec.path, SsAd.active.is_(True),
                                                                SsAd.id.not_in(list(items))))).all():
                ad.active = False
    had = await session.scalar(select(SsAd.id).where(SsAd.section == sec.path).limit(1))
    sec.empty_streak = 0 if items or not had else sec.empty_streak + 1
    await session.commit()
    unfinished = await match(session, sec, searches)
    sec.polls += 1
    return unfinished


async def tick(session) -> bool:
    """Один раздел, которому пора. True — что-то проверили."""
    rows = (await session.scalars(select(SsSearch).where(SsSearch.paused.is_(False)))).all()
    by_path: dict[str, list[SsSearch]] = {}
    for s in rows:
        for x in s.sections:
            by_path.setdefault(x["path"], []).append(s)
    if not by_path:
        return False
    sec = await session.scalar(select(SsSection).where(SsSection.path.in_(list(by_path)), SsSection.next_at <= now())
                               .order_by(SsSection.next_at).limit(1))
    if sec is None:
        return False
    path = sec.path
    try:
        unfinished = await poll(session, sec, by_path[path])
        sec.errors, sec.error, sec.checked_at = 0, "", now()
        pause = SOON if unfinished else EVERY + timedelta(seconds=random.randint(0, JITTER))
    except ss_parse.SsError as exc:
        await session.rollback()
        sec = await session.get(SsSection, path)
        sec.errors += 1
        sec.error = str(exc)[:500]
        # сайт просит притормозить — ждём дольше с каждой ошибкой, до 2 часов
        pause = min(EVERY * 2 ** min(sec.errors, 5), timedelta(hours=2))
        log.warning("Раздел %s: %s", path, exc)
    sec.next_at = now() + pause
    await session.commit()
    return True


async def cleanup(session) -> None:
    """Снятые объявления удаляем через 90 дней, кроме избранных и тех, где есть статус, заметка или напоминание."""
    favorite = select(SsHit.ad_id).where(or_(SsHit.favorite.is_(True), SsHit.stage != "", SsHit.note != "",
                                             SsHit.remind_at.is_not(None)))
    await session.execute(delete(SsAd).where(SsAd.active.is_(False), SsAd.last_seen_at < now() - KEEP_GONE,
                                             SsAd.id.not_in(favorite)))
    await session.commit()


# ------------------------------------------------------------------ подсказки

async def fitting(session, sections: list[dict], filters: dict) -> dict:
    """Сколько уже известных объявлений подходит и что ослабить, если не подходит ничего."""
    ads = (await session.scalars(select(SsAd).where(SsAd.section.in_([x["path"] for x in sections]),
                                                    SsAd.active.is_(True)))).all()
    bad = [(ad, ss_filters.failures(ad, filters)) for ad in ads]
    good = [ad for ad, f in bad if not f]
    hint = ""
    if not good and ads:
        only_price = sorted(ad.price for ad, f in bad if f == ["price"])
        if only_price:
            near = only_price[min(len(only_price), 3) - 1]
            hint = f"Если поднять цену до {ss_filters.money(near)}, подойдёт: {sum(p <= near for p in only_price)}"
        else:
            names = {"memory": "память", "year": "год", "mileage": "пробег", "fuel": "топливо", "gearbox": "коробку",
                     "city": "город", "distance": "расстояние", "words_not": "стоп-слова", "condition": "состояние",
                     "words_all": "обязательные слова", "words_any": "слова «любое из»"}
            single = [f[0] for _, f in bad if len(f) == 1 and f[0] in names]
            if single:
                best = max(set(single), key=single.count)
                hint = f"Если убрать {names[best]}, подойдёт: {single.count(best)}"
    return {"known": len(ads), "fits": len(good), "hint": hint,
            "cheapest": min((a.price for a in good if a.price is not None), default=None)}


async def peek(session, sections: list[dict]) -> None:
    """Для «сейчас подходит N» в форме нового поиска: первая страница разделов, которые ещё не смотрели."""
    for x in sections[:2]:
        if await session.scalar(select(SsAd.id).where(SsAd.section == x["path"]).limit(1)):
            continue
        items = ss_parse.parse_list(await ss_parse.fetch(ss_parse.list_url(x["path"])))
        try:
            await store(session, x["path"], items)
            await session.commit()
        except IntegrityError:  # тот же раздел только что записал обработчик
            await session.rollback()


async def price_history(session, ad_id: str) -> list[dict]:
    rows = (await session.scalars(select(SsPrice).where(SsPrice.ad_id == ad_id).order_by(SsPrice.at, SsPrice.id))).all()
    return [{"price": r.price, "at": r.at.isoformat()} for r in rows]
