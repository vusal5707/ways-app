"""Клиент Higgsfield API: отправка запроса, статус, отмена. Ключ в формате «KEY_ID:KEY_SECRET»."""
from __future__ import annotations

import httpx

from .config import settings

TERMINAL = {"completed", "failed", "nsfw", "canceled"}


class HiggsfieldError(Exception):
    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _headers(key: str) -> dict:
    return {"Authorization": f"Key {key.strip()}", "Content-Type": "application/json", "User-Agent": "ways-app"}


def _error(resp: httpx.Response) -> HiggsfieldError:
    try:
        body = resp.json()
        detail = body.get("detail") or body.get("error") or body.get("message") or body
    except ValueError:
        detail = resp.text[:300]
    retryable = resp.status_code in (408, 409, 425, 429) or resp.status_code >= 500
    return HiggsfieldError(f"Higgsfield {resp.status_code}: {detail}", retryable=retryable)


async def submit(key: str, endpoint_id: str, params: dict, idempotency_key: str) -> dict:
    url = f"{settings.higgsfield_api_url.rstrip('/')}/{endpoint_id.strip('/')}"
    headers = _headers(key) | {"Idempotency-Key": idempotency_key}
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, headers=headers, json=params)
    except httpx.HTTPError as exc:
        raise HiggsfieldError(f"Нет связи с Higgsfield: {exc}", retryable=True) from exc
    if resp.status_code >= 400:
        raise _error(resp)
    return resp.json()


async def status(key: str, status_url: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(status_url, headers=_headers(key))
    except httpx.HTTPError as exc:
        raise HiggsfieldError(f"Нет связи с Higgsfield: {exc}", retryable=True) from exc
    if resp.status_code >= 400:
        raise _error(resp)
    return resp.json()


async def cancel(key: str, request_id: str) -> bool:
    url = f"{settings.higgsfield_api_url.rstrip('/')}/requests/{request_id}/cancel"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(url, headers=_headers(key))
    return resp.status_code in (200, 202)


async def check_key(key: str) -> tuple[bool, str]:
    """Проверка ключа: запрос статуса несуществующей задачи. 401/403 — ключ неверный, 404 — ключ принят."""
    if ":" not in key:
        return False, "Ключ должен быть в виде KEY_ID:KEY_SECRET"
    url = f"{settings.higgsfield_api_url.rstrip('/')}/requests/00000000-0000-0000-0000-000000000000/status"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(url, headers=_headers(key))
    except httpx.HTTPError as exc:
        return False, f"Нет связи с Higgsfield: {exc}"
    if resp.status_code in (401, 403):
        return False, "Higgsfield отклонил ключ"
    if resp.status_code >= 500:
        return False, f"Higgsfield недоступен ({resp.status_code})"
    return True, "Ключ принят"


def outputs(data: dict) -> list[tuple[str, str]]:
    """(url, вид) из ответа completed: видео, картинки, звук."""
    result: list[tuple[str, str]] = []
    video = data.get("video")
    if isinstance(video, dict) and video.get("url"):
        result.append((video["url"], "video"))
    for item in data.get("videos") or []:
        if isinstance(item, dict) and item.get("url"):
            result.append((item["url"], "video"))
    for item in data.get("images") or []:
        if isinstance(item, dict) and item.get("url"):
            result.append((item["url"], "image"))
    image = data.get("image")
    if isinstance(image, dict) and image.get("url"):
        result.append((image["url"], "image"))
    audio = data.get("audio")
    if isinstance(audio, dict) and audio.get("url"):
        result.append((audio["url"], "audio"))
    seen, unique = set(), []
    for url, kind in result:
        if url not in seen:
            seen.add(url)
            unique.append((url, kind))
    return unique
