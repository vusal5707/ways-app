"""ss.lv: разбор страниц раздела, объявления и каталога разделов, загрузка с паузами.

Страницы обычные, без JavaScript. Колонки таблицы в разделах разные, поэтому поля берём по заголовкам
(«Год», «Пробег», «Цена»), а не по номеру колонки. Телефоны продавцов не собираем и вырезаем из текста."""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

from .scrape import UA

BASE = "https://www.ss.lv"
HOSTS = {"ss.lv", "www.ss.lv", "m.ss.lv", "ss.com", "www.ss.com", "m.ss.com"}
MIN_GAP = 2.0  # секунд между любыми двумя запросами к сайту
VOID = {"br", "img", "input", "hr", "meta", "link", "col", "area", "base", "embed", "source", "wbr"}

PHONES = "/ru/electronics/phones/mobile-phones/"
CARS = "/ru/transport/cars/"


class SsError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class Gone(SsError):
    """Объявление удалено."""


# ------------------------------------------------------------------ маленькое дерево HTML

class Node:
    __slots__ = ("tag", "attrs", "children", "parent")

    def __init__(self, tag: str, attrs: dict | None = None, parent: "Node | None" = None):
        self.tag, self.attrs, self.children, self.parent = tag, attrs or {}, [], parent

    def walk(self):
        for c in self.children:
            if isinstance(c, Node):
                yield c
                yield from c.walk()

    def find_all(self, tag: str = "", **attrs) -> list["Node"]:
        return [n for n in self.walk() if (not tag or n.tag == tag)
                and all(n.attrs.get(k.rstrip("_")) == v for k, v in attrs.items())]

    def text(self) -> str:
        out: list[str] = []

        def go(n: Node) -> None:
            for c in n.children:
                if isinstance(c, str):
                    out.append(c)
                elif c.tag not in ("script", "style"):
                    if c.tag in ("br", "p", "div", "tr", "td"):
                        out.append(" ")
                    go(c)
        go(self)
        return " ".join("".join(out).split())


class _Tree(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = self.cur = Node("root")

    def _close(self, tags: set[str], stop: set[str]) -> None:
        n = self.cur
        while n.parent is not None and n.tag not in stop:
            if n.tag in tags:
                self.cur = n.parent
                return
            n = n.parent

    def handle_starttag(self, tag, attrs):
        # ss.lv не всегда закрывает ячейки
        if tag in ("td", "th"):
            self._close({"td", "th"}, {"tr", "table"})
        elif tag == "tr":
            self._close({"tr"}, {"table"})
        node = Node(tag, {k: v or "" for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, {k: v or "" for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n.parent is not None:
            if n.tag == tag:
                self.cur = n.parent
                return
            if n.tag == "table" and tag != "table":  # лишний закрывающий тег не ломает таблицу
                return
            n = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


def tree(html: str) -> Node:
    t = _Tree()
    t.feed(html)
    return t.root


# ------------------------------------------------------------------ значения

PHONE_NUMBER = re.compile(r"(?:\+?\s?371[\s-]?)?(?<!\d)[26]\d(?:[\s-]?\d){6}(?!\d)")


def strip_phones(text: str) -> str:
    return PHONE_NUMBER.sub("[телефон]", text)


def number(text: str) -> int | None:
    m = re.search(r"\d[\d\s,.\u00a0]*", text or "")
    if not m:
        return None
    raw = re.sub(r"[.,]\d{1,2}$", "", m.group(0).strip())  # копейки
    digits = re.sub(r"\D", "", raw)
    return int(digits) if digits else None


def parse_price(text: str) -> tuple[int | None, str]:
    """Цена и пометка: "" — обычная, monthly — платёж или аренда, none — не указана."""
    low = (text or "").lower()
    value = number(low)
    if value is None:
        return None, "none"
    if re.search(r"/\s*(мес|мēn|mēn|men|дн|dien|нед|ned|час|st\b)", low):
        return value, "monthly"
    return value, ""


def parse_mileage(text: str) -> int | None:
    value = number(text)
    if value is None:
        return None
    return value * 1000 if re.search(r"тыс|tūkst|tukst", (text or "").lower()) or value < 1000 else value


FUEL_NAMES = {"diesel": "дизель", "petrol": "бензин", "gas": "газ", "hybrid": "гибрид", "electric": "электро"}
GEARBOX_NAMES = {"auto": "автомат", "manual": "механика"}


def parse_fuel(text: str) -> str:
    """«1.9D», «2.0 дизель», «1.6 бензин/газ», «E», «1.8H» → код топлива; без буквы — бензин."""
    low = (text or "").lower().strip()
    if not low or low == "-":
        return ""
    for code, rx in (("hybrid", r"гибрид|hybrid|hibr|\d\s*h\b"), ("electric", r"электр|electr|elektr|^e$"),
                     ("diesel", r"дизел|diesel|dīzel|dizel|\d\s*d\b"), ("gas", r"газ|gāze|gaze|\d\s*g\b"),
                     ("petrol", r"бенз|benz|petrol")):
        if re.search(rx, low):
            return code
    return "petrol" if re.fullmatch(r"\d[.,]\d", low) else ""


def parse_gearbox(text: str) -> str:
    low = (text or "").lower()
    if re.search(r"автомат|automāt|automat", low):
        return "auto"
    return "manual" if re.search(r"ручн|механ|manuāl|manual", low) else ""


def parse_memory(text: str) -> int | None:
    """Память телефона в ГБ. Оперативную (до 24 ГБ) пропускаем."""
    found = [int(n) * (1024 if u.lower() in ("tb", "тб") else 1)
             for n, u in re.findall(r"(?<![\d.])(\d{1,4})\s*(gb|гб|tb|тб)(?![a-zа-я])", (text or "").lower())]
    found = [x for x in found if 32 <= x <= 4096]
    return max(found) if found else None


# ------------------------------------------------------------------ список объявлений

@dataclass
class Listing:
    id: str
    url: str
    title: str
    price: int | None = None
    price_note: str = ""
    image: str = ""
    model: str = ""
    year: int | None = None
    mileage: int | None = None
    fuel: str = ""
    engine: str = ""
    memory: int | None = None
    condition: str = ""
    city: str = ""
    extra: dict = field(default_factory=dict)


HEADERS = (("price", r"^(цена|cena)"), ("year", r"^(год|gads|gada)"), ("mileage", r"^(пробег|nobrauk)"),
           ("engine", r"^(об[ъь][её]м|двиг|tilp|dzin)"), ("memory", r"^(память|пам\.|atmiņ|об[ъь][её]м пам)"),
           ("condition", r"^(сост|stāv)"), ("model", r"^(модель|марка|modelis|marka)"),
           ("city", r"^(место|город|район|vieta|pilsēta|rajons)"))


def _field(header: str) -> str:
    low = header.lower().strip()
    # на сайте написано «Обьём, Gb», с мягким знаком
    if re.search(r"память|пам\.|atmiņ|\b(gb|гб)\b", low):
        return "memory"
    return next((name for name, rx in HEADERS if re.search(rx, low)), "")


def _span(cell: Node) -> int:
    try:
        return max(1, int(cell.attrs.get("colspan") or 1))
    except ValueError:
        return 1


def _cells(row: Node) -> list[Node]:
    return [c for c in row.children if isinstance(c, Node) and c.tag in ("td", "th")]


def assign(ad: Listing, name: str, header: str, value: str) -> None:
    if not value or value == "-":
        return
    if name == "price":
        ad.price, ad.price_note = parse_price(value)
    elif name == "year":
        m = re.search(r"(19|20)\d\d", value)
        ad.year = int(m.group(0)) if m else None
    elif name == "mileage":
        ad.mileage = parse_mileage(value)
    elif name == "engine":
        ad.engine, ad.fuel = value[:40], parse_fuel(value)
    elif name == "memory":
        n = number(value)
        ad.memory = parse_memory(value) or (n if n and 16 <= n <= 4096 else None)
    elif name in ("condition", "model", "city"):
        setattr(ad, name, value[:100])
    elif header:
        ad.extra[header[:60]] = value[:200]


def parse_list(html: str) -> list[Listing]:
    root = tree(html)
    headers: list[tuple[int, str]] = []
    out: list[Listing] = []
    for row in root.find_all("tr"):
        rid = row.attrs.get("id", "")
        if rid == "head_line":
            headers, col = [], 0
            for c in _cells(row):
                headers.append((col, c.text()))
                col += _span(c)
            continue
        m = re.fullmatch(r"tr_(\d+)", rid)
        if not m:
            continue
        links = [a for a in row.find_all("a") if "/msg/" in a.attrs.get("href", "")]
        if not links:
            continue  # рекламная строка
        titled = [a for a in links if a.text()]
        title = max((a.text() for a in titled), key=len, default="")
        ad = Listing(id=m.group(1), url=urljoin(BASE, links[0].attrs["href"]).split("?")[0],
                     title=strip_phones(title)[:500])
        img = next((i for i in row.find_all("img") if i.attrs.get("src")), None)
        if img is not None:
            ad.image = urljoin(BASE, img.attrs["src"])
        by_col, col = {}, 0
        for c in _cells(row):
            by_col[col] = c
            col += _span(c)
        # первый заголовок («Объявления») накрывает галочку, фото и текст
        for col, header in headers[1:]:
            if col in by_col:
                assign(ad, _field(header), header, by_col[col].text())
        if ad.price is None and not ad.price_note:
            tail = _cells(row)[-1].text() if _cells(row) else ""
            ad.price, ad.price_note = parse_price(tail) if "€" in tail else (None, "none")
        text = f"{ad.model} {ad.title}"
        if ad.memory is None:
            ad.memory = parse_memory(text)
        out.append(ad)
    return out


def page_count(html: str) -> int:
    pages = [int(x) for x in re.findall(r"/page(\d+)\.html", html)]
    return max(pages, default=1)


# ------------------------------------------------------------------ страница объявления

@dataclass
class Detail:
    text: str = ""
    options: dict = field(default_factory=dict)
    images: list[str] = field(default_factory=list)
    price: int | None = None
    price_note: str = ""
    city: str = ""
    gearbox: str = ""
    fuel: str = ""
    condition: str = ""
    memory: int | None = None
    mileage: int | None = None
    year: int | None = None
    inspection: str = ""


_LOOKALIKE = str.maketrans("aceopxyABCEHKMOPTX", "асеорхуАВСЕНКМОРТХ")


def clean_city(value: str) -> str:
    """«Краславa и р-он» → «Краслава»: на сайте в русских названиях попадаются латинские буквы."""
    city = re.sub(r"\s+и\s+р-о?н\.?$", "", value.split(",")[0].strip())
    if re.search(r"[а-яё]", city, re.I):
        city = city.translate(_LOOKALIKE)
    return {"Балви": "Балвы"}.get(city, city)[:100]


def parse_detail(html: str) -> Detail:
    root = tree(html)
    d = Detail()
    for row in root.find_all("tr"):
        cells = _cells(row)
        for name_cell, value_cell in zip(cells, cells[1:]):
            cls = name_cell.attrs.get("class", "")
            if "ads_opt_name" not in cls and "ads_contacts_name" not in cls:
                continue
            name, value = name_cell.text().rstrip(": ").strip(), value_cell.text()
            low = name.lower()
            # из контактов берём только город: телефон, имя и почта — персональные данные
            if "ads_contacts_name" in cls and not re.search(r"^(место|город|vieta)", low):
                continue
            if not name or not value:
                continue
            if re.search(r"^(место|город|vieta|pilsēta)", low):
                d.city = clean_city(value)
            else:
                d.options[name[:60]] = strip_phones(value.split("Рассчитать")[0].strip())[:300]
            if re.search(r"кпп|коробк|ātrumk", low):
                d.gearbox = parse_gearbox(value)
            elif re.search(r"двигател|motors|dzinēj", low):
                d.fuel = parse_fuel(value)
            elif re.search(r"^сост|stāvok", low):
                d.condition = value[:100]
            elif re.search(r"памят|atmiņ", low):
                d.memory = parse_memory(value) or number(value)
            elif re.search(r"пробег|nobrauk", low):
                d.mileage = parse_mileage(value)
            elif re.search(r"^год|izlaid", low):
                m = re.search(r"(19|20)\d\d", value)
                d.year = int(m.group(0)) if m else None
            elif re.search(r"техосмотр|техническ\w* осмотр|tehnisk\w* apskat", low):
                d.inspection = value[:60]
    price = next((n for n in root.walk() if n.attrs.get("id") == "tdo_8"
                  or "ads_price" in n.attrs.get("class", "").split()), None)
    if price is not None:
        d.price, d.price_note = parse_price(price.text())
    body = next((n for n in root.walk() if n.attrs.get("id") == "msg_div_msg"), None)
    if body is not None:
        # таблица параметров и цена лежат внутри того же блока, в описание их не берём
        def own(n: Node) -> str:
            return " ".join(c if isinstance(c, str) else own(c) for c in n.children
                            if isinstance(c, str) or c.tag not in ("table", "script", "style"))
        d.text = strip_phones(" ".join(own(body).split()))[:6000]
    for a in root.find_all("a"):
        href = a.attrs.get("href", "")
        if re.search(r"/gallery/.+\.(jpe?g|png|webp)$", href, re.I):
            url = urljoin(BASE, href)
            if url not in d.images:
                d.images.append(url)
    d.images = d.images[:10]
    return d


# ------------------------------------------------------------------ каталог разделов

SERVICE = {"sell", "buy", "new", "filter", "search", "rss", "today", "today-2", "today-5", "photo", "all", "change",
           "hand_over", "remove", "repair", "exchange", "fDgSeF4S.html"}


def parse_catalog(html: str, path: str) -> list[dict]:
    """Подразделы ровно на один уровень глубже path: марки в «Авто», модели у марки."""
    out: dict[str, str] = {}
    for a in tree(html).find_all("a"):
        href = urlparse(urljoin(BASE + path, a.attrs.get("href", ""))).path
        name = a.text()
        if not href.startswith(path) or not name:
            continue
        slug = href[len(path):].strip("/")
        if not slug or "/" in slug or "." in slug or slug in SERVICE:
            continue
        out.setdefault(slug, re.sub(r"\s*\(?\d+\)?$", "", name) if re.search(r"\(\d+\)$", name) else name)
    return [{"slug": s, "name": n[:80], "path": f"{path}{s}/"} for s, n in out.items()]


def section_path(url: str) -> str:
    """Ссылка на раздел ss.lv → путь вида /ru/transport/cars/volkswagen/golf-4/. Всегда русская версия."""
    raw = url.strip()
    if "://" not in raw:
        raw = "https://" + raw.lstrip("/")
    p = urlparse(raw)
    if (p.hostname or "").lower() not in HOSTS:
        raise ValueError("Нужна ссылка на раздел ss.lv")
    parts = [x for x in p.path.split("/") if x]
    if parts and parts[0] in ("ru", "lv", "en"):
        parts = parts[1:]
    if parts and parts[0] == "msg":
        raise ValueError("Это ссылка на объявление, а нужна ссылка на раздел")
    parts = [x for x in parts if not x.endswith(".html")]
    while parts and parts[-1] in SERVICE:
        parts.pop()
    if len(parts) < 2 or not all(re.fullmatch(r"(?:[\w-]|%2b){1,80}", x, re.I) for x in parts):
        raise ValueError("Откройте на ss.lv нужный раздел и скопируйте ссылку на него")
    return "/ru/" + "/".join(parts) + "/"


def list_url(path: str, page: int = 1) -> str:
    return f"{BASE}{path}sell/" + (f"page{page}.html" if page > 1 else "")


# ------------------------------------------------------------------ загрузка

_lock = asyncio.Lock()
_last = 0.0


async def fetch(url: str) -> str:
    """Одна страница. Запросы идут строго по одному и не чаще раза в MIN_GAP секунд."""
    global _last
    if (urlparse(url).hostname or "") not in HOSTS:
        raise SsError("Чужой адрес")
    async with _lock:
        wait = MIN_GAP - (time.monotonic() - _last)
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={
                    "User-Agent": UA, "Accept-Language": "ru,lv;q=0.8"}) as client:
                resp = await client.get(url)
        except httpx.HTTPError as exc:
            raise SsError(f"ss.lv не ответил ({exc.__class__.__name__})") from exc
        finally:
            _last = time.monotonic()
    if (resp.url.host or "") not in HOSTS:
        raise SsError("ss.lv перенаправил на другой сайт")
    if resp.status_code in (404, 410):
        raise Gone("Страница удалена", resp.status_code)
    if resp.status_code >= 400:
        raise SsError(f"ss.lv ответил ошибкой {resp.status_code}", resp.status_code)
    return resp.text
