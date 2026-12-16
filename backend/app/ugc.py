"""UGC-реклама: «живой человек» на телефон рассказывает о товаре.

Шаги: товар (ссылка или фото) → ИИ пишет реплики и описывает героя → лицо героя (своё фото или генерация
картинки в Higgsfield) → Seedance 2.0 по референсам «герой + товар» снимает ролик со звуком и речью
(до 15 с на кусок) → склейка кусков, субтитры по словам."""
from __future__ import annotations

import json
import math

from . import llm, media_tools, production, style, transcribe
from .clips import parse_json
from .jobs import Context, JobError
from .link_video import _images
from .models import Generation, now
from .storage import get_storage
from .store import get_key

ENDPOINT = "ways/ugc"
SEGMENT_MAX = 15
TONES = {
    "honest": "честный отзыв обычного покупателя: немного сомневался, попробовал, делится впечатлением",
    "excited": "восторженная находка: «вы должны это увидеть», энергично",
    "unboxing": "распаковка: достаёт товар, показывает детали, первые впечатления",
    "problem": "проблема → решение: сначала боль, потом как товар её решил",
}

SYSTEM = (
    "Ты пишешь сценарии UGC-рекламы: ролик выглядит как будто обычный человек снял себя на телефон и советует "
    "товар. Говорит просто, от первого лица, как с другом, с живыми словечками, без рекламных штампов. "
    "Первая фраза — крючок. Только факты о товаре из данных — ничего не выдумывай (цены, характеристики, "
    "обещания результатов). Реплики должны быть произносимыми: каждая часть укладывается в свою длительность "
    "(≈ 2.3 слова в секунду).\n"
    "Ответь только JSON: {\"title\": \"название\", \"caption\": \"подпись к публикации с 3–5 хэштегами\", "
    "\"actor\": \"in English: who the person is (age, gender, look, clothes) and where they film (setting, "
    "light) — realistic, ordinary, no celebrities\", \"segments\": [{\"line\": \"что человек говорит\", "
    "\"action\": \"in English: what the person does with the product, camera framing\"}]}"
)


def video_models_ok(model) -> bool:
    field = production.image_field(model)
    return field is not None and field[1]


async def _script(ctx: Context, page: dict, images: list[str]) -> dict:
    state, opts = ctx.job.state or {}, ctx.job.options
    if state.get("script"):
        return state["script"]
    seconds = int(opts.get("seconds") or 15)
    parts = max(1, math.ceil(seconds / SEGMENT_MAX))
    per = seconds / parts
    prompt = (f"Тон: {TONES.get(opts.get('tone') or 'honest', TONES['honest'])}. "
              f"Язык речи: {opts.get('language') or 'русский'}. Длительность ≈ {seconds} с: {parts} част. "
              f"по ≈ {per:.0f} с, в каждой ≈ {int(per * 2.3)} слов.\n")
    if opts.get("actor_notes"):
        prompt += f"Каким должен быть герой: {str(opts['actor_notes'])[:500]}\n"
    if opts.get("actor_key"):
        prompt += "Внешность героя задана фото — в actor опиши только место съёмки и одежду нейтрально.\n"
    if opts.get("instructions"):
        prompt += f"Пожелания автора: {str(opts['instructions'])[:1000]}\n"
    prompt += (f"\nТовар: {page.get('title', '')}\nБренд: {page.get('brand', '')}\nЦена: {page.get('price', '')}\n"
               f"Описание: {page.get('description', '')}\n\nТекст страницы:\n{page.get('text', '')[:5000]}")
    await ctx.update("ИИ пишет сценарий", 15)
    try:
        answer = await llm.ask(ctx.session, "ugc", SYSTEM, prompt, user_id=ctx.job.user_id)
    except llm.LLMError as exc:
        raise JobError(str(exc)) from exc
    data = parse_json(answer.text)
    segments = [{"line": str(s.get("line") or "").strip()[:500], "action": str(s.get("action") or "").strip()[:500]}
                for s in (data.get("segments") or [])[:parts] if str(s.get("line") or "").strip()]
    if not segments:
        raise JobError("ИИ не написал реплики — попробуйте ещё раз или смените модель в админке")
    script = {"title": str(data.get("title") or ctx.job.title)[:200], "caption": str(data.get("caption") or "")[:2000],
              "actor": str(data.get("actor") or "an ordinary young adult at home, natural daylight")[:800],
              "segments": segments, "seconds_per": per}
    await ctx.update("Сценарий готов", 20, script=script)
    return script


async def _wait(ctx: Context, ids: list[str], label: str, start: float, span: float) -> list[Generation] | None:
    gens, done, failed = await production.scenes_state(ctx.session, ids)
    ready = sum(1 for g in gens if g.status == "completed")
    if not done:
        await ctx.update(f"{label}: {ready} из {len(gens)}", start + span * ready / len(gens))
        return None
    if failed:
        raise JobError(f"{label} не удалось: {failed[0].error or failed[0].status}")
    return gens


async def _actor(ctx: Context, script: dict) -> str | None:
    """Ключ картинки героя в хранилище; None — генерация ещё идёт."""
    state, opts = ctx.job.state or {}, ctx.job.options
    if opts.get("actor_key"):
        return opts["actor_key"]
    if state.get("actor_key"):
        return state["actor_key"]
    if not state.get("actor_gen"):
        model = await production.get_model(ctx.session, opts["image_endpoint_id"])
        prompt = (f"Candid vertical smartphone selfie photo, UGC style, realistic skin, natural light, looking at "
                  f"the camera, upper body, empty hands. {script['actor']}. No text, no logos.")
        params = production.scene_params(model, prompt, None, 0, "9:16")
        await production.check_budget(ctx.session, model, [params])
        g = production.queue_scene(ctx.session, ctx.job, model, params, bool(opts.get("ai_label", True)), "герой")
        await ctx.session.flush()
        await ctx.update("Higgsfield рисует героя", 22, actor_gen=g.id)
        return None
    gens = await _wait(ctx, [state["actor_gen"]], "Герой", 22, 6)
    if gens is None:
        return None
    key = next((f["key"] for f in gens[0].files or [] if f.get("kind") == "image"), None)
    if not key:
        raise JobError("Higgsfield не вернул картинку героя")
    await ctx.update("Герой готов", 28, actor_key=key)
    return key


async def _segments(ctx: Context, script: dict, actor_key: str, images: list[str]) -> list[Generation] | None:
    state, opts = ctx.job.state or {}, ctx.job.options
    if state.get("segment_ids"):
        return await _wait(ctx, state["segment_ids"], "Seedance снимает", 30, 45)
    model = await production.get_model(ctx.session, opts["endpoint_id"])
    if not video_models_ok(model):
        raise JobError("Для UGC нужна модель с референсами (например Seedance 2.0 reference to video)")
    storage = get_storage()
    name, _ = production.image_field(model)
    refs = [storage.public_url(actor_key)] + [storage.public_url(k) for k in images[:2]]
    language = opts.get("language") or "русский"
    params_list = []
    for seg in script["segments"]:
        prompt = (f"Authentic UGC smartphone video, vertical, handheld, the same person as in the first reference "
                  f"image, holding and showing the product from the other reference images (keep its exact look). "
                  f"{seg['action']} The person looks into the camera and says in {language} language, naturally, "
                  f"with lip sync: \"{seg['line']}\". No music, no on-screen text.")
        p = production.scene_params(model, prompt, None, script["seconds_per"], "9:16", {"generate_audio": True})
        p[name] = refs
        params_list.append(p)
    await production.check_budget(ctx.session, model, params_list)
    gens = [production.queue_scene(ctx.session, ctx.job, model, p, bool(opts.get("ai_label", True)), "UGC")
            for p in params_list]
    await ctx.session.flush()
    await ctx.update(f"Seedance снимает: 0 из {len(gens)}", 30, segment_ids=[g.id for g in gens])
    return None


async def run(ctx: Context) -> int | None:
    opts = ctx.job.options
    if not await get_key(ctx.session, "higgsfield"):
        raise JobError("Нет ключа Higgsfield — добавьте его в админке, раздел «Ключи»")
    page, images = await _images(ctx)
    script = await _script(ctx, page, images)
    actor_key = await _actor(ctx, script)
    if actor_key is None:
        return 15
    gens = await _segments(ctx, script, actor_key, images)
    if gens is None:
        return 15
    work = ctx.workdir
    await ctx.update("Склеиваю ролик", 80)
    parts = [await production.normalize(production.scene_file(g), work / f"part-{i}.mp4", keep_audio=True)
             for i, g in enumerate(gens)]
    joined = await production.concat(parts, work / "joined.mp4")
    brand = await style.load(ctx.session, ctx.job.user_id, opts.get("style_id"))
    subs = None
    if opts.get("subtitles", True):
        key = await get_key(ctx.session, "openai")
        if key:
            words_file = work / "words.json"
            if words_file.is_file():
                words = json.loads(words_file.read_text())
            else:
                await ctx.update("Готовлю субтитры", 88)
                audio = await media_tools.extract_audio(joined, work / "speech.mp3", 0, 3600)
                try:
                    words = (await transcribe.transcribe_file(key, audio, None))["words"]
                except transcribe.TranscribeError as exc:
                    raise JobError(str(exc)) from exc
                words_file.write_text(json.dumps(words, ensure_ascii=False))
                length = (await media_tools.probe(joined)).duration
                production.spend(ctx.session, ctx.job, "openai", transcribe.MODEL, transcribe.cost(length), "субтитры")
                await ctx.update()
            if words:
                subs = work / "subs.ass"
                length = (await media_tools.probe(joined)).duration
                subs.write_text(media_tools.build_ass(words, 0, length, style=brand.subtitles), encoding="utf-8")
    final = Generation(user_id=ctx.job.user_id, endpoint_id=ENDPOINT, model_title="UGC-реклама", category="video",
                       prompt=script["title"], status="completed", ai_label=bool(opts.get("ai_label", True)),
                       job_id=ctx.job.id, run_id=ctx.job.run_id, params={"caption": script["caption"], "url": opts.get("url") or "",
                                                  "lines": [s["line"] for s in script["segments"]]})
    ctx.session.add(final)
    await ctx.session.flush()
    key = f"generations/{ctx.job.user_id}/{final.id}-0.mp4"
    out = get_storage().path(key)
    out.parent.mkdir(parents=True, exist_ok=True)
    await production.finish(joined, out, None, subs, style=brand)
    final.files = [{"key": key, "kind": "video"}]
    final.finished_at = now()
    ctx.job.result = {"video": final.id, "caption": script["caption"], "title": script["title"],
                      "actor": get_storage().url(actor_key)}
    await ctx.update("Готово", 100)
    return None
