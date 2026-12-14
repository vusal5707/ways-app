"""Распознавание речи с таймкодами слов (OpenAI whisper-1). Длинное видео режется на куски по 20 минут."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import openai

from . import media_tools

MODEL = "whisper-1"
PRICE_PER_MINUTE = Decimal("0.006")
CHUNK = 20 * 60


class TranscribeError(Exception):
    pass


async def transcribe_file(key: str, path: Path, language: str | None = None) -> dict:
    client = openai.AsyncOpenAI(api_key=key, timeout=600)
    try:
        with open(path, "rb") as f:
            resp = await client.audio.transcriptions.create(
                model=MODEL, file=f, response_format="verbose_json",
                timestamp_granularities=["word", "segment"], **({"language": language} if language else {}))
    except openai.AuthenticationError as exc:
        raise TranscribeError("OpenAI: ключ не принят") from exc
    except openai.RateLimitError as exc:
        raise TranscribeError("OpenAI: превышен лимит или кончились деньги на счёте") from exc
    except openai.APIStatusError as exc:
        raise TranscribeError(f"OpenAI: ошибка {exc.status_code}: {exc.message}"[:300]) from exc
    except openai.APIConnectionError as exc:
        raise TranscribeError("OpenAI: нет связи") from exc
    return {
        "language": getattr(resp, "language", "") or "",
        "words": [{"word": w.word, "start": float(w.start), "end": float(w.end)} for w in (resp.words or [])],
        "segments": [{"text": s.text.strip(), "start": float(s.start), "end": float(s.end)}
                     for s in (resp.segments or [])],
    }


def chunks(duration: float) -> list[tuple[float, float]]:
    out, start = [], 0.0
    while start < duration:
        out.append((start, min(CHUNK, duration - start)))
        start += CHUNK
    return out


def merge(parts: list[tuple[float, dict]]) -> dict:
    """Куски со сдвигом времени → одна расшифровка."""
    words, segments, language = [], [], ""
    for offset, part in parts:
        language = language or part.get("language", "")
        words += [{**w, "start": w["start"] + offset, "end": w["end"] + offset} for w in part.get("words", [])]
        segments += [{**s, "start": s["start"] + offset, "end": s["end"] + offset} for s in part.get("segments", [])]
    return {"language": language, "words": words, "segments": segments}


async def transcribe_video(key: str, src: Path, workdir: Path, duration: float, language: str | None = None,
                           done: dict | None = None, on_part=None) -> dict:
    """done — уже распознанные куски {offset: результат} из прошлого запуска (чтобы не платить дважды)."""
    done = dict(done or {})
    for offset, length in chunks(duration):
        if str(offset) in done:
            continue
        audio = await media_tools.extract_audio(src, workdir / f"audio-{int(offset)}.mp3", offset, length)
        try:
            done[str(offset)] = await transcribe_file(key, audio, language)
        finally:
            audio.unlink(missing_ok=True)
        if on_part:
            await on_part(done, length)
    return merge(sorted(((float(k), v) for k, v in done.items()), key=lambda x: x[0]))


def cost(seconds: float) -> Decimal:
    return (PRICE_PER_MINUTE * Decimal(str(round(seconds / 60, 3)))).quantize(Decimal("0.0001"))
