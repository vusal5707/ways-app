"""Хранилище файлов. Сейчас — диск сервера (MEDIA_DIR). Чтобы перейти на облако (R2/B2), достаточно
написать ещё один класс с теми же методами и выбрать его в get_storage()."""
from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

import httpx

from .config import settings

SAFE = re.compile(r"[^a-zA-Z0-9._-]")
MAX_DOWNLOAD = 2 * 1024**3  # 2 ГБ на файл


class LocalStorage:
    def __init__(self, root: str):
        self.root = Path(root)

    def path(self, key: str) -> Path:
        full = (self.root / key).resolve()
        if self.root.resolve() not in full.parents:
            raise ValueError("Недопустимый путь")
        return full

    def url(self, key: str) -> str:
        return "/media/" + key

    def public_url(self, key: str) -> str:
        return settings.public_base_url.rstrip("/") + self.url(key)

    def new_key(self, folder: str, filename: str) -> str:
        ext = Path(SAFE.sub("", filename)).suffix.lower()[:8] or ".bin"
        return f"{folder}/{uuid.uuid4().hex}{ext}"

    def save_bytes(self, key: str, data: bytes) -> str:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return key

    async def download(self, url: str, key: str) -> str:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        size = 0
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, read=300), follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                with open(tmp, "wb") as out:
                    async for chunk in resp.aiter_bytes(1024 * 256):
                        size += len(chunk)
                        if size > MAX_DOWNLOAD:
                            raise ValueError("Файл слишком большой")
                        out.write(chunk)
        os.replace(tmp, target)
        return key

    def delete(self, key: str) -> None:
        try:
            self.path(key).unlink(missing_ok=True)
        except ValueError:
            pass

    def usage(self) -> dict:
        try:
            st = os.statvfs(self.root)
        except OSError:
            return {"total": 0, "free": 0, "used_by_media": 0}
        used = 0
        for dirpath, _dirs, files in os.walk(self.root):
            for name in files:
                try:
                    used += os.path.getsize(os.path.join(dirpath, name))
                except OSError:
                    pass
        return {"total": st.f_blocks * st.f_frsize, "free": st.f_bavail * st.f_frsize, "used_by_media": used}


def get_storage() -> LocalStorage:
    return LocalStorage(settings.media_dir)
