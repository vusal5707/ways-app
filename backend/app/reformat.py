"""Пересборка готового ролика под другие форматы кадра: 9:16 (TikTok, Reels, Shorts), 1:1 и 4:5 (ленты),
16:9 (YouTube).

Два способа вписать кадр:
- crop — заполнить кадр целиком, лишнее обрезать. Куда сдвинуть окно обрезки, решает «умная» обрезка: по
  нескольким кадрам ищется полоса, где больше всего деталей и движения (обычно там человек или товар).
- blur — показать кадр целиком, а пустые поля закрыть размытой копией того же видео.

Логотип и субтитры берутся из «Моего стиля». Каждый формат — отдельный ролик в библиотеке, связанный
с исходником через params.source_id."""
from __future__ import annotations

import json
import math
from decimal import Decimal
from pathlib import Path

from . import budget, media_tools, style, transcribe
from .jobs import Context, JobError
from .models import Generation, SpendEntry, now
from .storage import get_storage
from .store import get_key

ENDPOINT = "ways/reformat"

# формат → (ширина, высота, для чего)
FORMATS: dict[str, tuple[int, int, str]] = {
    "9:16": (1080, 1920, "TikTok, Reels, Shorts"),
    "1:1": (1080, 1080, "лента Instagram и Facebook"),
    "4:5": (1080, 1350, "лента Instagram"),
    "16:9": (1920, 1080, "YouTube, LinkedIn, X"),
}
FITS = ("crop", "blur")
FOCUS = ("auto", "center", "start", "end")
VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv")


# ------------------------------------------------------------------ формат исходника

def aspect_name(width: int, height: int) -> str:
    """Ближайший известный формат (с допуском 3%) или сокращённая дробь вроде 21:9."""
    if not width or not height:
        return ""
    ratio = width / height
    for name, (w, h, _) in FORMATS.items():
        if abs(ratio - w / h) / (w / h) < 0.03:
            return name
    g = math.gcd(width, height)
    w, h = width // g, height // g
    if w > 50 or h > 50:
        return f"{ratio:.2f}:1"
    return f"{w}:{h}"


def source_file(gen: Generation) -> dict | None:
    """Файл для пересборки: исходник без логотипа (kind=original), если он есть, иначе само видео.
    С «чистого» файла логотип ставится заново уже в нужном месте нового кадра."""
    files = gen.files or []
    return next((f for f in files if f.get("kind") == "original"), None) or \
        next((f for f in files if f.get("kind") == "video"), None)


# ------------------------------------------------------------------ умная обрезка

def best_window(profile: list[float], window: int) -> float:
    """Положение окна обрезки (0 — начало, 1 — конец), в котором больше всего «интересного».
    Лёгкое притяжение к центру: при равных условиях кадр режется по центру."""
    n = len(profile)
    if window >= n or n == 0:
        return 0.5
    slack = n - window
    total = sum(profile) or 1.0
    prefix = [0.0]
    for v in profile:
        prefix.append(prefix[-1] + v)
    best, best_x = -1.0, slack / 2
    for x in range(slack + 1):
        share = (prefix[x + window] - prefix[x]) / total
        centered = 1 - abs(x - slack / 2) / (slack / 2 or 1)
        score = share + 0.04 * centered
        if score > best:
            best, best_x = score, x
    return round(best_x / slack, 3)


def energy_profile(frames: list[bytes], width: int, height: int, axis: str) -> list[float]:
    """Сумма деталей (перепады яркости) и движения (разница с прошлым кадром) по столбцам (axis=x)
    или строкам (axis=y). Кадры — серые, 1 байт на пиксель."""
    size = width if axis == "x" else height
    out = [0.0] * size
    prev = None
    for frame in frames:
        if len(frame) < width * height:
            continue
        for y in range(height):
            row = frame[y * width:(y + 1) * width]
            prev_row = prev[y * width:(y + 1) * width] if prev is not None else None
            for x in range(width - 1):
                v = abs(row[x + 1] - row[x])
                if y + 1 < height:
                    v += abs(frame[(y + 1) * width + x] - row[x])
                if prev_row is not None:
                    v += 2 * abs(row[x] - prev_row[x])
                out[x if axis == "x" else y] += v
        prev = frame
    return out


async def smart_focus(src: Path, info: media_tools.Probe, target_w: int, target_h: int) -> float:
    """Куда сдвинуть окно обрезки: 0…1 вдоль той стороны, которая обрезается."""
    if not info.width or not info.height:
        return 0.5
    src_ratio, dst_ratio = info.width / info.height, target_w / target_h
    if abs(src_ratio - dst_ratio) < 0.01:
        return 0.5
    axis = "x" if src_ratio > dst_ratio else "y"
    # маленькие серые кадры: 160 точек по длинной стороне, 8 кадров на весь ролик
    if info.width >= info.height:
        aw, ah = 160, max(2, round(160 * info.height / info.width / 2) * 2)
    else:
        ah, aw = 160, max(2, round(160 * info.width / info.height / 2) * 2)
    count = 8
    fps = count / max(info.duration, 1.0)
    proc_out = await media_tools.run_bytes(
        "ffmpeg", "-v", "error", "-i", str(src), "-vf", f"fps={fps:.4f},scale={aw}:{ah},format=gray",
        "-frames:v", str(count), "-f", "rawvideo", "-", timeout=300)
    frame_size = aw * ah
    frames = [proc_out[i:i + frame_size] for i in range(0, len(proc_out) - frame_size + 1, frame_size)]
    if not frames:
        return 0.5
    profile = energy_profile(frames, aw, ah, axis)
    # ширина окна обрезки в точках анализа
    window = round(ah * dst_ratio) if axis == "x" else round(aw / dst_ratio)
    return best_window(profile, window)


# ------------------------------------------------------------------ ffmpeg

def frame_filter(fit: str, width: int, height: int, focus: float) -> str:
    """[0:v] → [v0] нужного размера."""
    if fit == "blur":
        bw, bh = max(2, width // 4 // 2 * 2), max(2, height // 4 // 2 * 2)
        return (f"[0:v]split[a][b];[a]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
                f"boxblur=12:2,eq=brightness=-0.06,scale={width}:{height},setsar=1[bg];"
                f"[b]scale={width}:{height}:force_original_aspect_ratio=decrease,setsar=1[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2[v0]")
    f = max(0.0, min(1.0, focus))
    return (f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height}:(iw-ow)*{f:.3f}:(ih-oh)*{f:.3f},setsar=1[v0]")


def subtitle_style(sub: dict, height: int) -> dict:
    """Размер шрифта задан для вертикали 1920 по высоте; в низком кадре буквы уменьшаем, но не меньше 65%."""
    scale = max(0.65, min(1.0, height / 1920))
    return {**sub, "size": max(24, round(sub["size"] * scale)), "outline": max(0, round(sub["outline"] * scale))}


async def render(src: Path, out: Path, width: int, height: int, fit: str, focus: float, has_audio: bool,
                 logo: Path | None = None, logo_config: dict | None = None, subtitles: Path | None = None) -> Path:
    chain = frame_filter(fit, width, height, focus)
    last = "v0"
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(src)]
    if logo is not None and logo_config is not None:
        args += ["-i", str(logo)]
        chain += ";" + style.logo_filter(logo_config, last, 1, "vl", width, height)
        last = "vl"
    if subtitles is not None:
        chain += f";[{last}]{media_tools.ass_filter(subtitles)}[vs]"
        last = "vs"
    chain += f";[{last}]format=yuv420p[vout]"
    args += ["-filter_complex", chain, "-map", "[vout]"]
    if has_audio:
        args += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "160k"]
    tmp = out.with_suffix(".part.mp4")
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-movflags", "+faststart", str(tmp)]
    await media_tools.run(*args, timeout=3600)
    tmp.replace(out)
    return out


# ------------------------------------------------------------------ задача

async def _transcript(ctx: Context, src: Path, duration: float) -> dict:
    cache = ctx.workdir / "transcript.json"
    if cache.is_file():
        return json.loads(cache.read_text())
    key = await get_key(ctx.session, "openai")
    if not key:
        raise JobError("Для субтитров нужен ключ OpenAI — добавьте его в админке или выключите субтитры")
    cost = transcribe.cost(duration)
    error = await budget.check(ctx.session, cost)
    if error:
        raise JobError(error)
    await ctx.update("Распознаю речь для субтитров", 5)
    try:
        result = await transcribe.transcribe_video(key, src, ctx.workdir, duration)
    except transcribe.TranscribeError as exc:
        raise JobError(str(exc)) from exc
    ctx.job.cost = Decimal(ctx.job.cost or 0) + cost
    ctx.session.add(SpendEntry(user_id=ctx.job.user_id, service="openai", model=transcribe.MODEL, amount=cost,
                               note=f"субтитры для форматов, задача {ctx.job.id}"))
    cache.write_text(json.dumps(result, ensure_ascii=False))
    await ctx.update("Речь распознана", 15)
    return result


async def run(ctx: Context) -> None:
    job, opts = ctx.job, ctx.job.options or {}
    storage = get_storage()
    source = await ctx.session.get(Generation, opts.get("generation_id") or "")
    if source is None or source.user_id != job.user_id:
        raise JobError("Исходный ролик удалён")
    file = source_file(source)
    if file is None:
        raise JobError("У исходного ролика нет видеофайла")
    try:
        src = storage.path(file["key"])
    except ValueError as exc:
        raise JobError("Файл исходного ролика не найден") from exc
    if not src.is_file():
        raise JobError("Файл исходного ролика не найден")
    info = await media_tools.probe(src)
    formats = [f for f in opts.get("formats") or [] if f in FORMATS]
    if not formats:
        raise JobError("Не выбраны форматы")
    fit = opts.get("fit") if opts.get("fit") in FITS else "blur"
    focus_mode = opts.get("focus") if opts.get("focus") in FOCUS else "auto"

    brand = await style.load(ctx.session, job.user_id, opts.get("style_id"))
    logo = brand.logo_path("studio") if opts.get("logo", True) else None
    words: list[dict] = []
    if opts.get("subtitles") and info.has_audio:
        words = (await _transcript(ctx, src, info.duration))["words"]

    rendered: dict = dict((job.state or {}).get("rendered") or {})
    for index, name in enumerate(formats):
        if name in rendered:
            continue
        width, height, _ = FORMATS[name]
        base = 20 + 78 * index / len(formats)
        await ctx.update(f"Собираю {name} ({index + 1} из {len(formats)})", base)
        if fit == "crop":
            focus = {"center": 0.5, "start": 0.0, "end": 1.0}.get(focus_mode)
            if focus is None:
                try:
                    focus = await smart_focus(src, info, width, height)
                except media_tools.MediaError:
                    focus = 0.5  # анализ не удался — режем по центру
        else:
            focus = 0.5
        subs = None
        if words:
            subs = ctx.workdir / f"{name.replace(':', 'x')}.ass"
            subs.write_text(media_tools.build_ass(words, 0, info.duration or 3600,
                                                  style=subtitle_style(brand.subtitles, height),
                                                  width=width, height=height), encoding="utf-8")
        gen = Generation(user_id=job.user_id, endpoint_id=ENDPOINT, model_title=f"Формат {name}",
                         category="video", prompt=source.prompt, status="completed", ai_label=source.ai_label,
                         params={"source_id": source.id, "aspect": name, "width": width, "height": height,
                                 "fit": fit, "focus": focus, "subtitles": bool(subs), "logo": logo is not None},
                         job_id=job.id, run_id=job.run_id)
        ctx.session.add(gen)
        await ctx.session.flush()
        key = f"generations/{job.user_id}/{gen.id}-0.mp4"
        try:
            await render(src, storage.path(key), width, height, fit, focus, info.has_audio,
                         logo=logo, logo_config=brand.config if logo else None, subtitles=subs)
        except media_tools.MediaError as exc:
            await ctx.session.rollback()
            raise JobError(f"ffmpeg: {exc}") from exc
        gen.files = [{"key": key, "kind": "video"}]
        gen.finished_at = now()
        rendered[name] = gen.id
        await ctx.update(rendered=rendered)
    job.result = {"source_id": source.id, "source_aspect": aspect_name(info.width, info.height),
                  "generations": rendered, "subtitles": bool(words),
                  "note": "" if words or not opts.get("subtitles") else "В ролике нет звука — субтитры не добавлены"}
    await ctx.update("Готово", 100)
