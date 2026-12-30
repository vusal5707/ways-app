"""Поиски ss.lv: разбор фразы «айфон 14 про до 400», проверка фильтров, подбор разделов по модели."""
from __future__ import annotations

import difflib
import math
import re
from dataclasses import dataclass, field

from . import ss_parse
from .ss_parse import CARS, FUEL_NAMES, GEARBOX_NAMES, PHONES

KINDS = {"phones": "Телефоны", "cars": "Авто", "other": "Другое"}
MODES = {"instant": "сразу", "hourly": "раз в час", "daily": "сводкой раз в день"}

STAGES = {"wrote": "написал", "agreed": "договорился", "viewed": "осмотрел", "bought": "купил", "refused": "отказ"}

CHECKLISTS = {
    "phones": ["IMEI на экране (*#06#) совпадает с коробкой", "Продавец вышел из iCloud или Google при вас",
               "Экран: пятна, полосы, отклик по всей площади", "Состояние аккумулятора в настройках",
               "Face ID или отпечаток", "Камеры, вспышка, микрофон, динамики", "SIM-карта, Wi-Fi, Bluetooth",
               "Зарядка кабелем и беспроводная", "Следы вскрытия и влаги", "Чек или документы"],
    "cars": ["VIN на кузове совпадает с техпаспортом", "Продавец — владелец в техпаспорте",
             "Техосмотр и история пробега на e.csdd.lv", "Холодный запуск: дым, стуки, обороты",
             "Лампы на приборной панели загораются и гаснут", "Ржавчина: пороги, арки, днище",
             "Подтёки масла и антифриза", "Коробка и сцепление на ходу", "Тормоза и руль: биение, увод",
             "Шины: износ и год", "Нет запретов и долгов на машину"],
    "other": ["Состояние совпадает с фото", "Документы или чек", "Проверка в работе"],
}

# Слова, с которыми объявление почти наверняка не то. Чехол сюда не входит: «чехол в подарок» пишут и у телефонов.
STOP_WORDS = {
    "phones": ["на запчасти", "куплю", "pērku", "rezerves daļām", "icloud lock", "заблокирован"],
    "cars": ["на запчасти", "куплю", "pērku", "rezerves daļām", "по запчастям", "аренда"],
    "other": [],
}

# Координаты нужны для «до N км от города»: расстояние по прямой, без карт
CITIES = {
    "Рига": (56.95, 24.11), "Юрмала": (56.97, 23.77), "Елгава": (56.65, 23.71), "Даугавпилс": (55.87, 26.54),
    "Лиепая": (56.51, 21.01), "Вентспилс": (57.39, 21.56), "Резекне": (56.51, 27.33), "Валмиера": (57.54, 25.43),
    "Екабпилс": (56.50, 25.86), "Огре": (56.82, 24.60), "Тукумс": (56.97, 23.16), "Цесис": (57.31, 25.27),
    "Салдус": (56.66, 22.49), "Кулдига": (56.97, 21.97), "Талси": (57.24, 22.59), "Добеле": (56.62, 23.28),
    "Бауска": (56.41, 24.19), "Сигулда": (57.15, 24.86), "Саласпилс": (56.86, 24.35), "Олайне": (56.79, 23.94),
    "Кекава": (56.83, 24.23), "Марупе": (56.91, 24.05), "Адажи": (57.07, 24.32), "Мадона": (56.85, 26.22),
    "Гулбене": (57.18, 26.75), "Алуксне": (57.42, 27.05), "Лудза": (56.55, 27.72), "Краслава": (55.90, 27.17),
    "Прейли": (56.29, 26.72), "Балвы": (57.13, 27.27), "Лимбажи": (57.51, 24.71), "Айзкраукле": (56.60, 25.25),
    "Валка": (57.78, 26.01),
}

DEFAULT = {
    "model": "", "price_min": None, "price_max": None, "price_by_memory": {}, "memory": [], "condition": "",
    "year_min": None, "year_max": None, "mileage_max": None, "fuel": [], "gearbox": [], "city": [],
    "near_city": "", "near_km": None, "words_all": [], "words_any": [], "words_not": [],
}


def _int(value, low: int, high: int) -> int | None:
    if value in (None, ""):
        return None
    try:
        return max(low, min(high, int(float(value))))
    except (TypeError, ValueError, OverflowError):
        raise ValueError("В фильтре должно быть число") from None


def _words(value) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").split(",")
    out: list[str] = []
    for x in items:
        w = " ".join(str(x).split())[:60]
        if w and w.lower() not in [o.lower() for o in out]:
            out.append(w)
    return out[:40]


def clean(data: dict) -> dict:
    """Фильтры с сайта или из бота → проверенный словарь."""
    f = dict(DEFAULT)
    f["model"] = " ".join(str(data.get("model") or "").split())[:100]
    f["price_min"], f["price_max"] = (_int(data.get(k), 0, 10_000_000) for k in ("price_min", "price_max"))
    if f["price_min"] and f["price_max"] and f["price_min"] > f["price_max"]:
        f["price_min"], f["price_max"] = f["price_max"], f["price_min"]
    by_memory = data.get("price_by_memory") or {}
    if not isinstance(by_memory, dict):
        raise ValueError("Неверные цены по памяти")
    f["price_by_memory"] = {str(_int(k, 16, 4096)): _int(v, 0, 100_000) for k, v in list(by_memory.items())[:8]
                            if v not in (None, "")}
    f["memory"] = sorted({_int(x, 16, 4096) for x in (data.get("memory") or [])[:10]})
    f["condition"] = data.get("condition") if data.get("condition") in ("new", "used") else ""
    f["year_min"], f["year_max"] = (_int(data.get(k), 1900, 2100) for k in ("year_min", "year_max"))
    f["mileage_max"] = _int(data.get("mileage_max"), 0, 2_000_000)
    f["fuel"] = [x for x in FUEL_NAMES if x in (data.get("fuel") or [])]
    f["gearbox"] = [x for x in GEARBOX_NAMES if x in (data.get("gearbox") or [])]
    f["city"] = _words(data.get("city") or [])
    f["near_city"] = data.get("near_city") if data.get("near_city") in CITIES else ""
    f["near_km"] = _int(data.get("near_km"), 1, 500) if f["near_city"] else None
    for k in ("words_all", "words_any", "words_not"):
        f[k] = _words(data.get(k) or [])
    return f


# ------------------------------------------------------------------ нормализация

ALIASES = [(r"айфон\w*|iphone", "iphone"), (r"эппл?|апл", "apple"), (r"самсунг\w*", "samsung"),
           (r"галакси", "galaxy"), (r"сяоми|ксиаоми|ксяоми|xiomi", "xiaomi"), (r"редми", "redmi"),
           (r"хуав[еэ]й", "huawei"), (r"хонор", "honor"), (r"пиксель", "pixel"), (r"гугл", "google"),
           (r"про", "pro"), (r"макс", "max"), (r"плюс", "plus"), (r"мини", "mini"), (r"ультра", "ultra"),
           (r"эйр|аир", "air"), (r"б(?= \d)", "b"),
           (r"фольксваген|фольц\w*|вольксваген|volkswagen|vw|фв", "volkswagen"), (r"гольф", "golf"),
           (r"пассат|пасат", "passat"), (r"поло", "polo"), (r"туран", "touran"), (r"тигуан", "tiguan"),
           (r"ауди", "audi"), (r"бмв", "bmw"), (r"мерседес\w*|mercedes", "mercedes"), (r"опель", "opel"),
           (r"астра", "astra"), (r"вектра", "vectra"), (r"зафира", "zafira"), (r"корса", "corsa"),
           (r"форд", "ford"), (r"фокус", "focus"), (r"мондео", "mondeo"), (r"фиеста", "fiesta"),
           (r"тойота", "toyota"), (r"королла", "corolla"), (r"авенсис", "avensis"), (r"ярис", "yaris"),
           (r"вольво", "volvo"), (r"шкода|skoda|škoda", "skoda"), (r"октавия", "octavia"), (r"фабия", "fabia"),
           (r"рено", "renault"), (r"меган", "megane"), (r"сценик", "scenic"), (r"лагуна", "laguna"),
           (r"пежо", "peugeot"), (r"ситро[еэ]н", "citroen"), (r"хонда", "honda"), (r"цивик", "civic"),
           (r"аккорд", "accord"), (r"мазда", "mazda"), (r"ниссан", "nissan"), (r"кашкай", "qashqai"),
           (r"хюндай|хендай|хундай", "hyundai"), (r"киа", "kia"), (r"сеат", "seat"), (r"леон", "leon"),
           (r"субару", "subaru"), (r"митсубиси|мицубиси", "mitsubishi"), (r"лексус", "lexus"), (r"сааб", "saab"),
           (r"фиат", "fiat"), (r"сузуки", "suzuki"), (r"лада|ваз", "lada")]
_ALIAS_RX = [(re.compile(rf"(?<!\w)(?:{rx})(?!\w)"), to) for rx, to in ALIASES]

# модель без марки → раздел марки
PHONE_BRANDS = {"iphone": "apple", "apple": "apple", "galaxy": "samsung", "samsung": "samsung", "redmi": "xiaomi",
                "poco": "xiaomi", "xiaomi": "xiaomi", "huawei": "huawei", "honor": "honor", "pixel": "google",
                "google": "google", "oneplus": "oneplus", "nokia": "nokia", "motorola": "motorola", "sony": "sony",
                "nothing": "nothing", "realme": "realme", "oppo": "oppo", "lg": "lg"}
CAR_MODELS = {"golf": "volkswagen", "passat": "volkswagen", "polo": "volkswagen", "touran": "volkswagen",
              "tiguan": "volkswagen", "touareg": "volkswagen", "astra": "opel", "vectra": "opel", "zafira": "opel",
              "corsa": "opel", "insignia": "opel", "focus": "ford", "mondeo": "ford", "fiesta": "ford",
              "corolla": "toyota", "avensis": "toyota", "yaris": "toyota", "octavia": "skoda", "fabia": "skoda",
              "superb": "skoda", "megane": "renault", "scenic": "renault", "laguna": "renault", "civic": "honda",
              "accord": "honda", "qashqai": "nissan", "leon": "seat"}


def norm(text: str) -> str:
    """«Айфон 14про», «iPhone14 Pro» → «iphone 14 pro»."""
    low = (text or "").lower().replace("ё", "е")
    low = re.sub(r"(?<=\w)\+(?!\w)", " plus ", low)  # S25+
    low = re.sub(r"(?<=[a-zа-я])(?=\d)|(?<=\d)(?=[a-zа-я])", " ", low)
    for rx, to in _ALIAS_RX:
        low = rx.sub(to, low)
    low = re.sub(r"(?<=pro)(?=max\b)", " ", low)
    return " ".join(re.sub(r"[^\w]+", " ", low).split())


def has_phrase(haystack: str, phrase: str) -> bool:
    """Слово целиком; у русских слов от 5 букв допускаем другое окончание («запчасть» — «запчасти»)."""
    words = re.findall(r"\w+", phrase.lower().replace("ё", "е"))
    if not words:
        return False
    parts = [re.escape(w[:-1] if len(w) >= 5 and re.search(r"[а-я]", w) else w)
             + (r"\w{0,3}" if len(w) >= 5 and re.search(r"[а-яāčēģīķļņšūž]", w) else "") for w in words]
    return bool(re.search(r"(?<!\w)" + r"\W+".join(parts) + r"(?!\w)", haystack.lower().replace("ё", "е")))


VARIANTS = {"pro", "max", "plus", "mini", "ultra", "air", "se", "fe", "lite", "note", "edge"}


def model_matches(wanted: str, model: str, title: str) -> bool:
    """Модель из раздела или текста. Pro не равно Pro Max, 14 не равно 14 Plus."""
    want = norm(wanted).split()
    if not want:
        return True
    for source in (model, title):
        have = norm(source).split()
        if not have:
            continue
        # марку в колонке «Модель» обычно не пишут
        need = [w for w in want if w in have or w not in (*PHONE_BRANDS, *PHONE_BRANDS.values(), "volkswagen", "audi",
                                                          "bmw", "mercedes", *CAR_MODELS.values())]
        if not need or not all(w in have for w in need):
            continue
        extra = VARIANTS - set(want)
        if source is model and any(w in extra for w in have):
            return False
        # в тексте смотрим только слова сразу после модели
        if source is title:
            last = max(have.index(w) for w in need)
            if last + 1 < len(have) and have[last + 1] in extra:
                return False
        return True
    return False


# ------------------------------------------------------------------ проверка объявления

def distance(a: str, b: str) -> float | None:
    if a not in CITIES or b not in CITIES:
        return None
    (la1, lo1), (la2, lo2) = CITIES[a], CITIES[b]
    p = math.radians
    h = math.sin(p(la2 - la1) / 2) ** 2 + math.cos(p(la1)) * math.cos(p(la2)) * math.sin(p(lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def price_limit(f: dict, memory: int | None) -> int | None:
    special = (f.get("price_by_memory") or {}).get(str(memory)) if memory else None
    return special if special is not None else f.get("price_max")


def failures(ad, f: dict) -> list[str]:
    """Что в объявлении не подходит. Пусто — подходит. Неизвестное поле не отсеивает: лучше показать с пометкой.
    ad — SsAd: поля списка плюс details со страницы объявления."""
    f = DEFAULT | f
    bad: list[str] = []
    text = " ".join(x for x in (ad.model, ad.title, ad.text) if x)
    if f["model"] and not model_matches(f["model"], ad.model, f"{ad.title} {ad.text or ''}"):
        bad.append("model")
    limit = price_limit(f, ad.memory)
    if ad.price_note == "monthly":
        bad.append("monthly")
    elif ad.price is not None:
        if limit is not None and ad.price > limit:
            bad.append("price")
        if f["price_min"] is not None and ad.price < f["price_min"]:
            bad.append("price_min")
    if f["memory"] and ad.memory and ad.memory not in f["memory"]:
        bad.append("memory")
    if f["condition"] and ad.condition:
        is_new = bool(re.match(r"нов|jaun|new", ad.condition.lower()))
        if is_new != (f["condition"] == "new"):
            bad.append("condition")
    if ad.year and ((f["year_min"] and ad.year < f["year_min"]) or (f["year_max"] and ad.year > f["year_max"])):
        bad.append("year")
    if f["mileage_max"] is not None and ad.mileage is not None and ad.mileage > f["mileage_max"]:
        bad.append("mileage")
    if f["fuel"] and ad.fuel and ad.fuel not in f["fuel"]:
        bad.append("fuel")
    if f["gearbox"] and ad.gearbox and ad.gearbox not in f["gearbox"]:
        bad.append("gearbox")
    if f["city"] and ad.city and ad.city.lower() not in [c.lower() for c in f["city"]]:
        bad.append("city")
    if f["near_city"] and f["near_km"] and ad.city:
        far = distance(f["near_city"], ad.city)
        if far is not None and far > f["near_km"]:
            bad.append("distance")
    if any(has_phrase(text, w) for w in f["words_not"]):
        bad.append("words_not")
    # обязательные слова проверяем по полному тексту: в списке он обрезан
    if ad.detailed_at is not None:
        if f["words_all"] and not all(has_phrase(text, w) for w in f["words_all"]):
            bad.append("words_all")
        if f["words_any"] and not any(has_phrase(text, w) for w in f["words_any"]):
            bad.append("words_any")
    return bad


def unknown(ad, f: dict) -> list[str]:
    """Поля, которые человек просил, а продавец не указал."""
    f = DEFAULT | f
    out = []
    if ad.price is None:
        out.append("цена")
    for key, value, name in (("memory", ad.memory, "память"), ("fuel", ad.fuel, "топливо"),
                             ("gearbox", ad.gearbox, "коробка"), ("mileage_max", ad.mileage, "пробег"),
                             ("condition", ad.condition, "состояние")):
        if f[key] not in (None, "", []) and value in (None, ""):
            out.append(name)
    if (f["city"] or f["near_city"]) and not ad.city:
        out.append("город")
    return out


# ------------------------------------------------------------------ фраза → поиск

@dataclass
class Query:
    kind: str = ""
    model: str = ""
    brand: str = ""
    filters: dict = field(default_factory=dict)


NUM = r"(\d[\d\s]{0,9}\d|\d)"


def _n(raw: str) -> int:
    return int(re.sub(r"\D", "", raw))


def parse_query(text: str) -> Query:
    """«айфон 14 про 128 до 400 без царапин», «гольф дизель от 2003 года до 1000»."""
    q = Query()
    f: dict = {"memory": [], "fuel": [], "gearbox": [], "words_not": []}
    low = " " + " ".join(text.lower().replace("ё", "е").replace("€", " € ").split()) + " "

    def cut(rx: str, handler) -> None:
        nonlocal low
        while m := re.search(rx, low):
            handler(m)
            low = low[:m.start()] + " " + low[m.end():]

    def exclude(m) -> None:
        f["words_not"] += [w.strip() for w in re.split(r",| и ", m.group(1)) if w.strip()]

    cut(r"(?<!\w)(?:без|кроме|исключить)\s+([^€\d]+?)(?=\s(?:до|от|дешевле|меньше|за)\s|$)", exclude)
    # пробег раньше цены: «до 200 тыс км» — не цена
    cut(rf"(?:пробег\w*\s*)?(?:до|меньше|<)?\s*{NUM}\s*(тыс\w*\.?|т\.?)?\s*км\b",
        lambda m: f.update(mileage_max=_n(m.group(1)) * (1000 if m.group(2) or _n(m.group(1)) < 1000 else 1)))
    cut(rf"пробег\w*\s*(?:до|меньше|<)?\s*{NUM}\s*(тыс\w*)?",
        lambda m: f.update(mileage_max=_n(m.group(1)) * (1000 if m.group(2) or _n(m.group(1)) < 1000 else 1)))
    cut(r"(?:от|с|после|новее)\s*((?:19|20)\d\d)\s*(?:г\w*\.?)?(?=\s)(?!\s*(?:€|евро))",
        lambda m: f.update(year_min=int(m.group(1))))
    cut(r"(?<!\d)((?:19|20)\d\d)\s*\+", lambda m: f.update(year_min=int(m.group(1))))
    cut(r"(?:до|старше)\s*((?:19|20)\d\d)\s*г\w*\.?", lambda m: f.update(year_max=int(m.group(1))))
    cut(r"(?<!\d)((?:19|20)\d\d)\s*[-–]\s*((?:19|20)\d\d)(?:\s*г\w*\.?)?",
        lambda m: f.update(year_min=int(m.group(1)), year_max=int(m.group(2))))
    cut(r"(?<!\d)((?:19|20)\d\d)\s*(?:г\.|год\w*|г\b)",
        lambda m: f.update(year_min=int(m.group(1)), year_max=int(m.group(1))))
    cut(r"(?<!\d)(\d{1,4})\s*(gb|гб|гиг\w*|tb|тб)(?!\w)",
        lambda m: f["memory"].append(int(m.group(1)) * (1024 if m.group(2) in ("tb", "тб") else 1)))
    euro = r"\s*(?:€|евро|eur|е)?(?!\w)"
    cut(rf"(?<!\w)от\s*{NUM}\s*(?:€|евро)?\s*до\s*{NUM}{euro}",
        lambda m: f.update(price_min=_n(m.group(1)), price_max=_n(m.group(2))))
    cut(rf"(?<!\w)(?:до|дешевле|меньше|максимум|макс|не дороже|за цену меньше|<|<=)\s*{NUM}{euro}",
        lambda m: f.update(price_max=_n(m.group(1))))
    cut(rf"(?<!\w)(?:от|дороже|больше|>)\s*{NUM}{euro}", lambda m: f.update(price_min=_n(m.group(1))))
    cut(rf"(?<!\w)(?:за\s*)?{NUM}\s*(?:€|евро|eur)(?!\w)", lambda m: f.update(price_max=_n(m.group(1))))
    cut(r"не\s+(?:автомат\w*)", lambda m: f["gearbox"].append("manual"))
    cut(r"не\s+(?:механик\w*)", lambda m: f["gearbox"].append("auto"))
    cut(r"(?<!\w)автомат\w*", lambda m: f["gearbox"].append("auto"))
    cut(r"(?<!\w)(?:механик\w*|ручн\w*(?:\s+кпп)?)", lambda m: f["gearbox"].append("manual"))
    for code, rx in (("diesel", r"дизел\w*|diesel"), ("petrol", r"бензин\w*"), ("hybrid", r"гибрид\w*|hybrid"),
                     ("electric", r"электро\w*|electric"), ("gas", r"газ(?:овый)?")):
        cut(rf"(?<!\w)(?:{rx})(?!\w)", lambda m, c=code: f["fuel"].append(c))
    cut(r"(?<!\w)б\s*/\s*у(?!\w)", lambda m: f.update(condition="used"))
    cut(r"(?<!\w)нов(?:ый|ая|ое)(?!\w)", lambda m: f.update(condition="new"))
    cities = {c.lower(): c for c in CITIES} | {"риге": "Рига", "юрмале": "Юрмала", "елгаве": "Елгава",
                                               "лиепае": "Лиепая"}
    found_city: list[str] = []
    cut(r"(?<!\w)(?:в|во)?\s*(" + "|".join(sorted(cities, key=len, reverse=True)) + r")(?!\w)",
        lambda m: found_city.append(cities[m.group(1)]))
    if found_city:
        f["city"] = found_city
    cut(r"(?<!\w)(?:найди|найти|ищу|ищи|хочу|нужен|нужна|мне|купить|за|цен[ау]\w*|модел\w*|машин\w*|авто|телефон\w*|"
        r"и|с|на|следи|мониторь|поиск|добавь|пожалуйста)(?!\w)", lambda m: None)
    words = norm(re.sub(r"[^\w\s.+-]", " ", low)).split()
    # память без «гб»: «айфон 14 про 128»
    phone = next((PHONE_BRANDS[w] for w in words if w in PHONE_BRANDS), "")
    if phone:
        for w in list(words):
            if w in ("64", "128", "256", "512") and len(words) > 2:
                words.remove(w)
                f["memory"].append(int(w))
    q.model = " ".join(words)
    if phone:
        q.kind, q.brand = "phones", phone
    else:
        q.brand = next((CAR_MODELS[w] for w in words if w in CAR_MODELS), "")
        q.kind = "cars" if q.brand or f["fuel"] or f["gearbox"] or f.get("mileage_max") else ""
    f["words_not"] = f["words_not"] + (STOP_WORDS.get(q.kind) or [])
    q.filters = clean(f)
    return q


# ------------------------------------------------------------------ модель → разделы ss.lv

def _slug_words(name: str) -> list[str]:
    return norm(name).split()


def find_brand(query: Query, brands: list[dict]) -> dict | None:
    if query.brand:
        hit = next((b for b in brands if query.brand in (b["slug"], norm(b["name"]))), None)
        if hit:
            return hit
    words = query.model.split()
    for b in sorted(brands, key=lambda b: -len(b["name"])):
        name = _slug_words(b["name"])
        if name and (all(w in words for w in name) or (len(name[0]) > 2 and name[0] in words)):
            return b
    names = {_slug_words(b["name"])[0]: b for b in brands if _slug_words(b["name"])}
    for w in words:
        if len(w) >= 4 and (close := difflib.get_close_matches(w, names, 1, 0.8)):
            return names[close[0]]
    return None


def section_name(brand: dict, model: dict) -> str:
    """На сайте то «iPhone 14», то «Apple iPhone 11»: марку не повторяем."""
    name = model["name"]
    return name if name.lower().startswith(brand["name"].lower()) else f"{brand['name']} {name}"


ENGINE = {"d": "diesel", "cdi": "diesel", "i": "petrol"}  # 320d, E220 CDI; «e» не берём: бывает кузов E90
SERIES = {"я", "серия", "series", "класс", "class", "clase", "ка"}


def _series(query: Query, want: list[str]) -> list[str]:
    """BMW и Mercedes делятся на серии и классы: «320d» ищем в 3-й серии, «E220» в E-классе. Номер идёт в фильтр."""
    want = [w for w in want if w not in SERIES]
    number = next((w for w in want if re.fullmatch(r"[1-9]\d\d", w)), "")
    engine = next((ENGINE[w] for w in want[want.index(number) + 1:] if w in ENGINE), "") if number else ""
    if engine and not query.filters.get("fuel"):  # в таблице сайта модель без буквы: «320», топливо отдельно
        query.filters["fuel"] = [engine]
    if query.brand == "bmw" and number and want[0] == number:
        query.filters["model"] = number
        return [number[0]]
    if query.brand == "mercedes" and len(want) > 1 and want[1] == number:
        query.filters["model"] = f"{want[0]} {number}"
        return want[:1]
    return want


def find_models(query: Query, brand: dict, models: list[dict]) -> list[dict]:
    """Разделы под модель. «iphone 14 pro» — ровно один раздел, «golf» — все поколения Golf 1…8."""
    drop = set(_slug_words(brand["name"])) | {brand["slug"]}
    want = [w for w in query.model.split() if w not in drop]
    if brand["slug"] in ("bmw", "mercedes"):
        query.brand = brand["slug"]
        want = _series(query, want)
        drop |= SERIES
    if not want:
        return []
    known = [(m, [w for w in _slug_words(m["name"]) if w not in drop]) for m in models]
    exact = [m for m, w in known if w == want]
    if not exact:  # «iphone» могут не писать в названии раздела или, наоборот, писать, а человек — нет
        def short(words: list[str]) -> list[str]:  # и «Galaxy», и «5G» пишут не всегда
            return [x for x in re.sub(r"\b5 g\b", "", " ".join(words)).split() if x not in ("iphone", "galaxy")]
        exact = [m for m, w in known if short(w) and short(w) == short(want)]
    if exact and query.kind == "phones":
        return exact[:1]
    family = [m for m, w in known if w[:len(want)] == want and all(x.isdigit() or x == "b" for x in w[len(want):])]
    if family or exact:
        return (exact + [m for m in family if m not in exact])[:10]
    names = {" ".join(w): m for m, w in known if w}
    close = difflib.get_close_matches(" ".join(want), names, 1, 0.86)
    # похожее название берём, только если совпали все числа: 14 и 13 — разные телефоны
    if close and re.findall(r"\d+", close[0]) == re.findall(r"\d+", " ".join(want)):
        return [names[close[0]]]
    return []


def root_path(kind: str) -> str:
    return PHONES if kind == "phones" else CARS


def kind_of(path: str) -> str:
    return "phones" if path.startswith(PHONES) else "cars" if path.startswith(CARS) else "other"


# ------------------------------------------------------------------ подписи

def money(value: int | None) -> str:
    return "цена не указана" if value is None else f"{value:,}".replace(",", " ") + " €"


def describe(f: dict) -> str:
    """Короткое описание фильтров: «до 400 € · 128/256 GB · Рига»."""
    f = DEFAULT | f
    out = []
    if f["price_min"] and f["price_max"]:
        out.append(f"{money(f['price_min'])} – {money(f['price_max'])}")
    elif f["price_max"] is not None:
        out.append(f"до {money(f['price_max'])}")
    elif f["price_min"]:
        out.append(f"от {money(f['price_min'])}")
    out += [f"{m} GB до {money(p)}" for m, p in f["price_by_memory"].items()]
    if f["memory"]:
        out.append("/".join(str(m) for m in f["memory"]) + " GB")
    if f["year_min"] and f["year_max"]:
        out.append(f"{f['year_min']}–{f['year_max']} г." if f["year_min"] != f["year_max"] else f"{f['year_min']} г.")
    elif f["year_min"]:
        out.append(f"от {f['year_min']} г.")
    elif f["year_max"]:
        out.append(f"до {f['year_max']} г.")
    if (km := f["mileage_max"]) is not None:
        out.append(f"пробег до {km // 1000} тыс. км" if km >= 1000 else f"пробег до {km} км")
    out += ["/".join(FUEL_NAMES[x] for x in f["fuel"])] if f["fuel"] else []
    out += ["/".join(GEARBOX_NAMES[x] for x in f["gearbox"])] if f["gearbox"] else []
    if f["condition"]:
        out.append("новое" if f["condition"] == "new" else "б/у")
    if f["city"]:
        out.append(", ".join(f["city"]))
    if f["near_city"] and f["near_km"]:
        out.append(f"до {f['near_km']} км от: {f['near_city']}")
    if f["words_all"]:
        out.append("есть: " + ", ".join(f["words_all"]))
    if f["words_any"]:
        out.append("любое из: " + ", ".join(f["words_any"]))
    return " · ".join(out)
