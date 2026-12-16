"""Ролик-обзор из ссылки на товар или статью (или из своих фото с описанием).

Шаги: страница → текст и картинки; ИИ пишет сценарий из сцен; каждая сцена оживляется в Higgsfield
из картинки; озвучка OpenAI; склейка в 9:16 с субтитрами по словам."""
from __future__ import annotations

import json
from pathlib import Path

from . import llm, media_tools, production, scrape, transcribe
from . import style as brand_style
from .clips import parse_json
from .jobs import Context, JobError
from .models import Generation, now
from .storage import get_storage
from .store import get_key

ENDPOINT = "ways/link-video"
SCENE_SECONDS = 5
STYLES = {
    "review": "честный короткий обзор: что это, чем хорош, кому подойдёт, итог",
    "ad": "продающая реклама: сильный крючок, выгода, призыв к действию",
    "news": "новость или пересказ статьи: главное в первой фразе, 2–3 факта, вывод",
}

SYSTEM = (
    "Ты сценарист коротких вертикальных роликов (TikTok, Reels, Shorts). По данным страницы напиши сценарий "
    "с озвучкой. Первая фраза — крючок, который держит в первые 2 секунды. Пиши живо и просто, без канцелярита, "
    "только факты со страницы — ничего не выдумывай (цены, характеристики, обещания). Для каждой сцены выбери "
    "картинку по номеру из списка и опиши движение для нейросети, которая оживит эту картинку: что движется, "
    "камера, свет — на английском, 1–2 предложения, без текста и логотипов в кадре, товар не меняет форму.\n"
    "Ответь только JSON: {\"title\": \"название ролика\", \"caption\": \"подпись к публикации с 3–5 хэштегами\", "
    "\"scenes\": [{\"image\": номер картинки, \"prompt\": \"motion prompt in English\", "
    "\"voice\": \"текст озвучки этой сцены\"}]}"
)


async def _images(ctx: Context) -> tuple[dict, list[str]]:
    """Данные страницы и ключи картинок в хранилище (свои фото идут первыми)."""
    state, opts = ctx.job.state or {}, ctx.job.options
    if "page" in state:
        return state["page"], state["images"]
    storage = get_storage()
    page: dict = {"title": opts.get("title") or "", "description": opts.get("notes") or "", "text": "",
                  "price": "", "brand": "", "images": [], "kind": "product"}
    if opts.get("url"):
        await ctx.update("Читаю страницу", 3)
        try:
            page = {**page, **await scrape.fetch(opts["url"])}
        except scrape.ScrapeError as exc:
            if not opts.get("image_keys"):
                raise JobError(str(exc)) from exc
        if opts.get("notes"):
            page["description"] = f"{opts['notes']}\n{page.get('description', '')}".strip()
    images = [k for k in opts.get("image_keys") or [] if k.startswith(f"uploads/{ctx.job.user_id}/")]
    for url in page.get("images", []):
        if len(images) >= 6:
            break
        got = await scrape.download_image(url)
        if got is None:
            continue
        data, ext = got
        key = f"jobs/{ctx.job.user_id}/{ctx.job.id}/image-{len(images)}{ext}"
        storage.save_bytes(key, data)
        images.append(key)
    if not images:
        raise JobError("На странице не нашлось картинок товара — загрузите 1–6 фото вручную")
    if not ctx.job.title:
        ctx.job.title = (page.get("title") or "Ролик из ссылки")[:300]
    page.pop("images", None)
    await ctx.update(f"Картинок: {len(images)}", 10, page=page, images=images)
    return page, images


async def _script(ctx: Context, page: dict, images: list[str]) -> dict:
    state, opts = ctx.job.state or {}, ctx.job.options
    if state.get("script"):
        return state["script"]
    seconds = int(opts.get("seconds") or 30)
    scenes = max(2, min(8, round(seconds / SCENE_SECONDS)))
    words = int(seconds * 2.3)
    style = STYLES.get(opts.get("style") or "review", STYLES["review"])
    prompt = (f"Формат: {style}. Язык озвучки: {opts.get('language') or 'русский'}. Длительность ≈ {seconds} с, "
              f"сцен: {scenes}, вся озвучка ≈ {words} слов.\n")
    if opts.get("instructions"):
        prompt += f"Пожелания автора: {str(opts['instructions'])[:1000]}\n"
    prompt += (f"Картинок: {len(images)} (номера 0–{len(images) - 1}; первые — главные фото товара).\n\n"
               f"Страница: {page.get('url', '')}\nНазвание: {page.get('title', '')}\n"
               f"Бренд: {page.get('brand', '')}\nЦена: {page.get('price', '')}\n"
               f"Описание: {page.get('description', '')}\n\nТекст страницы:\n{page.get('text', '')[:6000]}")
    await ctx.update("ИИ пишет сценарий", 15)
    try:
        answer = await llm.ask(ctx.session, "link_video", SYSTEM, prompt, user_id=ctx.job.user_id)
    except llm.LLMError as exc:
        raise JobError(str(exc)) from exc
    data = parse_json(answer.text)
    out = []
    for s in (data.get("scenes") or [])[:8]:
        try:
            index = int(s.get("image", 0))
        except (TypeError, ValueError):
            index = 0
        if not str(s.get("prompt") or "").strip():
            continue
        out.append({"image": index if 0 <= index < len(images) else 0, "prompt": str(s["prompt"])[:900],
                    "voice": str(s.get("voice") or "").strip()[:600]})
    if not out:
        raise JobError("ИИ не написал сцены — попробуйте ещё раз или смените модель в админке")
    script = {"title": str(data.get("title") or ctx.job.title)[:200], "caption": str(data.get("caption") or "")[:2000],
              "scenes": out}
    await ctx.update("Сценарий готов", 20, script=script)
    return script


async def _scenes(ctx: Context, script: dict, images: list[str]) -> list[Generation] | None:
    """Запустить сцены и дождаться их. None — ещё идут."""
    state, opts = ctx.job.state or {}, ctx.job.options
    model = await production.get_model(ctx.session, opts["endpoint_id"])
    storage = get_storage()
    ai_label = bool(opts.get("ai_label", True))

    def params_for(scene: dict) -> dict:
        return production.scene_params(model, scene["prompt"], storage.public_url(images[scene["image"]]),
                                       SCENE_SECONDS, opts.get("aspect") or "9:16", {"sound": "off"})

    ids: list[str] = list(state.get("scene_ids") or [])
    if not ids:
        params = [params_for(s) for s in script["scenes"]]
        await production.check_budget(ctx.session, model, params)
        gens = [production.queue_scene(ctx.session, ctx.job, model, p, ai_label, "сцена") for p in params]
        await ctx.session.flush()
        await ctx.update(f"Higgsfield делает сцены: 0 из {len(gens)}", 25, scene_ids=[g.id for g in gens])
        return None
    gens, done, failed = await production.scenes_state(ctx.session, ids)
    ready = sum(1 for g in gens if g.status == "completed")
    if not done:
        await ctx.update(f"Higgsfield делает сцены: {ready} из {len(gens)}", 25 + 45 * ready / len(gens))
        return None
    if failed:
        retries = int(state.get("scene_retries") or 0)
        if retries >= 1:
            raise JobError(f"Higgsfield не сделал {len(failed)} сц.: {failed[0].error or failed[0].status}")
        for g in failed:
            scene = script["scenes"][ids.index(g.id)]
            new = production.queue_scene(ctx.session, ctx.job, model, params_for(scene), ai_label, "сцена")
            await ctx.session.flush()
            ids[ids.index(g.id)] = new.id
        await ctx.update("Повторяю неудачные сцены", None, scene_ids=ids, scene_retries=retries + 1)
        return None
    return gens


async def run(ctx: Context) -> int | None:
    opts = ctx.job.options
    if not await get_key(ctx.session, "higgsfield"):
        raise JobError("Нет ключа Higgsfield — добавьте его в админке, раздел «Ключи»")
    page, images = await _images(ctx)
    script = await _script(ctx, page, images)
    gens = await _scenes(ctx, script, images)
    if gens is None:
        return 15
    work = ctx.workdir
    voice_on = bool(opts.get("voice", True))
    voice_path: Path | None = None
    words: list[dict] = []
    text = " ".join(s["voice"] for s in script["scenes"] if s["voice"]).strip()
    if voice_on and text:
        key = await get_key(ctx.session, "openai")
        if not key:
            raise JobError("Для озвучки нужен ключ OpenAI — добавьте его или выключите озвучку")
        voice_path = work / "voice.mp3"
        words_file = work / "voice-words.json"
        if not voice_path.is_file():
            await ctx.update("Озвучиваю", 72)
            cost = await production.tts(key, text, voice_path, opts.get("voice_name") or "nova",
                                        opts.get("voice_style") or "")
            production.spend(ctx.session, ctx.job, "openai", production.TTS_MODEL, cost, "озвучка")
            await ctx.update()
        if opts.get("subtitles", True):
            if words_file.is_file():
                words = json.loads(words_file.read_text())
            else:
                await ctx.update("Готовлю субтитры", 78)
                try:
                    result = await transcribe.transcribe_file(key, voice_path, None)
                except transcribe.TranscribeError as exc:
                    raise JobError(str(exc)) from exc
                words = result["words"]
                words_file.write_text(json.dumps(words, ensure_ascii=False))
                length = await media_tools.probe_audio(voice_path)
                production.spend(ctx.session, ctx.job, "openai", transcribe.MODEL, transcribe.cost(length),
                                 "субтитры")
                await ctx.update()
    await ctx.update("Склеиваю ролик", 85)
    parts = []
    for i, g in enumerate(gens):
        parts.append(await production.normalize(production.scene_file(g), work / f"part-{i}.mp4"))
    joined = await production.concat(parts, work / "joined.mp4")
    brand = await brand_style.load(ctx.session, ctx.job.user_id, opts.get("style_id"))
    subs = None
    if words:
        subs = work / "subs.ass"
        total = max(await media_tools.probe_audio(voice_path) + 1, (await media_tools.probe(joined)).duration)
        subs.write_text(media_tools.build_ass(words, 0, total, style=brand.subtitles), encoding="utf-8")
    final = Generation(user_id=ctx.job.user_id, endpoint_id=ENDPOINT, model_title="Видео из ссылки",
                       category="video", prompt=script["title"], status="completed",
                       ai_label=bool(opts.get("ai_label", True)), job_id=ctx.job.id, run_id=ctx.job.run_id,
                       params={"caption": script["caption"], "url": opts.get("url") or "", "scenes": len(gens)})
    ctx.session.add(final)
    await ctx.session.flush()
    key = f"generations/{ctx.job.user_id}/{final.id}-0.mp4"
    out = get_storage().path(key)
    out.parent.mkdir(parents=True, exist_ok=True)
    await production.finish(joined, out, voice_path, subs, style=brand)
    final.files = [{"key": key, "kind": "video"}]
    final.finished_at = now()
    ctx.job.result = {"video": final.id, "caption": script["caption"], "title": script["title"]}
    await ctx.update("Готово", 100)
    return None
