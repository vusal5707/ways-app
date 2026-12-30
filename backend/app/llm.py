"""Claude, GPT и Gemini через официальные SDK. Для каждой задачи в админке выбираются провайдер, модель
и запасной вариант на случай сбоя."""
from __future__ import annotations

import base64
import logging
from dataclasses import dataclass

import anthropic
import openai
from google import genai
from google.genai import types as genai_types
from sqlalchemy.ext.asyncio import AsyncSession

from .models import SpendEntry
from .store import LLM_TASKS, get_key, get_setting

log = logging.getLogger(__name__)

PROVIDERS = ("anthropic", "openai", "gemini")


class LLMError(Exception):
    pass


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    used_fallback: bool = False


def image_type(data: bytes) -> str:
    """Тип картинки по первым байтам: расширению и заголовкам чужого сайта не верим."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return ""


def _b64(data: bytes) -> str:
    return base64.standard_b64encode(data).decode()


async def _anthropic(key: str, model: str, system: str, prompt: str, images: list[bytes] | None = None) -> str:
    client = anthropic.AsyncAnthropic(api_key=key)
    content = [{"type": "image", "source": {"type": "base64", "media_type": image_type(x), "data": _b64(x)}}
               for x in images or []] + [{"type": "text", "text": prompt}]
    try:
        resp = await client.beta.messages.create(
            model=model, max_tokens=16000, system=system,
            messages=[{"role": "user", "content": content if images else prompt}],
            # если модель откажет по правилам безопасности, сервер сам повторит запрос на запасной модели
            betas=["server-side-fallback-2026-07-01"], extra_body={"fallbacks": "default"},
        )
    except anthropic.AuthenticationError as exc:
        raise LLMError("Claude: ключ не принят") from exc
    except anthropic.NotFoundError as exc:
        raise LLMError(f"Claude: модель {model} не найдена") from exc
    except anthropic.RateLimitError as exc:
        raise LLMError("Claude: превышен лимит запросов") from exc
    except anthropic.APIStatusError as exc:
        raise LLMError(f"Claude: ошибка {exc.status_code}: {exc.message}") from exc
    except anthropic.APIConnectionError as exc:
        raise LLMError("Claude: нет связи") from exc
    if resp.stop_reason == "refusal":
        raise LLMError("Claude отказался выполнять запрос")
    return "".join(b.text for b in resp.content if b.type == "text").strip()


async def _openai(key: str, model: str, system: str, prompt: str, images: list[bytes] | None = None) -> str:
    client = openai.AsyncOpenAI(api_key=key)
    content = [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:{image_type(x)};base64,{_b64(x)}"}} for x in images or []]
    try:
        resp = await client.chat.completions.create(
            model=model, messages=[{"role": "system", "content": system},
                                   {"role": "user", "content": content if images else prompt}])
    except openai.AuthenticationError as exc:
        raise LLMError("GPT: ключ не принят") from exc
    except openai.NotFoundError as exc:
        raise LLMError(f"GPT: модель {model} не найдена") from exc
    except openai.RateLimitError as exc:
        raise LLMError("GPT: превышен лимит запросов") from exc
    except openai.APIStatusError as exc:
        raise LLMError(f"GPT: ошибка {exc.status_code}") from exc
    except openai.APIConnectionError as exc:
        raise LLMError("GPT: нет связи") from exc
    return (resp.choices[0].message.content or "").strip() if resp.choices else ""


async def _gemini(key: str, model: str, system: str, prompt: str, images: list[bytes] | None = None) -> str:
    client = genai.Client(api_key=key)
    parts = [genai_types.Part.from_bytes(data=x, mime_type=image_type(x)) for x in images or []] + [prompt]
    try:
        resp = await client.aio.models.generate_content(
            model=model, contents=parts if images else prompt, config=genai_types.GenerateContentConfig(system_instruction=system))
    except Exception as exc:  # noqa: BLE001 — у SDK Gemini разные классы ошибок
        raise LLMError(f"Gemini: {str(exc)[:300]}") from exc
    return (resp.text or "").strip()


CALL = {"anthropic": _anthropic, "openai": _openai, "gemini": _gemini}


async def run(session: AsyncSession, provider: str, model: str, system: str, prompt: str,
              images: list[bytes] | None = None) -> str:
    if provider not in CALL:
        raise LLMError("Неизвестный провайдер ИИ")
    if not model:
        raise LLMError("Не выбрана модель — задайте её в админке, раздел «Модели ИИ»")
    key = await get_key(session, provider)
    if not key:
        raise LLMError(f"Нет ключа для {provider} — добавьте его в админке, раздел «Ключи»")
    return await CALL[provider](key, model, system, prompt, images)


async def ask(session: AsyncSession, task: str, system: str, prompt: str, user_id: int | None = None,
              images: list[bytes] | None = None) -> LLMResult:
    """Запрос по настройкам задачи: основная модель, при ошибке — запасная."""
    if task not in LLM_TASKS:
        raise LLMError("Неизвестная задача")
    conf = (await get_setting(session, "llm")).get(task, {})
    attempts = [(conf.get("provider"), conf.get("model"), False)]
    if conf.get("fallback_provider") and conf.get("fallback_model"):
        attempts.append((conf["fallback_provider"], conf["fallback_model"], True))
    errors = []
    for provider, model, fallback in attempts:
        try:
            text = await run(session, provider, model, system, prompt, images)
        except LLMError as exc:
            errors.append(str(exc))
            log.warning("ИИ %s/%s: %s", provider, model, exc)
            continue
        session.add(SpendEntry(user_id=user_id, service=provider, model=model, amount=0, note=f"задача: {task}"))
        await session.commit()
        return LLMResult(text=text, provider=provider, model=model, used_fallback=fallback)
    raise LLMError("; ".join(errors) or "ИИ не ответил")


async def list_models(provider: str, key: str) -> list[str]:
    """Список моделей провайдера — для выбора в админке и проверки ключа."""
    if provider == "anthropic":
        client = anthropic.AsyncAnthropic(api_key=key)
        return [m.id async for m in client.models.list()]
    if provider == "openai":
        client = openai.AsyncOpenAI(api_key=key)
        return sorted([m.id async for m in client.models.list()])
    if provider == "gemini":
        client = genai.Client(api_key=key)
        names = []
        async for m in await client.aio.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                names.append((m.name or "").removeprefix("models/"))
        return sorted(n for n in names if n)
    raise LLMError("Неизвестный провайдер ИИ")


async def check_key(provider: str, key: str) -> tuple[bool, str, list[str]]:
    try:
        models = await list_models(provider, key)
    except Exception as exc:  # noqa: BLE001
        return False, f"Ключ не работает: {str(exc)[:300]}", []
    return True, f"Ключ принят, доступно моделей: {len(models)}", models


PROMPT_SYSTEM = (
    "Ты помогаешь писать промпты для генерации коротких видео и картинок нейросетью. "
    "Пользователь даёт идею и название модели. Верни только готовый промпт на английском, без пояснений и кавычек: "
    "что в кадре, действие, движение камеры, свет, стиль, настроение. Не больше 900 символов. "
    "Не копируй чужие ролики и бренды, не добавляй реальных людей без просьбы пользователя."
)


async def improve_prompt(session: AsyncSession, idea: str, model_title: str, notes: list[str],
                         user_id: int | None) -> LLMResult:
    prompt = f"Модель: {model_title}\n"
    if notes:
        prompt += "Особенности модели:\n" + "\n".join(f"- {n}" for n in notes[:8]) + "\n"
    prompt += f"Идея пользователя:\n{idea.strip()}"
    return await ask(session, "prompt", PROMPT_SYSTEM, prompt, user_id=user_id)
