"""Общие шаги для роликов из нескольких сцен: запуск сцен в Higgsfield, ожидание, озвучка, склейка.

Сцены — обычные генерации (таблица generations, поле job_id): их отправляет и скачивает тот же воркер,
что и ручные генерации, а бюджет и цены считаются как обычно."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import openai
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from . import budget, media_tools
from .jobs import JobError
from .models import CatalogModel, Generation, SpendEntry
from .storage import get_storage
from .style import logo_filter

TTS_MODEL = "gpt-4o-mini-tts"
TTS_PRICE_PER_1K_CHARS = Decimal("0.015")
VOICES = ("alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse")
FAILED = ("failed", "nsfw", "canceled")


# ------------------------------------------------------------------ параметры модели

def _props(model: CatalogModel) -> dict:
    return (model.input_schema or {}).get("properties", {})


def image_field(model: CatalogModel) -> tuple[str, bool] | None:
    """Поле для стартового кадра: (имя, это список?). Предпочитаем image_url / start_image_url."""
    props = _props(model)
    for name in ("image_url", "start_image_url", "first_frame_url", "input_image", "image"):
        if name in props:
            return name, False
    for name, spec in props.items():
        if "image" in name and "end" not in name and "last" not in name and "mask" not in name:
            return name, spec.get("type") == "array"
    return None


def fit_duration(model: CatalogModel, seconds: float) -> int | None:
    """Ближайшая допустимая длительность сцены по схеме модели."""
    spec = _props(model).get("duration")
    if not spec:
        return None
    options = spec.get("enum")
    if options:
        values = []
        for v in options:
            try:
                values.append(int(float(v)))
            except (TypeError, ValueError):
                continue
        if values:
            return min(values, key=lambda v: (abs(v - seconds), v))
    low, high = spec.get("minimum", 3), spec.get("maximum", 15)
    return int(max(low, min(high, round(seconds))))


def scene_params(model: CatalogModel, prompt: str, image_url: str | None, seconds: float,
                 aspect: str = "9:16", extra: dict | None = None) -> dict:
    props = _props(model)
    params: dict = {"prompt": prompt}
    if image_url:
        field = image_field(model)
        if field is None:
            raise JobError(f"Модель {model.title} не принимает картинку — выберите модель «image to video»")
        name, is_list = field
        params[name] = [image_url] if is_list else image_url
    duration = fit_duration(model, seconds)
    if duration is not None:
        spec = props["duration"]
        params["duration"] = str(duration) if spec.get("type") == "string" else duration
    ratio = props.get("aspect_ratio")
    if ratio and (not ratio.get("enum") or aspect in ratio["enum"]):
        params["aspect_ratio"] = aspect
    for name, value in (extra or {}).items():
        if name in props:
            params[name] = value
    return params


async def get_model(session: AsyncSession, endpoint_id: str) -> CatalogModel:
    m = await session.get(CatalogModel, endpoint_id)
    if m is None or not m.enabled:
        raise JobError("Модель Higgsfield не найдена или выключена в каталоге")
    return m


# ------------------------------------------------------------------ сцены в Higgsfield

async def check_budget(session: AsyncSession, model: CatalogModel, params_list: list[dict]) -> Decimal:
    total = sum((budget.estimate(model, p) for p in params_list), Decimal(0))
    error = await budget.check(session, total)
    if error:
        raise JobError(error)
    return total


def queue_scene(session: AsyncSession, job, model: CatalogModel, params: dict, ai_label: bool,
                note: str = "") -> Generation:
    g = Generation(user_id=job.user_id, endpoint_id=model.endpoint_id, model_title=model.title,
                   category=model.category, prompt=str(params.get("prompt", ""))[:5000], params=params,
                   estimated_cost=budget.estimate(model, params), ai_label=ai_label, job_id=job.id,
                   preset_name=note[:100])
    session.add(g)
    return g


async def scenes_state(session: AsyncSession, ids: list[str]) -> tuple[list[Generation], bool, list[Generation]]:
    """(сцены по порядку, все ли закончены, неудачные)."""
    rows = {g.id: g for g in (await session.scalars(select(Generation).where(Generation.id.in_(ids)))).all()}
    gens = [rows[i] for i in ids if i in rows]
    if len(gens) != len(ids):
        raise JobError("Сцену удалили из библиотеки — запустите задачу заново")
    done = all(g.status not in budget.PENDING for g in gens)
    return gens, done, [g for g in gens if g.status in FAILED]


def scene_file(g: Generation, kind: str = "video") -> Path:
    for f in g.files or []:
        if f.get("kind") == kind:
            return get_storage().path(f["key"])
    raise JobError(f"Higgsfield не вернул {kind} для сцены")


# ------------------------------------------------------------------ озвучка

async def tts(key: str, text: str, out: Path, voice: str = "nova", instructions: str = "") -> Decimal:
    client = openai.AsyncOpenAI(api_key=key, timeout=300)
    try:
        resp = await client.audio.speech.create(model=TTS_MODEL, voice=voice if voice in VOICES else "nova",
                                                input=text[:4000], response_format="mp3",
                                                **({"instructions": instructions[:1000]} if instructions else {}))
    except openai.AuthenticationError as exc:
        raise JobError("OpenAI: ключ не принят") from exc
    except openai.APIStatusError as exc:
        raise JobError(f"Озвучка OpenAI: ошибка {exc.status_code}") from exc
    except openai.APIConnectionError as exc:
        raise JobError("Озвучка OpenAI: нет связи") from exc
    out.write_bytes(resp.content)
    return (TTS_PRICE_PER_1K_CHARS * Decimal(len(text)) / 1000).quantize(Decimal("0.0001"))


def spend(session: AsyncSession, job, service: str, model: str, amount: Decimal, note: str) -> None:
    job.cost = Decimal(job.cost or 0) + amount
    session.add(SpendEntry(user_id=job.user_id, service=service, model=model, amount=amount,
                           note=f"{note}, задача {job.id}"))


# ------------------------------------------------------------------ склейка

async def normalize(src: Path, out: Path, length: float | None = None, keep_audio: bool = False) -> Path:
    """Сцена → 1080×1920, 30 к/с; при keep_audio звук сцены сохраняется (иначе тишина нужной длины)."""
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    if length:
        args = args[:4] + ["-t", f"{length:.3f}"] + args[4:]
    vf = (f"[0:v]scale={media_tools.W}:{media_tools.H}:force_original_aspect_ratio=increase,"
          f"crop={media_tools.W}:{media_tools.H},fps=30,format=yuv420p,setsar=1[v]")
    args += ["-filter_complex", vf, "-map", "[v]"]
    info = await media_tools.probe(src)
    args += ["-map", "0:a:0" if keep_audio and info.has_audio else "1:a", "-shortest",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-ar", "44100", "-ac", "2",
             str(out)]
    await media_tools.run(*args, timeout=1800)
    return out


async def concat(parts: list[Path], out: Path) -> Path:
    listing = out.with_suffix(".txt")
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts))
    await media_tools.run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(listing),
                          "-c", "copy", str(out), timeout=1800)
    return out


async def finish(video: Path, out: Path, voice: Path | None = None, subtitles: Path | None = None,
                 voice_volume: float = 1.0, scene_volume: float = 0.15, style=None) -> Path:
    """Готовый ролик: видео + озвучка (звук сцен приглушён) + субтитры. С озвучкой длина ролика = длина
    озвучки: лишнее видео обрезается, а если видео короче — последний кадр держится до конца фразы.
    style — фирменный стиль (app/style.py): логотип поверх кадра, если он включён для роликов студии."""
    info = await media_tools.probe(video)
    length = info.duration
    if voice is not None:
        length = await media_tools.probe_audio(voice) + 0.6
    pad = max(0.0, length - info.duration)
    vf = f"[0:v]tpad=stop_mode=clone:stop_duration={pad:.3f}" if pad > 0.05 else "[0:v]null"
    vf += "[vp]"
    last = "vp"
    args = ["ffmpeg", "-y", "-v", "error", "-i", str(video)]
    voice_in = 1
    logo = style.logo_path("studio") if style is not None else None
    if logo is not None:
        args += ["-i", str(logo)]
        vf += ";" + logo_filter(style.config, last, 1, "vl", media_tools.W, media_tools.H)
        last, voice_in = "vl", 2
    if subtitles is not None:
        vf += f";[{last}]{media_tools.ass_filter(subtitles)}[vs]"
        last = "vs"
    vf += f";[{last}]null[v]"
    if voice is not None:
        args += ["-i", str(voice)]
        af = (f"[0:a]volume={scene_volume},apad[a0];[{voice_in}:a]volume={voice_volume},apad[a1];"
              f"[a0][a1]amix=inputs=2:duration=first:normalize=0[a]")
    else:
        af = "[0:a]apad[a]"
    args += ["-filter_complex", f"{vf};{af}", "-map", "[v]", "-map", "[a]", "-t", f"{length:.3f}",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "160k",
             "-movflags", "+faststart", str(out.with_suffix(".part.mp4"))]
    await media_tools.run(*args, timeout=1800)
    out.with_suffix(".part.mp4").replace(out)
    return out
