"""Страница товара или статьи → заголовок, текст, цена и картинки. Без внешних сервисов: читаем HTML,
метатеги Open Graph и разметку schema.org (её есть у большинства магазинов)."""
from __future__ import annotations

import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0 Safari/537.36")
SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "button", "iframe"}
BAD_IMAGE = re.compile(r"(logo|icon|sprite|favicon|avatar|banner|pixel|placeholder|blank|\.svg|\.gif)", re.I)


class ScrapeError(Exception):
    pass


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.title = ""
        self.images: list[str] = []
        self.ld: list[str] = []
        self.text: list[str] = []
        self._skip = 0
        self._in_title = False
        self._in_ld = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in SKIP_TAGS:
            self._skip += 1
        if tag == "title":
            self._in_title = True
        if tag == "meta":
            name = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if name and a.get("content"):
                self.meta.setdefault(name, a["content"])
        if tag == "img":
            src = a.get("data-src") or a.get("data-original") or a.get("src") or ""
            if not src and a.get("srcset"):
                src = a["srcset"].split(",")[-1].strip().split(" ")[0]
            if src and not src.startswith("data:"):
                self.images.append(src)
        if tag == "script" and "ld+json" in a.get("type", ""):
            self._in_ld = True

    def handle_endtag(self, tag):
        if tag in SKIP_TAGS and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if tag == "script":
            self._in_ld = False

    def handle_data(self, data):
        if self._in_ld:
            self.ld.append(data)
            return
        if self._in_title:
            self.title += data
        if not self._skip:
            text = " ".join(data.split())
            if len(text) > 2:
                self.text.append(text)


def _walk_ld(node, found: list[dict]) -> None:
    if isinstance(node, list):
        for item in node:
            _walk_ld(item, found)
    elif isinstance(node, dict):
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        if any(k in ("Product", "Article", "NewsArticle", "BlogPosting") for k in kinds):
            found.append(node)
        for key in ("@graph", "mainEntity"):
            if key in node:
                _walk_ld(node[key], found)


def _ld_images(node: dict) -> list[str]:
    image = node.get("image")
    items = image if isinstance(image, list) else [image]
    out = []
    for item in items:
        if isinstance(item, str):
            out.append(item)
        elif isinstance(item, dict) and item.get("url"):
            out.append(item["url"])
    return out


def _price(node: dict) -> str:
    offers = node.get("offers")
    offer = offers[0] if isinstance(offers, list) and offers else offers
    if isinstance(offer, dict):
        price = offer.get("price") or offer.get("lowPrice")
        if price:
            return f"{price} {offer.get('priceCurrency') or ''}".strip()
    return ""


def check_public(url: str) -> None:
    """Не даём ходить на внутренние адреса сервера (база, админ-порты)."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ScrapeError("Нужна ссылка вида https://…")
    try:
        infos = socket.getaddrinfo(parsed.hostname, None)
    except socket.gaierror as exc:
        raise ScrapeError("Сайт не найден") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ScrapeError("Ссылка ведёт во внутреннюю сеть")


def parse(html: str, base_url: str) -> dict:
    p = _Parser()
    p.feed(html)
    found: list[dict] = []
    for block in p.ld:
        try:
            _walk_ld(json.loads(block), found)
        except (json.JSONDecodeError, ValueError):
            continue
    ld = found[0] if found else {}
    images: list[str] = []
    for src in _ld_images(ld) + [p.meta.get("og:image", ""), p.meta.get("twitter:image", "")] + p.images:
        if not src or BAD_IMAGE.search(src):
            continue
        full = urljoin(base_url, src)
        if full not in images:
            images.append(full)
    text = "\n".join(p.text)
    return {
        "url": base_url,
        "title": (ld.get("name") or ld.get("headline") or p.meta.get("og:title") or p.title or "").strip()[:300],
        "description": (ld.get("description") or p.meta.get("og:description") or p.meta.get("description") or "")
        .strip()[:2000],
        "price": _price(ld),
        "brand": (ld.get("brand", {}).get("name") if isinstance(ld.get("brand"), dict) else ld.get("brand")) or "",
        "kind": "product" if ld.get("@type") == "Product" or "price" in p.meta.get("og:type", "") else "article",
        "text": text[:8000],
        "images": images[:20],
    }


async def fetch(url: str) -> dict:
    check_public(url)
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": UA,
                                     "Accept-Language": "ru,en;q=0.8"}) as client:
            resp = await client.get(url)
    except httpx.HTTPError as exc:
        raise ScrapeError(f"Сайт не открылся: {str(exc)[:200]}") from exc
    if resp.status_code >= 400:
        raise ScrapeError(f"Сайт ответил ошибкой {resp.status_code} — загрузите фото товара вручную")
    if "html" not in resp.headers.get("content-type", "html"):
        raise ScrapeError("По ссылке не страница сайта")
    check_public(str(resp.url))
    return parse(resp.text[:3_000_000], str(resp.url))


async def download_image(url: str, max_bytes: int = 15 * 1024**2) -> tuple[bytes, str] | None:
    """Картинка или None, если это не картинка, она крошечная или слишком большая."""
    try:
        check_public(url)
        async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": UA}) as client:
            resp = await client.get(url)
    except (httpx.HTTPError, ScrapeError):
        return None
    kind = resp.headers.get("content-type", "").split(";")[0].strip()
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}.get(kind)
    if resp.status_code >= 400 or not ext or len(resp.content) < 8_000 or len(resp.content) > max_bytes:
        return None
    return resp.content, ext
