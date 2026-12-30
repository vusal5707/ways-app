"""Монитор ss.lv: разбор страниц, фильтры, уведомления, управление из бота. Сеть и Telegram подменены."""
import asyncio
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app import bot, db, ss_bot, ss_filters, ss_monitor, ss_parse, telegram
from app.models import SsAd, SsHit, SsPrice, SsSearch, SsSection, User, now

IPHONE = "/ru/electronics/phones/mobile-phones/apple/iphone-14-pro/"
GOLF = "/ru/transport/cars/volkswagen/golf-4/"


def row(id_, text, cells, img="https://i.ss.lv/gallery/1/1/1.th2.jpg", slug=None):
    tds = "".join(f'<td class="msga2-o pp6" nowrap c=1>{c}</td>' for c in cells)
    href = f"/msg/ru/x/{slug or id_}.html"
    return (f'<tr id="tr_{id_}"><td class="msga2 pp0"><input type=checkbox id="c{id_}"></td>'
            f'<td class="msga2"><a href="{href}" id="im{id_}"><img src="{img}" class="isfoto foto_list" alt=""></a></td>'
            f'<td class="msg2"><div class="d1"><a id="dm_{id_}" class="am" href="{href}">{text}</a></div></td>{tds}</tr>')


def page(headers, rows, pages=1):
    head = "".join(f'<td class="msg_column_td"><noindex><a class="a18" href="/x">{h}</a></noindex></td>' for h in headers)
    nav = "".join(f'<a class="navi" href="/ru/x/sell/page{i}.html">{i}</a>' for i in range(2, pages + 1))
    return ('<html><body><table><tr id="head_line"><td class="msg_column" colspan=3>Объявления</td>' + head + "</tr>"
            + "".join(rows) + '<tr id="tr_bnr_712" style="display:none;"><td colspan=9>реклама</td></tr></table>'
            + nav + "</body></html>")


def phones(*items):
    return page(["Память", "Сост.", "Цена"], [row(i, t, [m, c, p]) for i, t, m, c, p in items])


def cars(*items):
    return page(["Год", "Объем", "Пробег", "Цена"], [row(i, t, rest) for i, t, *rest in items])


def detail(text="Отличный телефон", city="Рига", price="370 €", **options):
    opts = "".join(f'<tr><td class="ads_opt_name">{k}:</td><td class="ads_opt"><b>{v}</b></td></tr>'
                   for k, v in options.items())
    return f"""<html><body><div id="msg_div_msg">{text}, тел. 29123456 <br><table>{opts}</table>
      <table><tr><td class="ads_price_name">Цена:</td><td class="ads_price" id="tdo_8">{price}</td></tr></table></div>
      <div class="pic_dv_thumbnail"><a href="https://i.ss.lv/gallery/1/2/3/a.800.jpg"><img src="x"></a></div>
      <table><tr><td class="ads_contacts_name">Телефон:</td><td class="ads_contacts">(+371)29-12-**</td></tr>
      <tr><td class="ads_contacts_name">Место:</td><td class="ads_contacts">{city}</td></tr></table></body></html>"""


# ------------------------------------------------------------------ разбор

def test_parse_lists():
    ads = ss_parse.parse_list(cars(("101", "Продаю Golf, звоните 29 123 456", "2003", "1.9D", "250 тыс.", "1,200 €"),
                                   ("102", "В рассрочку", "2010", "1.4", "-", "95 €/мес."),
                                   ("103", "Меняю", "1999", "1.6 газ", "310 тыс.", "-")))
    a, b, c = ads
    assert (a.id, a.price, a.year, a.fuel, a.mileage) == ("101", 1200, 2003, "diesel", 250_000)
    assert "29 123 456" not in a.title and a.url == "https://www.ss.lv/msg/ru/x/101.html"
    assert (b.price, b.price_note, b.fuel, b.mileage) == (95, "monthly", "petrol", None)
    assert (c.price, c.price_note, c.fuel) == (None, "none", "gas")
    p = ss_parse.parse_list(phones(("1", "iPhone 14 Pro", "128 GB", "б/у", "370 €")))[0]
    assert (p.memory, p.condition, p.price) == (128, "б/у", 370) and p.image.startswith("https://i.ss.lv")
    assert ss_parse.parse_list("<html>пусто</html>") == []
    assert ss_parse.page_count(page([], [], 4)) == 4


def test_parse_detail_without_personal_data():
    d = ss_parse.parse_detail(detail(city="Юрмала, Дубулты", **{"Коробка передач": "Автомат", "Двигатель": "1.9 дизель"}))
    assert d.city == "Юрмала" and d.gearbox == "auto" and d.fuel == "diesel" and d.price == 370
    assert d.images == ["https://i.ss.lv/gallery/1/2/3/a.800.jpg"]
    assert "29123456" not in d.text and "Автомат" not in d.text and "Телефон" not in str(d.options)


def test_city_names():
    assert [ss_parse.clean_city(x) for x in ("Краславa и р-он", "Балви и р-он", "Юрмала, Дубулты", "Rīga")] == \
        ["Краслава", "Балвы", "Юрмала", "Rīga"]


def test_section_path():
    assert ss_parse.section_path("https://www.ss.com/lv/transport/cars/volkswagen/golf-4/sell/page2.html") == GOLF
    assert ss_parse.section_path("ss.lv/ru/electronics/phones/mobile-phones/apple/iphone-14-pro/") == IPHONE
    for bad in ("https://evil.example/ru/transport/cars/", "https://www.ss.lv/msg/ru/transport/cars/x.html",
                "https://www.ss.lv/ru/"):
        with pytest.raises(ValueError):
            ss_parse.section_path(bad)


# ------------------------------------------------------------------ фразы и фильтры

def test_parse_query():
    q = ss_filters.parse_query("айфон 14 про 128гб до 400 без царапин, трещин")
    assert (q.kind, q.brand, q.model) == ("phones", "apple", "iphone 14 pro")
    assert q.filters["price_max"] == 400 and q.filters["memory"] == [128]
    assert {"царапин", "трещин", "куплю"} <= set(q.filters["words_not"])
    assert ss_filters.parse_query("iPhone14 Pro 128 меньше 400€").filters["memory"] == [128]
    q = ss_filters.parse_query("гольф дизель не автомат от 2003 года пробег до 250 тыс км до 1000 в Риге")
    assert (q.kind, q.brand, q.model) == ("cars", "volkswagen", "golf")
    f = q.filters
    assert (f["price_max"], f["year_min"], f["mileage_max"], f["fuel"], f["gearbox"], f["city"]) == \
        (1000, 2003, 250_000, ["diesel"], ["manual"], ["Рига"])
    q = ss_filters.parse_query("audi a4 от 500 до 2000 евро")
    assert q.model == "audi a 4" and (q.filters["price_min"], q.filters["price_max"]) == (500, 2000)
    assert ss_filters.parse_query("привет").filters["price_max"] is None


def test_find_models():
    models = [{"slug": s, "name": n, "path": s} for s, n in (
        ("iphone-14", "iPhone 14"), ("iphone-14-pro", "iPhone 14 Pro"), ("iphone-14-pro-max", "iPhone 14 Pro Max"))]
    brand = {"slug": "apple", "name": "Apple"}
    found = ss_filters.find_models(ss_filters.parse_query("айфон 14 про до 400"), brand, models)
    assert [m["slug"] for m in found] == ["iphone-14-pro"]
    assert ss_filters.find_models(ss_filters.parse_query("айфон 13 про"), brand, models) == []
    cars_ = [{"slug": s, "name": n, "path": s} for s, n in (("golf-3", "Golf 3"), ("golf-4", "Golf 4"),
                                                            ("golf-plus", "Golf Plus"), ("polo", "Polo"))]
    vw = {"slug": "volkswagen", "name": "Volkswagen"}
    q = ss_filters.parse_query("гольф до 1000")
    assert [m["slug"] for m in ss_filters.find_models(q, vw, cars_)] == ["golf-3", "golf-4"]
    q = ss_filters.parse_query("гольф 4 до 1000")
    assert [m["slug"] for m in ss_filters.find_models(q, vw, cars_)] == ["golf-4"]


def test_real_site_names():
    """Названия и заголовки, как на живом ss.lv (30.12.2026)."""
    make = lambda names: [{"slug": n, "name": n, "path": n} for n in names]  # noqa: E731

    def find(text, slug, name, names):
        q = ss_filters.parse_query(text)
        return [m["name"] for m in ss_filters.find_models(q, {"slug": slug, "name": name}, make(names))], q
    vw = ["Volkswagen Passat (B5)", "Volkswagen Passat (B6)", "Volkswagen Passat Variant", "Volkswagen Golf 4"]
    assert find("пассат до 1000", "volkswagen", "Volkswagen", vw)[0] == vw[:2]
    assert find("пассат б5", "volkswagen", "Volkswagen", vw)[0] == vw[:1]
    bmw = ["BMW 3-я серия", "BMW 5-я серия", "BMW X3", "BMW X5"]
    found, q = find("бмв 320 дизель до 3000", "bmw", "BMW", bmw)
    assert found == bmw[:1] and q.filters["model"] == "320"
    assert ss_filters.failures(ad(model="318", title="BMW", price=100, fuel="diesel"), q.filters) == ["model"]
    assert ss_filters.failures(ad(model="320", title="BMW", price=100, fuel="diesel"), q.filters) == []
    assert find("bmw 5 серия", "bmw", "BMW", bmw)[0] == bmw[1:2] and find("bmw x5", "bmw", "BMW", bmw)[0] == bmw[3:]
    mb = ["Mercedes C-класс", "Mercedes E-класс"]
    found, q = find("mercedes e220 до 5000", "mercedes", "Mercedes", mb)
    assert found == mb[1:] and ss_filters.failures(ad(model="E200", title="E200"), q.filters) == ["model"]
    assert ss_filters.failures(ad(model="E220", title=""), q.filters) == []
    sams = ["Samsung Galaxy A54 5G", "Samsung Galaxy S25", "Samsung Galaxy S25+", "Samsung Galaxy S25 Ultra"]
    for text, name in (("самсунг s25 до 500", sams[1]), ("samsung s25+ до 500", sams[2]), ("samsung a54", sams[0]),
                       ("samsung galaxy s25 ultra", sams[3])):
        assert find(text, "samsung", "Samsung", sams)[0] == [name], text
    assert ss_filters.section_name({"name": "Apple"}, {"name": "Apple iPhone 11"}) == "Apple iPhone 11"
    assert ss_parse.section_path("https://www.ss.lv/ru/electronics/phones/mobile-phones/samsung/galaxy-s25%2b/").endswith("s25%2b/")
    a = ss_parse.parse_list(page(["Обьём, Gb", "Состояние", "Цена"], [row("1", "Labs telefons", ["128", "б/у", "320 €"])]))[0]
    assert a.memory == 128 and not a.engine


def ad(**kw):
    base = dict(id="1", model="", title="", text="", price=300, price_note="", memory=None, condition="", year=None,
                mileage=None, fuel="", gearbox="", city="", detailed_at=now())
    return SimpleNamespace(**base | kw)


def test_failures():
    f = ss_filters.clean({"price_max": 400, "price_by_memory": {"128": 350}, "memory": [128, 256],
                          "words_not": ["на запчасти", "куплю"], "near_city": "Рига", "near_km": 50})
    assert ss_filters.failures(ad(price=390, memory=256), f) == []
    assert ss_filters.failures(ad(price=390, memory=128), f) == ["price"]
    assert ss_filters.failures(ad(memory=512), f) == ["memory"]
    assert ss_filters.failures(ad(text="Продам на запчасть"), f) == ["words_not"]
    assert ss_filters.failures(ad(price=20, price_note="monthly"), f) == ["monthly"]
    assert ss_filters.failures(ad(city="Юрмала"), f) == [] and ss_filters.failures(ad(city="Лиепая"), f) == ["distance"]
    assert ss_filters.unknown(ad(price=None), f) == ["цена", "память", "город"]
    m = ss_filters.clean({"model": "айфон 14 про"})
    assert ss_filters.failures(ad(model="iPhone 14 Pro"), m) == []
    assert ss_filters.failures(ad(model="iPhone 14 Pro Max"), m) == ["model"]
    assert ss_filters.failures(ad(title="Айфон 14 про макс, 256"), m) == ["model"]
    assert ss_filters.failures(ad(title="Продам 14pro iPhone, как новый"), m) == []
    need = ss_filters.clean({"words_any": ["чек", "гарантия"], "words_all": ["зарядка"]})
    assert ss_filters.failures(ad(text="есть чек и зарядка"), need) == []
    assert ss_filters.failures(ad(text="есть чек"), need) == ["words_all"]


# ------------------------------------------------------------------ проход целиком

@pytest.fixture
def site(monkeypatch):
    """Подменный ss.lv: адрес → страница или исключение."""
    pages: dict = {}
    calls: list[str] = []

    async def fetch(url):
        calls.append(url)
        path = url.removeprefix(ss_parse.BASE)
        value = pages.get(path, detail(price="") if path.startswith("/msg/") else ss_parse.Gone("нет", 404))
        if isinstance(value, Exception):
            raise value
        return value
    monkeypatch.setattr(ss_parse, "fetch", fetch)
    return SimpleNamespace(pages=pages, calls=calls)


@pytest.fixture
def tg(monkeypatch):
    sent: list[dict] = []

    async def call(token, method, data=None, files=None, timeout=30):
        sent.append({"method": method, **(data or {})})
        return {"message_id": len(sent)}
    monkeypatch.setattr(telegram, "call", call)
    return sent


async def setup_user(quiet=False):
    async with db.SessionLocal() as session:
        user = await session.get(User, 1)
        user.prefs = dict(user.prefs or {}) | {"telegram": {"chat_id": "555"}, "ss": {"quiet_on": quiet}}
        await session.commit()


async def add_search(path=IPHONE, name="iPhone 14 Pro", **kw):
    async with db.SessionLocal() as session:
        s = await ss_monitor.create_search(session, 1, name=name, sections=[{"path": path, "name": name}],
                                           filters=kw.pop("filters", {"price_max": 400}), **kw)
        return s.id


async def step():
    """Проверить раздел и разослать уведомления, не дожидаясь расписания."""
    async with db.SessionLocal() as session:
        for sec in (await session.scalars(select(SsSection))).all():
            sec.next_at = now() - timedelta(seconds=1)
        await session.commit()
        while await ss_monitor.tick(session):
            pass
        await ss_bot.deliver_all(session, "t")


BASE_ADS = (("1", "iPhone 14 Pro чёрный", "128 GB", "б/у", "390 €"), ("2", "iPhone 14 Pro", "256 GB", "б/у", "450 €"))


async def test_new_drop_and_no_repeats(app_client, site, tg):
    await setup_user()
    await add_search()
    list_url = IPHONE + "sell/"
    site.pages[list_url] = phones(*BASE_ADS)
    await step()
    # первая проверка: одна сводка, старое не рассылается, объявления по одному не открываются
    assert len(tg) == 1 and "Сейчас подходит объявлений: 1" in tg[0]["text"] and site.calls == [ss_parse.BASE + x for x in (list_url, "/msg/ru/x/1.html")]
    tg.clear()
    # новое объявление с фото
    site.pages[list_url] = phones(("3", "iPhone 14 Pro", "128 GB", "б/у", "370 €"), *BASE_ADS)
    site.pages["/msg/ru/x/3.html"] = detail()
    await step()
    assert [m["method"] for m in tg] == ["sendPhoto"]
    assert "370 €" in tg[0]["caption"] and "Рига" in tg[0]["caption"] and "29123456" not in tg[0]["caption"]
    tg.clear()
    await step()
    assert tg == []
    # старое подешевело и теперь подходит; уже показанное тоже подешевело
    site.pages[list_url] = phones(("3", "iPhone 14 Pro", "128 GB", "б/у", "350 €"), BASE_ADS[0],
                                  ("2", "iPhone 14 Pro", "256 GB", "б/у", "395 €"))
    site.pages["/msg/ru/x/2.html"] = detail(price="395 €")
    await step()
    captions = sorted(m["caption"] for m in tg)
    assert len(captions) == 2 and all("Подешевело" in c for c in captions)
    assert any("395 €" in c and "450 €" in c and "−55 €" in c for c in captions)
    tg.clear()
    # цена скачет вверх и обратно — это не снижение
    for price in ("380 €", "350 €"):
        site.pages[list_url] = phones(("3", "iPhone 14 Pro", "128 GB", "б/у", price), BASE_ADS[0])
        await step()
    assert tg == []
    async with db.SessionLocal() as session:
        prices = (await session.scalars(select(SsPrice.price).where(SsPrice.ad_id == "3").order_by(SsPrice.id))).all()
        assert prices == [370, 350, 380, 350]


async def test_first_summary_checks_cheapest(app_client, site, tg):
    await setup_user()
    await add_search(filters={"price_max": 400, "words_not": ["на запчасти"]})
    site.pages[IPHONE + "sell/"] = phones(("9", "iPhone 14 Pro", "128 GB", "б/у", "99 €"), *BASE_ADS)
    site.pages["/msg/ru/x/9.html"] = detail(text="Экран разбит, отдам на запчасти")
    site.pages["/msg/ru/x/1.html"] = detail()
    await step()
    assert len(tg) == 1 and "подходит объявлений: 1" in tg[0]["text"] and "99 €" not in tg[0]["text"]


async def test_stop_words_in_full_text_and_reposts(app_client, site, tg):
    await setup_user()
    await add_search(filters={"price_max": 400, "words_not": ["на запчасти"]})
    long = "Продаю iPhone 14 Pro в отличном состоянии, полный комплект, без торга"
    url = IPHONE + "sell/"
    site.pages[url] = phones(("1", long, "128 GB", "б/у", "390 €"))
    await step()
    tg.clear()
    site.pages[url] = phones(("1", long, "128 GB", "б/у", "390 €"), ("5", "iPhone", "128 GB", "б/у", "200 €"),
                             ("6", long, "128 GB", "б/у", "390 €"))
    site.pages["/msg/ru/x/5.html"] = detail(text="Продаётся на запчасти")
    site.pages["/msg/ru/x/6.html"] = detail(text=long)
    await step()
    assert tg == []  # 5 — на запчасти, 6 — перезалив по той же цене
    site.pages[url] = phones(("7", long, "128 GB", "б/у", "340 €"))
    site.pages["/msg/ru/x/7.html"] = detail(text=long)
    await step()
    assert len(tg) == 1 and "Подешевело" in tg[0]["caption"]


async def test_quiet_hours_urgent_and_digest(app_client, site, tg, monkeypatch):
    await setup_user()
    sid = await add_search(urgent_below=250)
    url = IPHONE + "sell/"
    site.pages[url] = phones(BASE_ADS[1])
    await step()
    tg.clear()
    quiet = {"on": True}
    monkeypatch.setattr(ss_bot, "is_quiet", lambda user, at=None: quiet["on"])
    site.pages[url] = phones(("3", "iPhone", "128 GB", "б/у", "370 €"), ("4", "iPhone", "128 GB", "б/у", "240 €"))
    site.pages["/msg/ru/x/3.html"] = site.pages["/msg/ru/x/4.html"] = detail()
    await step()
    assert len(tg) == 1 and "240 €" in tg[0]["caption"]
    quiet["on"] = False
    await step()
    assert len(tg) == 2 and "370 €" in tg[1]["caption"]
    # раз в час — одним списком
    async with db.SessionLocal() as session:
        s = await session.get(SsSearch, sid)
        s.mode, s.digest_at, s.urgent_below = "hourly", now(), None
        await session.commit()
    site.pages[url] = phones(("8", "iPhone", "128 GB", "б/у", "360 €"))
    site.pages["/msg/ru/x/8.html"] = detail()
    await step()
    assert len(tg) == 2
    async with db.SessionLocal() as session:
        (await session.get(SsSearch, sid)).digest_at = now() - timedelta(hours=2)
        await session.commit()
    await step()
    assert len(tg) == 3 and "360 €" in tg[2]["text"]


def test_quiet_and_digest_time():
    user = SimpleNamespace(prefs={"ss": {"quiet_on": True, "quiet_from": "23:00", "quiet_to": "08:00"},
                                  "publish": {"timezone": "Europe/Riga"}})
    at = lambda h, m=0: datetime(2026, 12, 30, h, m, tzinfo=UTC)  # noqa: E731  Рига = UTC+2
    assert ss_bot.is_quiet(user, at(21, 30)) and ss_bot.is_quiet(user, at(5)) and not ss_bot.is_quiet(user, at(6, 1))
    s = SimpleNamespace(mode="daily", digest_at=at(17) - timedelta(days=1), created_at=at(1) - timedelta(days=9))
    old = at(10)
    assert not ss_bot.digest_due(user, s, old, at(16, 59)) and ss_bot.digest_due(user, s, old, at(17, 1))
    # давно ничего не было, находка утром ждёт вечера; найденное до сводки в тихие часы уходит утром
    s.digest_at = None
    assert not ss_bot.digest_due(user, s, at(8), at(8, 5)) and ss_bot.digest_due(user, s, at(8), at(17, 1))
    assert ss_bot.digest_due(user, s, at(16) - timedelta(days=1), at(6, 5))


async def test_errors_back_off_and_alert(app_client, site, tg):
    await setup_user()
    await add_search()
    site.pages[IPHONE + "sell/"] = ss_parse.SsError("ss.lv ответил ошибкой 403", 403)
    for _ in range(4):
        await step()
    assert len(tg) == 1 and "403" in tg[0]["text"]  # одно предупреждение, не четыре
    async with db.SessionLocal() as session:
        sec = await session.get(SsSection, IPHONE)
        assert sec.errors == 4 and sec.next_at > now() + timedelta(minutes=30)


async def test_empty_page_does_not_wipe(app_client, site, tg):
    await setup_user()
    await add_search()
    site.pages[IPHONE + "sell/"] = phones(*BASE_ADS)
    await step()
    tg.clear()
    site.pages[IPHONE + "sell/"] = "<html>новая вёрстка</html>"
    for _ in range(3):
        await step()
    assert len(tg) == 1 and "сменил вёрстку" in tg[0]["text"]
    async with db.SessionLocal() as session:
        assert all(a.active for a in (await session.scalars(select(SsAd))).all())


async def test_suspicious_price(app_client, site, tg):
    await setup_user()
    await add_search(filters={"price_max": 1000})
    site.pages[IPHONE + "sell/"] = phones(*[(str(i), f"iPhone {i}", "128 GB", "б/у", f"{380 + i} €") for i in range(10, 16)])
    await step()
    tg.clear()
    site.pages[IPHONE + "sell/"] = phones(("99", "iPhone", "128 GB", "б/у", "100 €"),
                                          *[(str(i), f"iPhone {i}", "128 GB", "б/у", f"{380 + i} €") for i in range(10, 16)])
    site.pages["/msg/ru/x/99.html"] = detail(price="100 €")
    await step()
    assert len(tg) == 1 and "Подозрительно дёшево" in tg[0]["caption"]


# ------------------------------------------------------------------ управление из бота

def link(path, name):
    return f'<a class="a_category" href="{path}">{name}</a>'


async def say(text, chat=555):
    await bot.handle_update("t", {"message": {"chat": {"id": chat, "type": "private"}, "text": text}})


async def press(data, chat=555, **message):
    await bot.handle_update("t", {"callback_query": {"id": "1", "data": data,
                                                     "message": {"message_id": 7, "chat": {"id": chat}, **message}}})


async def test_create_from_text_and_manage(app_client, site, tg):
    await setup_user()
    apple = ss_parse.PHONES + "apple/"
    site.pages[ss_parse.PHONES] = link(apple, "Apple") + link(ss_parse.PHONES + "samsung/", "Samsung")
    site.pages[apple] = link(IPHONE, "iPhone 14 Pro") + link(apple + "iphone-14-pro-max/", "iPhone 14 Pro Max") \
        + link(apple + "sell/", "Продажа")
    await say("айфон 14 про до 400")
    assert "Создать поиск" in tg[-1]["text"] and "iPhone 14 Pro" in tg[-1]["text"] and "до 400 €" in tg[-1]["text"]
    await press("ss:new:0")
    async with db.SessionLocal() as session:
        s = (await session.scalars(select(SsSearch))).one()
        assert s.sections == [{"path": IPHONE, "name": "Apple iPhone 14 Pro"}] and s.filters["price_max"] == 400
        sid = s.id
    site.pages[IPHONE + "sell/"] = phones(*BASE_ADS)
    await step()
    await press(f"ss:price:{sid}")
    await say("128: 380, 256: 460")
    async with db.SessionLocal() as session:
        s = await session.get(SsSearch, sid)
        assert s.filters["price_by_memory"] == {"128": 380, "256": 460} and s.baseline == [IPHONE]
    await step()
    async with db.SessionLocal() as session:
        assert [h.ad_id for h in (await session.scalars(select(SsHit))).all()] == ["2"]
        hit = (await session.scalars(select(SsHit))).one()
    await press(f"ss:fav:{hit.id}", photo=[{}])
    await say("/fav")
    assert "450 €" in tg[-1]["text"]
    await press(f"ss:stop:{sid}")
    await say("битый, чехол")
    await press(f"ss:mode:{sid}")
    await press(f"ss:pause:{sid}")
    async with db.SessionLocal() as session:
        s = await session.get(SsSearch, sid)
        assert s.filters["words_not"] == ["битый", "чехол"] and s.mode == "hourly" and s.paused
    # чужой чат ничего не может
    await press(f"ss:del2:{sid}", chat=666)
    async with db.SessionLocal() as session:
        assert await session.get(SsSearch, sid) is not None
    await press(f"ss:del2:{sid}")
    async with db.SessionLocal() as session:
        assert (await session.scalars(select(SsHit))).all() == []


async def test_link_and_unknown_text(app_client, site, tg):
    await setup_user()
    await say("https://www.ss.lv/lv/transport/cars/volkswagen/golf-4/sell/ до 1000 дизель")
    assert "Создать поиск" in tg[-1]["text"] and "до 1 000 €" in tg[-1]["text"] and "дизель" in tg[-1]["text"]
    await press("ss:new:0")
    async with db.SessionLocal() as session:
        s = (await session.scalars(select(SsSearch))).one()
        assert s.kind == "cars" and s.sections[0]["path"] == GOLF and s.filters["model"] == ""
    await say("спасибо")
    assert "/ss" in tg[-1]["text"]


async def test_hint_when_nothing_fits(app_client, site, tg):
    await setup_user()
    await add_search(filters={"price_max": 300})
    site.pages[IPHONE + "sell/"] = phones(*BASE_ADS)
    await step()
    assert "ничего не подходит" in tg[0]["text"] and "Если поднять цену до 450 €" in tg[0]["text"]


# ------------------------------------------------------------------ мини-приложение

def init_data(token, user_id, age=0):
    import hashlib
    import hmac
    import json
    import time
    from urllib.parse import urlencode
    fields = {"auth_date": str(int(time.time()) - age), "query_id": "q", "user": json.dumps({"id": user_id})}
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    return urlencode(fields | {"hash": hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})


async def test_mini_app_auth(app_client):
    from app.store import set_key
    async with db.SessionLocal() as session:
        await set_key(session, "telegram", "1:tok")
    await setup_user()

    async def status(data):
        return (await app_client.get("/api/ss/state", headers={"X-Telegram-Init-Data": data} if data else {})).status_code
    assert await status("") == 401
    assert await status(init_data("1:tok", 555)) == 200
    assert await status(init_data("1:tok", 556)) == 401  # не привязан
    assert await status(init_data("2:other", 555)) == 401  # чужая подпись
    assert await status(init_data("1:tok", 555, age=90_000)) == 401  # устарело
    # подпись мини-приложения не открывает остальной сайт
    resp = await app_client.get("/api/dashboard", headers={"X-Telegram-Init-Data": init_data("1:tok", 555)})
    assert resp.status_code == 401


async def test_mini_app_flow(owner_client, site, tg):
    await setup_user()
    c, url = owner_client, IPHONE + "sell/"
    site.pages[url] = phones(*BASE_ADS)
    d = (await c.post("/api/ss/draft", json={"text": "https://www.ss.lv" + IPHONE + " до 400"})).json()
    assert d["kind"] == "phones" and d["filters"]["price_max"] == 400
    p = (await c.post("/api/ss/preview", json={"sections": d["sections"], "filters": d["filters"]})).json()
    assert p["known"] == 2 and p["fits"] == 1
    sid = (await c.post("/api/ss/searches", json={k: d[k] for k in ("name", "sections", "filters")})).json()["id"]
    assert (await c.post("/api/ss/searches", json={"sections": [{"path": "https://evil.example/a/b"}]})).status_code == 400
    await step()
    site.pages[url] = phones(("3", "iPhone", "128 GB", "б/у", "370 €"), *BASE_ADS)
    site.pages["/msg/ru/x/3.html"] = site.pages["/msg/ru/x/1.html"] = detail()
    await step()
    s = (await c.get("/api/ss/state")).json()["searches"][0]
    assert (s["total"], s["new"], s["drop"], s["ready"]) == (2, 1, 0, True) and s["checked_at"]
    items = (await c.get("/api/ss/hits")).json()["items"]
    assert [i["price"] for i in items] == [370, 390] and [i["new"] for i in items] == [True, False]
    hid = items[0]["id"]
    full = (await c.get(f"/api/ss/hits/{hid}")).json()
    assert full["city"] == "Рига" and full["history"][0]["price"] == 370 and not full["new"]
    past = (now() - timedelta(hours=1)).isoformat()
    assert (await c.patch(f"/api/ss/hits/{hid}", json={"remind_at": past})).status_code == 400
    soon = (now() + timedelta(hours=1)).isoformat()
    full = (await c.patch(f"/api/ss/hits/{hid}", json={
        "stage": "agreed", "note": "Встреча у ТЦ", "remind_at": soon, "costs": {"buy": 370, "sell": 450},
        "checklist": ["Face ID или отпечаток", "выдумка"]})).json()
    assert full["stage"] == "agreed" and full["checklist"] == ["Face ID или отпечаток"] and full["costs"]["sell"] == 450
    assert len((await c.get("/api/ss/hits?view=fav")).json()["items"]) == 1
    cmp_ = (await c.get(f"/api/ss/compare?ids={hid},{items[1]['id']}")).json()
    assert [x["price"] for x in cmp_] == [370, 390]
    assert (await c.get(f"/api/ss/compare?ids={hid}")).status_code == 400
    tg.clear()
    async with db.SessionLocal() as session:
        (await session.get(SsHit, hid)).remind_at = now() - timedelta(seconds=5)
        await session.commit()
    await step()
    await step()
    assert len(tg) == 1 and "Напоминание" in tg[0]["text"] and "Встреча у ТЦ" in tg[0]["text"]
    # смена условий не стирает начатую покупку
    await c.patch(f"/api/ss/searches/{sid}", json={"filters": {"price_max": 100}})
    assert [i["id"] for i in (await c.get("/api/ss/hits")).json()["items"]] == [hid]
    # одно объявление в двух поисках: скрывается и возвращается в обоих
    async with db.SessionLocal() as session:
        ad_id = (await session.get(SsHit, hid)).ad_id
        other = await ss_monitor.create_search(session, 1, name="Второй", sections=d["sections"], filters={})
        session.add(SsHit(search_id=other.id, ad_id=ad_id, kind="new", status="silent", favorite=False, hidden=False, seen=True))
        await session.commit()
    for hidden in (True, False, True):
        await c.patch(f"/api/ss/hits/{hid}", json={"hidden": hidden})
        async with db.SessionLocal() as session:
            assert set((await session.scalars(select(SsHit.hidden).where(SsHit.ad_id == ad_id))).all()) == {hidden}
    assert (await c.get("/api/ss/hits")).json()["items"] == []
    conf = {"quiet_on": True, "quiet_from": "22", "quiet_to": "7:30", "digest_at": "20:00"}
    assert (await c.put("/api/ss/settings", json=conf)).json()["quiet_to"] == "07:30"
    assert (await c.put("/api/ss/settings", json=conf | {"digest_at": "25:00"})).status_code == 400
    assert (await c.post(f"/api/ss/searches/{sid}/copy")).status_code == 200
    assert (await c.delete(f"/api/ss/searches/{sid}")).status_code == 200


async def test_other_user_sees_nothing(owner_client, site, tg):
    await setup_user()
    sid = await add_search()
    site.pages[IPHONE + "sell/"] = phones(*BASE_ADS)
    await step()
    async with db.SessionLocal() as session:
        other = User(email="b@example.com", password_hash="x", role="user", prefs={})
        session.add(other)
        await session.flush()
        (await session.get(SsSearch, sid)).user_id = other.id
        hid = await session.scalar(select(SsHit.id))
        await session.commit()
    c = owner_client
    assert (await c.get("/api/ss/hits")).json()["items"] == []
    for resp in (await c.get(f"/api/ss/hits/{hid}"), await c.patch(f"/api/ss/hits/{hid}", json={"favorite": True}),
                 await c.patch(f"/api/ss/searches/{sid}", json={"paused": True}), await c.delete(f"/api/ss/searches/{sid}")):
        assert resp.status_code == 404


# ------------------------------------------------------------------ ИИ

ANALYSIS = {"summary": "Рабочий телефон, можно ехать.", "translation": "Продаю телефон", "pros": ["чек есть"],
            "cons": ["аккумулятор 79% <b>"], "risks": ["iCloud"], "photos": "скол на углу", "questions": ["Менялся ли экран?"],
            "offer": 340, "message_lv": "Labdien!", "message_ru": "Здравствуйте!"}
JPEG = b"\xff\xd8\xff" + b"0" * 20


@pytest.fixture
def ai(monkeypatch):
    from app import llm, ss_ai
    box = SimpleNamespace(calls=[], search={"search": False}, analysis=ANALYSIS, on=True)

    async def ask(session, task, system, prompt, user_id=None, images=None):
        box.calls.append((task, prompt, images))
        answer = box.search if system == ss_ai.SEARCH_SYSTEM else box.analysis
        if isinstance(answer, Exception):
            raise answer
        return llm.LLMResult(text="Вот:\n" + (answer if isinstance(answer, str) else json.dumps(answer)), provider="x", model="x")

    async def available(session):
        return box.on

    async def photos(urls):
        return [JPEG]
    monkeypatch.setattr(llm, "ask", ask)
    monkeypatch.setattr(ss_ai, "available", available)
    monkeypatch.setattr(ss_ai, "photos", photos)
    return box


async def settle():
    while ss_bot._tasks:
        await asyncio.gather(*ss_bot._tasks)


def catalogs(site):
    link = lambda path, name: f'<a class="a_category" id="x" href="{path}">{name}</a>'  # noqa: E731
    root = "/ru/electronics/phones/mobile-phones/"
    site.pages[root] = "<html><body>" + link(root + "apple/", "Apple") + "</body></html>"
    site.pages[root + "apple/"] = "<html><body>" + link(IPHONE, "iPhone 14 Pro") + "</body></html>"


async def say(text):
    await bot.handle_update("t", {"message": {"chat": {"id": 555, "type": "private"}, "text": text}})
    await settle()


async def test_ai_search_from_free_text(owner_client, site, tg, ai):
    from app import llm
    await setup_user()
    catalogs(site)
    phrase = "хочу подарить сыну четырнадцатый айфон прошку, бюджет четыреста"
    ai.search = {"search": True, "kind": "phones", "brand": "apple", "model": "iPhone 14 Pro",
                 "filters": {"price_max": 400, "memory": [128], "лишнее": 1}}
    await say(phrase)
    assert "Создать поиск" in tg[-1]["text"] and "iPhone 14 Pro" in tg[-1]["text"] and "до 400 €" in tg[-1]["text"]
    d = (await owner_client.post("/api/ss/draft", json={"text": phrase})).json()
    assert d["sections"][0]["path"] == IPHONE and d["filters"]["memory"] == [128] and "куплю" in d["filters"]["words_not"]
    # понятную фразу разбираем сами, без ИИ
    ai.calls.clear()
    await say("айфон 14 про до 300")
    assert ai.calls == [] and "до 300 €" in tg[-1]["text"]
    for answer in ({"search": False}, llm.LLMError("нет денег"), "не json", {"search": True, "model": "x", "filters": {"memory": 5}},
                   {"search": True, "kind": [], "model": "x"}):
        ai.search = answer
        tg.clear()
        await say("расскажи анекдот про кота")
        assert len(tg) == 1 and "Создать поиск" not in tg[0]["text"]
    ai.on = False
    ai.calls.clear()
    await say("расскажи анекдот про кота")
    assert ai.calls == [] and "Команды" in tg[-1]["text"]


async def test_voice_search(app_client, site, tg, ai, monkeypatch):
    from app import transcribe
    from app.models import SpendEntry
    from app.store import set_key
    await setup_user()
    catalogs(site)
    voice = {"message": {"chat": {"id": 555, "type": "private"}, "voice": {"file_id": "f", "duration": 6}}}
    await bot.handle_update("t", voice)
    assert "нужен ключ OpenAI" in tg[-1]["text"]
    async with db.SessionLocal() as session:
        await set_key(session, "openai", "sk")

    async def download(token, file_id, dest, limit=0):
        dest.write_bytes(b"ogg")

    async def transcribe_file(key, path, language=None):
        assert path.read_bytes() == b"ogg"
        return {"segments": [{"text": "Айфон 14 про"}, {"text": "до 400."}], "words": [], "language": "ru"}
    monkeypatch.setattr(telegram, "download", download)
    monkeypatch.setattr(transcribe, "transcribe_file", transcribe_file)
    await bot.handle_update("t", voice)
    await settle()
    assert "🎙" in tg[-2]["text"] and "Создать поиск" in tg[-1]["text"] and "до 400 €" in tg[-1]["text"]
    async with db.SessionLocal() as session:
        assert (await session.scalar(select(SpendEntry.amount).where(SpendEntry.service == "openai"))) > 0


async def test_ai_analysis(owner_client, site, tg, ai):
    from app import llm
    await setup_user()
    await add_search()
    url = IPHONE + "sell/"
    site.pages[url] = phones()
    await step()
    site.pages[url] = phones(("3", "iPhone", "128 GB", "б/у", "370 €"))
    site.pages["/msg/ru/x/3.html"] = detail(text="Pārdodu telefonu")
    tg.clear()
    await step()
    buttons = [b for r in tg[-1]["reply_markup"]["inline_keyboard"] for b in r]
    press = next(b["callback_data"] for b in buttons if b.get("callback_data", "").startswith("ss:ai:"))
    assert not any("csdd" in b.get("url", "") for b in buttons)
    hid = int(press.split(":")[2])

    async def push():
        tg.clear()
        await bot.handle_update("t", {"callback_query": {"id": "1", "data": press, "message": {"message_id": 1, "chat": {"id": 555}}}})
        await settle()
        return [m["text"] for m in tg if m["method"] == "sendMessage"]
    ai.analysis = llm.LLMError("нет связи")
    assert (await push()) == ["Не получилось: нет связи"]
    ai.analysis = ANALYSIS
    texts = await push()
    assert len(texts) == 2 and "79% &lt;b&gt;" in texts[0] and "340 €" in texts[1] and "Labdien!" in texts[1]
    task, prompt, images = ai.calls[-1]
    assert task == "ss" and images == [JPEG] and "Pārdodu telefonu" in prompt and "29123456" not in prompt
    # повторно не платим, пока цена та же
    n = len(ai.calls)
    full = (await owner_client.post(f"/api/ss/hits/{hid}/ai", json={})).json()
    assert full["ai"]["offer"] == 340 and len(ai.calls) == n
    ai.analysis = ANALYSIS | {"offer": 9000}
    full = (await owner_client.post(f"/api/ss/hits/{hid}/ai", json={"refresh": True})).json()
    assert full["ai"]["offer"] is None and len(ai.calls) == n + 1
    ai.analysis = {"summary": ""}
    assert (await owner_client.post(f"/api/ss/hits/{hid}/ai", json={"refresh": True})).status_code == 502
    assert (await owner_client.get(f"/api/ss/hits/{hid}")).json()["ai"]["summary"]


def test_card_buttons_for_cars():
    car, hit = SimpleNamespace(section=GOLF, url="u"), SimpleNamespace(id=1, favorite=False)
    flat = str(ss_bot.card_buttons(car, hit))
    assert "e.csdd.lv" in flat and "ss:ai" not in flat


async def test_llm_images(monkeypatch):
    """Фото уходят каждому провайдеру в его формате; без фото запрос остаётся прежним."""
    from app import llm, ss_ai
    seen = {}

    class Fake:
        def __init__(self, **kw):
            self.beta = self.messages = self.chat = self.completions = self

        async def create(self, **kw):
            seen.update(kw)
            return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text="ок")],
                                   choices=[SimpleNamespace(message=SimpleNamespace(content="ок"))])
    monkeypatch.setattr(llm.anthropic, "AsyncAnthropic", Fake)
    monkeypatch.setattr(llm.openai, "AsyncOpenAI", Fake)
    assert await llm._anthropic("k", "m", "s", "p", [JPEG]) == "ок"
    img, text = seen["messages"][0]["content"]
    assert img["source"]["media_type"] == "image/jpeg" and text["text"] == "p"
    await llm._anthropic("k", "m", "s", "p")
    assert seen["messages"][0]["content"] == "p"
    await llm._openai("k", "m", "s", "p", [JPEG])
    assert seen["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")

    async def generate(**kw):
        seen.update(kw)
        return SimpleNamespace(text="ок")
    models = SimpleNamespace(generate_content=generate)
    monkeypatch.setattr(llm.genai, "Client", lambda **kw: SimpleNamespace(aio=SimpleNamespace(models=models)))
    assert await llm._gemini("k", "m", "s", "p", [JPEG]) == "ок"
    part, text = seen["contents"]
    assert part.inline_data.data == JPEG and part.inline_data.mime_type == "image/jpeg" and text == "p"
    await llm._gemini("k", "m", "s", "p")
    assert seen["contents"] == "p"
    assert llm.image_type(b"<html>") == ""
    assert ss_ai._photo_url("https://i.ss.lv/a.jpg") and not ss_ai._photo_url("https://evil.example/a.jpg")
    assert not ss_ai._photo_url("https://evilss.lv/a.jpg") and not ss_ai._photo_url("http://i.ss.lv/a.jpg")


async def test_first_check_reads_text_for_required_words(app_client, site, tg, monkeypatch):
    """Обязательные слова видны только в полном тексте: до сводки открываем все подходящие, хоть и в несколько проходов."""
    monkeypatch.setattr(ss_monitor, "MAX_DETAILS", 2)
    await setup_user()
    await add_search(filters={"price_max": 400, "words_all": ["чек"]})
    ids = [str(i) for i in range(20, 30)]
    site.pages[IPHONE + "sell/"] = phones(*[(i, "iPhone 14 Pro", "128 GB", "б/у", f"3{i} €") for i in ids])
    for i in ids:
        site.pages[f"/msg/ru/x/{i}.html"] = detail(text="Есть чек" if i in ("20", "29") else "Без документов")
    await step()
    assert tg == []
    async with db.SessionLocal() as session:
        assert (await session.scalar(select(SsSection.next_at))) < now() + timedelta(minutes=2)
    for _ in range(3):
        await step()
    assert len(tg) == 1 and "подходит объявлений: 2" in tg[0]["text"]


async def test_cleanup_keeps_reminders(app_client, site, tg):
    await setup_user()
    sid = await add_search()
    old = now() - timedelta(days=200)
    async with db.SessionLocal() as session:
        for i, at in (("50", None), ("51", now() + timedelta(days=1))):
            session.add(SsAd(id=i, section=IPHONE, url="u", title="t", text="", images=[], options={}, model="", price=1,
                             first_seen_at=old, last_seen_at=old, active=False))
            await session.flush()
            session.add(SsHit(search_id=sid, ad_id=i, kind="new", status="sent", favorite=False, hidden=False, seen=True, remind_at=at))
        await session.commit()
        await ss_monitor.cleanup(session)
        assert (await session.scalars(select(SsAd.id))).all() == ["51"]


async def test_bot_answers(app_client, site, tg):
    from app.store import get_setting, put_setting
    await setup_user()
    sid = await add_search(urgent_below=250)
    async with db.SessionLocal() as session:
        await put_setting(session, "tg_edit", {"555": "7"})
        await ss_bot.set_wait(session, "555", {"do": "urgent", "id": sid})
        assert await get_setting(session, "tg_edit") == {}  # важен последний вопрос
    await say("не знаю")
    assert "Пришлите число или 0" in tg[-1]["text"]
    async with db.SessionLocal() as session:
        await put_setting(session, "tg_edit", {"555": "7"})
    await say("/cancel")
    async with db.SessionLocal() as session:
        assert (await session.get(SsSearch, sid)).urgent_below == 250
        assert await get_setting(session, "tg_edit") == {} and not await ss_bot.get_wait(session, "555")


def test_engine_letter_and_mileage():
    def query(text, slug, name):
        q = ss_filters.parse_query(text)
        assert ss_filters.find_models(q, {"slug": slug, "name": name}, [{"slug": "x", "path": "x", "name": n} for n in
                                      ("BMW 3-я серия", "Mercedes E-класс")])
        return q.filters
    assert query("bmw 320d", "bmw", "BMW")["fuel"] == ["diesel"] and query("bmw 320i", "bmw", "BMW")["fuel"] == ["petrol"]
    assert query("mercedes e220 cdi", "mercedes", "Mercedes")["fuel"] == ["diesel"]
    assert query("bmw 320 e90", "bmw", "BMW")["fuel"] == [] == query("bmw 320", "bmw", "BMW")["fuel"]
    assert ss_filters.failures(ad(mileage=10, price=1), {"mileage_max": 0}) == ["mileage"]


def test_init_data_with_odd_hash():
    from app.security import telegram_user_id
    assert telegram_user_id("auth_date=1&user=%7B%7D&hash=%D1%8F", "t") is None


async def test_download_stops_at_limit(monkeypatch, tmp_path):
    import httpx
    read = []

    async def body():
        for _ in range(100):
            read.append(1)
            yield b"x" * 1000

    async def call(token, method, data=None, **kw):
        return {"file_path": "voice/1.ogg"}  # без file_size
    client = httpx.AsyncClient
    monkeypatch.setattr(telegram, "call", call)
    monkeypatch.setattr(telegram.httpx, "AsyncClient", lambda **kw: client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body()))))
    with pytest.raises(telegram.TelegramError):
        await telegram.download("t", "f", tmp_path / "a", limit=5000)
    assert len(read) < 10 and not (tmp_path / "a").exists()
    await telegram.download("t", "f", tmp_path / "a", limit=200_000)
    assert (tmp_path / "a").stat().st_size == 100_000
