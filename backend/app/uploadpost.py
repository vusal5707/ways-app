"""Upload-Post: одна отправка публикует ролик в TikTok, Instagram, YouTube и другие сети.
Документация: https://docs.upload-post.com/api/reference"""
from __future__ import annotations

import httpx

API = "https://api.upload-post.com/api"

# Площадки, которые показываем в интерфейсе (для видео)
PLATFORMS = {
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "youtube": "YouTube",
    "facebook": "Facebook",
    "x": "X",
    "threads": "Threads",
    "linkedin": "LinkedIn",
    "pinterest": "Pinterest",
    "bluesky": "Bluesky",
    "telegram": "Telegram-канал",
}

# Ограничения длины текста по площадкам
TEXT_LIMITS = {"tiktok": 2200, "instagram": 2200, "x": 280, "threads": 500, "bluesky": 300, "youtube_title": 100,
               "pinterest": 500}

FINAL = ("completed", "failed", "retryable", "not_found", "rejected", "withdrawn", "expired")


class UploadPostError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _headers(key: str) -> dict:
    return {"Authorization": f"Apikey {key}"}


def _error(resp: httpx.Response) -> UploadPostError:
    try:
        data = resp.json()
        detail = data.get("message") or data.get("error") or data.get("detail") or resp.text
    except ValueError:
        detail = resp.text
    if resp.status_code in (401, 403):
        return UploadPostError("Upload-Post: ключ не принят")
    return UploadPostError(f"Upload-Post {resp.status_code}: {str(detail)[:300]}",
                           retryable=resp.status_code in (408, 425, 429) or resp.status_code >= 500)


async def profiles(key: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.get(f"{API}/uploadposts/users", headers=_headers(key))
        except httpx.HTTPError as exc:
            raise UploadPostError(f"Upload-Post: нет связи ({exc.__class__.__name__})", retryable=True) from exc
    if resp.status_code != 200:
        raise _error(resp)
    return resp.json()


async def check_key(key: str) -> tuple[bool, str]:
    try:
        data = await profiles(key)
    except UploadPostError as exc:
        return False, str(exc)
    items = data.get("profiles") or []
    plan = data.get("plan") or ""
    return True, f"Ключ принят. Профилей: {len(items)}" + (f", тариф {plan}" if plan else "")


async def upload(key: str, payload: dict, idempotency_key: str) -> dict:
    """Асинхронная отправка: ответ приходит сразу, результат смотрим через status()."""
    headers = _headers(key) | {"Idempotency-Key": idempotency_key}
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=90)) as client:
        try:
            resp = await client.post(f"{API}/upload", headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise UploadPostError(f"Upload-Post: нет связи ({exc.__class__.__name__})", retryable=True) from exc
    if resp.status_code not in (200, 201, 202):
        raise _error(resp)
    return resp.json()


async def status(key: str, request_id: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        try:
            resp = await client.get(f"{API}/uploadposts/status", headers=_headers(key),
                                    params={"request_id": request_id})
        except httpx.HTTPError as exc:
            raise UploadPostError(f"Upload-Post: нет связи ({exc.__class__.__name__})", retryable=True) from exc
    if resp.status_code == 404:
        return {"status": "not_found", "results": []}
    if resp.status_code != 200:
        raise _error(resp)
    return resp.json()


def connected_accounts(profile: dict) -> dict[str, dict]:
    """Подключённые сети профиля: {platform: {name, reauth}}."""
    out = {}
    for platform, info in (profile.get("social_accounts") or {}).items():
        if not info:
            continue
        if isinstance(info, dict):
            name = info.get("handle") or info.get("display_name") or info.get("username") or ""
            out[platform] = {"name": name, "reauth": bool(info.get("reauth_required"))}
        else:
            out[platform] = {"name": str(info), "reauth": False}
    return out
