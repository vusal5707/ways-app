"""ffmpeg: длительность, звук для распознавания речи, нарезка в вертикаль с субтитрами.

Всё запускается как отдельные процессы (asyncio), поэтому воркер не замирает, пока ffmpeg работает."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import Path

W, H = 1080, 1920
FONT = "DejaVu Sans"


class MediaError(Exception):
    pass


async def run(*args: str, timeout: float = 3 * 3600) -> str:
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except TimeoutError as exc:
        proc.kill()
        await proc.wait()
        raise MediaError(f"{args[0]}: не уложился в {int(timeout)} с") from exc
    except asyncio.CancelledError:
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-3:]
        raise MediaError(f"{args[0]}: " + " | ".join(tail)[:500])
    return out.decode(errors="replace")


async def run_bytes(*args: str, timeout: float = 600) -> bytes:
    """Как run(), но возвращает сырой вывод (кадры для анализа)."""
    proc = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except (TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip().splitlines()[-3:]
        raise MediaError(f"{args[0]}: " + " | ".join(tail)[:500])
    return out


@dataclass
class Probe:
    duration: float
    width: int
    height: int
    has_audio: bool


async def probe(path: Path) -> Probe:
    out = await run("ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
                    "-of", "json", str(path), timeout=120)
    data = json.loads(out or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"), {})
    try:
        duration = float((data.get("format") or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    if not video:
        raise MediaError("В файле нет видео")
    return Probe(duration=duration, width=int(video.get("width") or 0), height=int(video.get("height") or 0),
                 has_audio=any(s.get("codec_type") == "audio" for s in streams))


async def extract_audio(src: Path, out: Path, start: float, length: float) -> Path:
    """Моно 16 кГц, 32 кбит/с: 20 минут ≈ 5 МБ — помещается в лимит API распознавания (25 МБ)."""
    await run("ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src),
              "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(out), timeout=1800)
    return out


# ------------------------------------------------------------------ субтитры

def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def group_words(words: list[dict], max_words: int = 3, max_gap: float = 0.6, max_len: float = 1.6) -> list[list[dict]]:
    """Короткие фразы по 1–3 слова, как в TikTok. Пауза или конец предложения начинают новую фразу."""
    groups: list[list[dict]] = []
    current: list[dict] = []
    for w in words:
        if current and (len(current) >= max_words or w["start"] - current[-1]["end"] > max_gap
                        or w["end"] - current[0]["start"] > max_len or re.search(r"[.!?…]$", current[-1]["word"])):
            groups.append(current)
            current = []
        current.append(w)
    if current:
        groups.append(current)
    return groups


DEFAULT_SUBTITLES = {
    "font": FONT, "size": 84, "bold": True, "uppercase": True, "color": "#FFFFFF", "highlight": "#FFE500",
    "highlight_mode": "color", "outline_color": "#000000", "outline": 6, "shadow": 2, "box": False,
    "box_color": "#000000", "box_opacity": 60, "position": "bottom", "offset": 27, "words": 3,
}


def build_ass(words: list[dict], offset: float, length: float, uppercase: bool | None = None,
              style: dict | None = None, width: int = W, height: int = H) -> str:
    """Субтитры ASS: короткие фразы, текущее слово подсвечено. style — раздел subtitles фирменного стиля
    (app/style.py); без него — белый текст с жёлтой подсветкой ниже середины кадра.
    words — слова всего видео; берутся те, что попали в отрезок [offset, offset+length].
    width/height — размер кадра (по умолчанию вертикаль 1080×1920)."""
    from .style import ass_style_line, word_markup  # style импортирует media_tools

    sub = style or DEFAULT_SUBTITLES
    upper = sub["uppercase"] if uppercase is None else uppercase
    inside = [w for w in words if w["end"] > offset and w["start"] < offset + length and w["word"].strip()]
    clip = [{"word": w["word"].strip(), "start": max(0.0, w["start"] - offset),
             "end": min(length, w["end"] - offset)} for w in inside]
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {width}", f"PlayResY: {height}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        ass_style_line(sub, width, height),
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for group in group_words(clip, max_words=int(sub["words"])):
        texts = [_escape(w["word"].upper() if upper else w["word"]) for w in group]
        group_end = group[-1]["end"]
        for i, w in enumerate(group):
            start = w["start"]
            end = group[i + 1]["start"] if i + 1 < len(group) else group_end
            if end <= start:
                end = start + 0.05
            body = " ".join(word_markup(t, sub, j == i) for j, t in enumerate(texts))
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(end)},Main,,0,0,0,,{body}")
    return "\n".join(lines) + "\n"


def ass_filter(path: Path) -> str:
    escaped = str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    return f"ass='{escaped}'"


# ------------------------------------------------------------------ нарезка

def video_filter(layout: str, subtitles: Path | None, logo_config: dict | None = None) -> str:
    """crop — заполнить кадр 9:16 по центру; blur — целиком по ширине на размытом фоне; original — как есть.
    logo_config — фирменный стиль, логотип приходит вторым входом (1:v)."""
    if layout == "original":
        chain = "[0:v]scale='min(1920,iw)':-2[v0]"
        last = "v0"
    elif layout == "blur":
        chain = (f"[0:v]split[a][b];[a]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
                 f"boxblur=10:2,scale={W}:{H}[bg];[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[v0]")
        last = "v0"
    else:
        chain = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}[v0]"
        last = "v0"
    if logo_config is not None and layout != "original":
        from .style import logo_filter
        chain += ";" + logo_filter(logo_config, last, 1, "vl", W, H)
        last = "vl"
    if subtitles is not None:
        chain += f";[{last}]{ass_filter(subtitles)}[v1]"
        last = "v1"
    chain += f";[{last}]format=yuv420p[vout]"
    return chain


async def cut(src: Path, out: Path, start: float, length: float, layout: str = "crop",
              subtitles: Path | None = None, has_audio: bool = True,
              logo: Path | None = None, logo_config: dict | None = None) -> Path:
    use_logo = logo is not None and logo_config is not None and layout != "original"
    args = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src)]
    if use_logo:
        args += ["-i", str(logo)]
    args += ["-filter_complex", video_filter(layout, subtitles, logo_config if use_logo else None),
             "-map", "[vout]"]
    if has_audio:
        args += ["-map", "0:a:0?", "-c:a", "aac", "-b:a", "128k"]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", "30", "-movflags", "+faststart",
             str(out)]
    tmp = out.with_suffix(".part.mp4")
    args[-1] = str(tmp)
    await run(*args, timeout=3600)
    tmp.replace(out)
    return out


async def thumbnail(src: Path, out: Path, at: float = 0.5) -> Path:
    await run("ffmpeg", "-y", "-v", "error", "-ss", f"{at:.3f}", "-i", str(src), "-frames:v", "1",
              "-vf", "scale=360:-2", "-q:v", "4", str(out), timeout=120)
    return out


async def probe_audio(path: Path) -> float:
    out = await run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path), timeout=60)
    try:
        return float((json.loads(out or "{}").get("format") or {}).get("duration") or 0)
    except ValueError:
        return 0.0
