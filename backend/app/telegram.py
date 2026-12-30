"""Telegram Bot API напрямую через httpx (без сторонних библиотек)."""
from __future__ import annotations

import html
import json
from pathlib import Path

import httpx

API = "https://api.telegram.org"
VIDEO_LIMIT = 49 * 1024 * 1024  # боты отправляют файлы до 50 МБ


class TelegramError(Exception):
    pass


def esc(text: str) -> str:
    return html.escape(text or "", quote=False)


async def call(token: str, method: str, data: dict | None = None, files: dict | None = None,
               timeout: float = 30) -> dict | list | bool:
    url = f"{API}/bot{token}/{method}"
    payload = {}
    for k, v in (data or {}).items():
        if v is None:
            continue
        payload[k] = json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout + 10)) as client:
        try:
            if files:
                resp = await client.post(url, data=payload, files=files)
            else:
                resp = await client.post(url, data=payload)
        except httpx.HTTPError as exc:
            raise TelegramError(f"Telegram: нет связи ({exc.__class__.__name__})") from exc
    try:
        body = resp.json()
    except ValueError as exc:
        raise TelegramError(f"Telegram: ответ {resp.status_code}") from exc
    if not body.get("ok"):
        if resp.status_code == 401:
            raise TelegramError("Telegram: токен бота не принят")
        raise TelegramError(f"Telegram: {body.get('description') or resp.status_code}")
    return body.get("result")


async def check_key(token: str) -> tuple[bool, str]:
    try:
        me = await call(token, "getMe")
    except TelegramError as exc:
        return False, str(exc)
    return True, f"Бот @{me.get('username')} работает"


async def bot_username(token: str) -> str:
    me = await call(token, "getMe")
    return me.get("username") or ""


def keyboard(rows: list[list[tuple[str, str]]]) -> dict:
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


async def send_text(token: str, chat_id: str | int, text: str, markup: dict | None = None) -> dict:
    return await call(token, "sendMessage", {"chat_id": chat_id, "text": text[:4096], "parse_mode": "HTML",
                                             "reply_markup": markup, "link_preview_options": {"is_disabled": True}})


async def send_video(token: str, chat_id: str | int, path: Path | None, caption: str, markup: dict | None = None,
                     fallback_url: str = "") -> dict:
    """Ролик файлом; если файл больше 50 МБ или его нет — сообщение со ссылкой."""
    data = {"chat_id": chat_id, "caption": caption[:1024], "parse_mode": "HTML", "reply_markup": markup,
            "supports_streaming": "true"}
    if path and path.is_file() and path.stat().st_size <= VIDEO_LIMIT:
        with open(path, "rb") as fh:
            return await call(token, "sendVideo", data, files={"video": (path.name, fh, "video/mp4")}, timeout=120)
    text = caption + (f'\n\n<a href="{esc(fallback_url)}">Открыть ролик</a>' if fallback_url else "")
    return await send_text(token, chat_id, text, markup)


async def edit(token: str, chat_id: str | int, message_id: int, text: str, markup: dict | None = None,
               is_media: bool = True) -> None:
    """Меняет подпись под роликом (или текст сообщения, если ролик ушёл ссылкой)."""
    markup = markup or {"inline_keyboard": []}
    try:
        if is_media:
            await call(token, "editMessageCaption", {"chat_id": chat_id, "message_id": message_id,
                                                     "caption": text[:1024], "parse_mode": "HTML",
                                                     "reply_markup": markup})
        else:
            await call(token, "editMessageText", {"chat_id": chat_id, "message_id": message_id, "text": text[:4096],
                                                  "parse_mode": "HTML", "reply_markup": markup,
                                                  "link_preview_options": {"is_disabled": True}})
    except TelegramError as exc:
        if "message is not modified" not in str(exc):
            raise


async def download(token: str, file_id: str, dest: Path, limit: int = 5 * 1024 * 1024) -> None:
    info = await call(token, "getFile", {"file_id": file_id})
    path = info.get("file_path") if isinstance(info, dict) else None
    if not path or (info.get("file_size") or 0) > limit:
        raise TelegramError("Telegram: файл недоступен или слишком большой")
    async with httpx.AsyncClient(timeout=60) as client:
        try:
            async with client.stream("GET", f"{API}/file/bot{token}/{path}") as resp:
                if resp.status_code != 200:
                    raise TelegramError(f"Telegram: файл не скачался ({resp.status_code})")
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) > limit:  # размер в ответе Telegram бывает не указан
                        raise TelegramError("Telegram: файл слишком большой")
        except httpx.HTTPError as exc:  # в тексте ошибки httpx есть адрес с токеном, его не показываем
            raise TelegramError(f"Telegram: файл не скачался ({exc.__class__.__name__})") from None
    dest.write_bytes(body)


async def answer(token: str, callback_id: str, text: str = "") -> None:
    try:
        await call(token, "answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:200]})
    except TelegramError:
        pass


async def updates(token: str, offset: int, timeout: int = 25) -> list[dict]:
    return await call(token, "getUpdates", {"offset": offset, "timeout": timeout,
                                            "allowed_updates": ["message", "callback_query"]}, timeout=timeout)
