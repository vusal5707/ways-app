"""Скачивание видео по ссылке через yt-dlp: YouTube, VK, Rutube, TikTok и сотни других сайтов.

YouTube часто не отдаёт видео серверам из дата-центров («подтвердите, что вы не бот»). Тогда помогают cookies
из браузера (файл cookies.txt) и/или прокси — оба задаются в админке, раздел «Ключи»."""
from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

MAX_HEIGHT = 1080


class DownloadError(Exception):
    pass


def _opts(cookies: str | None, proxy: str | None) -> tuple[dict, str | None]:
    opts: dict = {"quiet": True, "no_warnings": True, "noplaylist": True, "noprogress": True,
                  "socket_timeout": 30, "retries": 5, "fragment_retries": 5}
    cookie_path = None
    if cookies:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
        tmp.write(cookies if cookies.lstrip().startswith("#") else "# Netscape HTTP Cookie File\n" + cookies)
        tmp.close()
        cookie_path = tmp.name
        opts["cookiefile"] = cookie_path
    if proxy:
        opts["proxy"] = proxy.strip()
    return opts, cookie_path


def _friendly(exc: Exception) -> str:
    text = str(exc)
    if "Sign in to confirm" in text or "not a bot" in text:
        return ("YouTube не отдаёт видео серверу. Добавьте cookies YouTube или прокси в админке "
                "(раздел «Ключи») либо загрузите файл.")
    if "Private video" in text or "members-only" in text:
        return "Видео закрыто или только для подписчиков"
    if "Unsupported URL" in text:
        return "Этот сайт не поддерживается — загрузите файл"
    return text.replace("ERROR: ", "")[:400]


def _info(url: str, cookies: str | None, proxy: str | None) -> dict:
    import yt_dlp
    opts, cookie_path = _opts(cookies, proxy)
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(url, download=False) or {}
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(_friendly(exc)) from exc
    finally:
        if cookie_path:
            Path(cookie_path).unlink(missing_ok=True)


def _download(url: str, target: Path, cookies: str | None, proxy: str | None, max_bytes: int,
              progress: dict) -> Path:
    import yt_dlp
    opts, cookie_path = _opts(cookies, proxy)

    def hook(d: dict) -> None:
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        if total:
            progress["ratio"] = min(1.0, (d.get("downloaded_bytes") or 0) / total)

    opts |= {
        "format": f"bv*[height<={MAX_HEIGHT}][ext=mp4]+ba[ext=m4a]/bv*[height<={MAX_HEIGHT}]+ba/b[height<={MAX_HEIGHT}]/b",
        "merge_output_format": "mp4", "outtmpl": str(target.with_suffix("")) + ".%(ext)s",
        "max_filesize": max_bytes, "progress_hooks": [hook],
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
    except Exception as exc:  # noqa: BLE001
        raise DownloadError(_friendly(exc)) from exc
    finally:
        if cookie_path:
            Path(cookie_path).unlink(missing_ok=True)
    found = sorted(p for p in target.parent.glob(target.stem + ".*") if not p.name.endswith((".part", ".ytdl")))
    if not found:
        raise DownloadError("Видео не скачалось (возможно, больше допустимого размера)")
    if found[0] != target:
        found[0].replace(target)
    return target


async def info(url: str, cookies: str | None = None, proxy: str | None = None) -> dict:
    data = await asyncio.to_thread(_info, url, cookies, proxy)
    return {"title": data.get("title") or "", "duration": float(data.get("duration") or 0),
            "is_live": bool(data.get("is_live"))}


async def download(url: str, target: Path, cookies: str | None = None, proxy: str | None = None,
                   max_bytes: int = 4 * 1024**3, on_progress=None) -> Path:
    progress: dict = {"ratio": 0.0}
    task = asyncio.create_task(asyncio.to_thread(_download, url, target, cookies, proxy, max_bytes, progress))
    while not task.done():
        await asyncio.wait({task}, timeout=5)
        if on_progress and not task.done():
            await on_progress(progress["ratio"])
    return task.result()
