"""Нарезка длинного видео на короткие ролики.

Шаги: исходник (файл или ссылка) → распознавание речи с таймкодами → ИИ выбирает лучшие моменты →
ffmpeg режет каждый момент в 9:16 с субтитрами → ролики появляются в библиотеке."""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

from . import budget, llm, media_tools, style, transcribe, ytdl
from .jobs import Context, JobError
from .models import Generation, SpendEntry, now
from .storage import get_storage
from .store import get_key, get_setting

ENDPOINT = "ways/clips"
LAYOUTS = ("crop", "blur", "original")

SYSTEM = (
    "Ты монтажёр коротких вертикальных роликов (TikTok, Reels, Shorts). Тебе дают расшифровку длинного видео "
    "с таймкодами в секундах. Найди самые сильные самостоятельные моменты: яркая мысль, шутка, неожиданный факт, "
    "эмоция, совет, история с развязкой. Момент должен быть понятен без остального видео, начинаться с цепляющей "
    "фразы (не с середины мысли) и заканчиваться законченной мыслью. Не пересекай моменты между собой.\n"
    "Ответь только JSON без пояснений: {\"clips\": [{\"start\": число, \"end\": число, \"title\": \"короткий "
    "заголовок на языке видео\", \"hook\": \"первая фраза-крючок\", \"score\": число от 1 до 10, "
    "\"reason\": \"почему это зайдёт, одной фразой по-русски\"}]}"
)


def transcript_lines(segments: list[dict], limit_chars: int = 400_000) -> str:
    lines, size = [], 0
    for s in segments:
        line = f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}"
        size += len(line) + 1
        if size > limit_chars:
            break
        lines.append(line)
    return "\n".join(lines)


def parse_json(text: str) -> dict:
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise JobError("ИИ вернул ответ не в том формате — попробуйте ещё раз или смените модель в админке")
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise JobError("ИИ вернул неверный JSON — попробуйте ещё раз или смените модель в админке") from exc


def snap(clips: list[dict], words: list[dict], duration: float, min_len: float, max_len: float,
         count: int) -> list[dict]:
    """Границы — по словам (чтобы не резать посреди слова), длина в заданных пределах, без пересечений."""
    out: list[dict] = []
    for c in sorted(clips, key=lambda c: -float(c.get("score") or 0)):
        try:
            start, end = float(c["start"]), float(c["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if end <= start:
            continue
        # слово, внутри которого граница, или ближайшее за ней (для конца — перед ней)
        starts = [w["start"] for w in words if w["end"] > start]
        ends = [w["end"] for w in words if w["start"] < end]
        if starts:
            start = starts[0]
        if ends:
            end = ends[-1]
        start = max(0.0, start - 0.15)
        end = min(duration, end + 0.25)
        if end - start > max_len:
            # обрезаем по концу последнего слова в пределах max_len
            inside = [w["end"] for w in words if start < w["end"] <= start + max_len]
            end = inside[-1] + 0.1 if inside else start + max_len
        if end - start < min_len:
            end = min(duration, start + min_len)
            if end - start < min_len:
                start = max(0.0, end - min_len)
        if any(start < o["end"] and end > o["start"] for o in out):
            continue
        out.append({"start": round(start, 2), "end": round(end, 2),
                    "title": str(c.get("title") or "")[:200], "hook": str(c.get("hook") or "")[:300],
                    "score": max(1, min(10, int(float(c.get("score") or 5)))), "reason": str(c.get("reason") or "")[:300]})
        if len(out) >= count:
            break
    return out


async def _source(ctx: Context) -> Path:
    job, opts, state = ctx.job, ctx.job.options, ctx.job.state or {}
    storage = get_storage()
    if state.get("source_key"):
        path = storage.path(state["source_key"])
        if path.is_file():
            return path
    if opts.get("upload_key"):
        path = storage.path(opts["upload_key"])
        if not path.is_file():
            raise JobError("Загруженный файл не найден — загрузите его снова")
        await ctx.update("Файл получен", 5, source_key=opts["upload_key"])
        return path
    url = opts.get("url") or ""
    settings = await get_setting(ctx.session, "clips")
    cookies = await get_key(ctx.session, "youtube_cookies")
    proxy = await get_key(ctx.session, "download_proxy")
    await ctx.update("Проверяю ссылку", 1)
    try:
        meta = await ytdl.info(url, cookies, proxy)
    except ytdl.DownloadError as exc:
        raise JobError(str(exc)) from exc
    if meta["is_live"]:
        raise JobError("Это прямая трансляция — дождитесь её окончания")
    max_minutes = float(settings.get("max_minutes") or 180)
    if meta["duration"] and meta["duration"] > max_minutes * 60:
        raise JobError(f"Видео длиннее {int(max_minutes)} мин — лимит меняется в админке")
    if meta["title"] and not job.title:
        job.title = meta["title"][:300]
    target = ctx.workdir / "source.mp4"

    async def progress(ratio: float) -> None:
        await ctx.update(f"Скачиваю видео: {int(ratio * 100)}%", 2 + ratio * 18)

    try:
        await ytdl.download(url, target, cookies, proxy, int(float(settings.get("max_gb") or 4) * 1024**3), progress)
    except ytdl.DownloadError as exc:
        raise JobError(str(exc)) from exc
    key = f"jobs/{job.user_id}/{job.id}/source.mp4"
    await ctx.update("Видео скачано", 20, source_key=key)
    return target


async def _transcript(ctx: Context, src: Path, duration: float) -> dict:
    cache = ctx.workdir / "transcript.json"
    if cache.is_file():
        return json.loads(cache.read_text())
    key = await get_key(ctx.session, "openai")
    if not key:
        raise JobError("Для распознавания речи нужен ключ OpenAI — добавьте его в админке, раздел «Ключи»")
    cost = transcribe.cost(duration)
    error = await budget.check(ctx.session, cost)
    if error:
        raise JobError(error)
    parts_file = ctx.workdir / "transcript-parts.json"
    done = json.loads(parts_file.read_text()) if parts_file.is_file() else {}
    total = len(transcribe.chunks(duration))

    async def on_part(parts: dict, length: float) -> None:
        parts_file.write_text(json.dumps(parts, ensure_ascii=False))
        part_cost = transcribe.cost(length)
        ctx.job.cost = Decimal(ctx.job.cost or 0) + part_cost
        ctx.session.add(SpendEntry(user_id=ctx.job.user_id, service="openai", model=transcribe.MODEL,
                                   amount=part_cost, note=f"распознавание речи, задача {ctx.job.id}"))
        await ctx.update(f"Распознаю речь: {len(parts)} из {total}", 20 + 30 * len(parts) / total)

    await ctx.update("Распознаю речь", 20)
    try:
        result = await transcribe.transcribe_video(key, src, ctx.workdir, duration,
                                                   ctx.job.options.get("language") or None, done, on_part)
    except transcribe.TranscribeError as exc:
        raise JobError(str(exc)) from exc
    cache.write_text(json.dumps(result, ensure_ascii=False))
    parts_file.unlink(missing_ok=True)
    return result


async def _highlights(ctx: Context, transcript: dict, duration: float) -> list[dict]:
    state = ctx.job.state or {}
    if state.get("highlights"):
        return state["highlights"]
    opts = ctx.job.options
    count = int(opts.get("count") or 5)
    min_len, max_len = float(opts.get("min_seconds") or 15), float(opts.get("max_seconds") or 60)
    if not transcript["words"]:
        raise JobError("В видео не найдено речи — нарезка по смыслу невозможна")
    prompt = (f"Длительность видео: {duration:.0f} с. Нужно моментов: {count} (можно меньше, если сильных нет; "
              f"дай до {count * 2} кандидатов). Длина каждого: от {min_len:.0f} до {max_len:.0f} с.\n")
    if opts.get("instructions"):
        prompt += f"Пожелания автора: {str(opts['instructions'])[:1000]}\n"
    prompt += "\nРасшифровка:\n" + transcript_lines(transcript["segments"])
    await ctx.update("ИИ ищет лучшие моменты", 52)
    try:
        answer = await llm.ask(ctx.session, "clips", SYSTEM, prompt, user_id=ctx.job.user_id)
    except llm.LLMError as exc:
        raise JobError(str(exc)) from exc
    found = snap(parse_json(answer.text).get("clips") or [], transcript["words"], duration, min_len, max_len, count)
    if not found:
        raise JobError("ИИ не нашёл подходящих моментов — попробуйте другие пожелания или длину")
    await ctx.update(f"Найдено моментов: {len(found)}", 58, highlights=found)
    return found


async def run(ctx: Context) -> None:
    job, opts = ctx.job, ctx.job.options
    storage = get_storage()
    src = await _source(ctx)
    info = await media_tools.probe(src)
    if info.duration < 5:
        raise JobError("Видео слишком короткое")
    transcript = await _transcript(ctx, src, info.duration)
    highlights = await _highlights(ctx, transcript, info.duration)
    layout = opts.get("layout") if opts.get("layout") in LAYOUTS else "crop"
    rendered: list[str] = list((job.state or {}).get("rendered") or [])
    ai_label = bool(opts.get("ai_label", False))
    brand = await style.load(ctx.session, job.user_id, opts.get("style_id"))
    logo = brand.logo_path("studio")
    for index, clip in enumerate(highlights):
        if index < len(rendered):
            continue
        await ctx.update(f"Режу ролик {index + 1} из {len(highlights)}", 60 + 38 * index / len(highlights))
        length = clip["end"] - clip["start"]
        subs = None
        if opts.get("subtitles", True):
            subs = ctx.workdir / f"clip-{index}.ass"
            subs.write_text(media_tools.build_ass(transcript["words"], clip["start"], length,
                                                   style=brand.subtitles), encoding="utf-8")
        gen = Generation(user_id=job.user_id, endpoint_id=ENDPOINT, model_title="Нарезка", category="video",
                         prompt=(clip["title"] or clip["hook"])[:5000], status="completed", ai_label=ai_label,
                         params={**clip, "source": job.title or opts.get("url") or "файл", "layout": layout},
                         job_id=job.id, run_id=job.run_id)
        ctx.session.add(gen)
        await ctx.session.flush()
        key = f"generations/{job.user_id}/{gen.id}-0.mp4"
        try:
            await media_tools.cut(src, storage.path(key), clip["start"], length, layout, subs, info.has_audio,
                                  logo=logo, logo_config=brand.config)
        except media_tools.MediaError as exc:
            await ctx.session.rollback()
            raise JobError(f"ffmpeg: {exc}") from exc
        gen.files = [{"key": key, "kind": "video"}]
        gen.finished_at = now()
        rendered.append(gen.id)
        await ctx.update(rendered=rendered)
    job.result = {"clips": rendered, "duration": info.duration, "language": transcript.get("language", "")}
    if opts.get("upload_key") and not opts.get("keep_source"):
        storage.delete(opts["upload_key"])
    await ctx.update("Готово", 100)
