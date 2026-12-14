import json
import shutil
import subprocess

import pytest
from sqlalchemy import select

from app import db, higgsfield, jobs, llm, media_tools, scrape, transcribe
from app.catalog import Workflow, save
from app.models import Generation, Job
from app.storage import get_storage

from .test_link_video import HTML

ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="нет ffmpeg")

SEEDANCE = {"type": "object", "properties": {
    "prompt": {"type": "string"}, "duration": {"type": "integer", "minimum": 4, "maximum": 15, "default": 5},
    "image_urls": {"type": "array", "items": {"type": "string"}}, "video_urls": {"type": "array"},
    "audio_urls": {"type": "array"}, "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16"]},
    "generate_audio": {"type": "boolean", "default": True}}}
SOUL = {"type": "object", "properties": {"prompt": {"type": "string"},
                                         "aspect_ratio": {"type": "string", "enum": ["1:1", "9:16"]}}}


async def setup(owner_client, monkeypatch):
    async def ok_hf(key):
        return True, "ok"

    async def ok_llm(provider, key):
        return True, "ok", []
    monkeypatch.setattr(higgsfield, "check_key", ok_hf)
    monkeypatch.setattr(llm, "check_key", ok_llm)
    await owner_client.put("/api/admin/keys/higgsfield", json={"value": "id:secret"})
    await owner_client.put("/api/admin/keys/openai", json={"value": "sk-test-123456"})
    async with db.SessionLocal() as session:
        await save(session, [
            Workflow(endpoint_id="bytedance/seedance-2.0/reference-to-video", family="seedance-2",
                     family_name="Seedance 2.0", title="Seedance 2.0 — Reference to video", category="video",
                     input_schema=SEEDANCE),
            Workflow(endpoint_id="kling/i2v", family="kling", family_name="Kling", title="Kling i2v", category="video",
                     input_schema={"properties": {"prompt": {}, "image_url": {"type": "string"}}}),
            Workflow(endpoint_id="higgsfield/soul", family="soul", family_name="Soul", title="Soul", category="image",
                     input_schema=SOUL)])


def make_clip(path, seconds, size):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=300:duration={seconds}", "-shortest",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(path)], check=True)


async def complete(job_id, kind, make):
    storage = get_storage()
    async with db.SessionLocal() as session:
        gens = (await session.scalars(select(Generation).where(Generation.job_id == job_id,
                                                               Generation.status == "queued"))).all()
        for g in gens:
            ext = ".png" if kind == "image" else ".mp4"
            key = f"generations/1/{g.id}-0{ext}"
            storage.path(key).parent.mkdir(parents=True, exist_ok=True)
            make(storage.path(key))
            g.status, g.files = "completed", [{"key": key, "kind": kind}]
        (await session.get(Job, job_id)).next_run_at = None
        await session.commit()
        return gens


@pytest.mark.asyncio
async def test_ugc_models_and_validation(owner_client, monkeypatch):
    await setup(owner_client, monkeypatch)
    models = (await owner_client.get("/api/ugc/models")).json()
    assert [m["endpoint_id"] for m in models["video"]] == ["bytedance/seedance-2.0/reference-to-video"]
    assert models["image"][0]["endpoint_id"] == "higgsfield/soul"
    resp = await owner_client.post("/api/ugc", json={"url": "https://shop.test/p", "endpoint_id": "kling/i2v",
                                                     "image_endpoint_id": "higgsfield/soul"})
    assert resp.status_code == 400  # Kling без референсов
    resp = await owner_client.post("/api/ugc", json={"url": "https://shop.test/p",
                                                     "endpoint_id": "bytedance/seedance-2.0/reference-to-video"})
    assert resp.status_code == 422  # ни фото героя, ни модели для него


@ffmpeg
@pytest.mark.asyncio
async def test_ugc_end_to_end(owner_client, monkeypatch):
    await setup(owner_client, monkeypatch)
    resp = await owner_client.post("/api/ugc", json={
        "url": "https://shop.test/p/1", "endpoint_id": "bytedance/seedance-2.0/reference-to-video",
        "image_endpoint_id": "higgsfield/soul", "seconds": 20, "tone": "unboxing", "actor_notes": "девушка 25 лет"})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["id"]

    async def fake_fetch(url):
        return scrape.parse(HTML, url)

    async def fake_image(url, max_bytes=0):
        return b"\xff\xd8" + b"0" * 9000, ".jpg"

    class Answer:
        text = json.dumps({"title": "Распаковка кружки", "caption": "#кружка", "actor": "a woman in her 20s, kitchen",
                           "segments": [{"line": "Смотрите, что мне пришло!", "action": "opens the box"},
                                        {"line": "Держит тепло восемь часов.", "action": "pours tea"}]})

    async def fake_ask(session, task, system, prompt, user_id=None):
        assert task == "ugc" and "распаковка" in prompt and "девушка 25 лет" in prompt and "2 част" in prompt
        return Answer()

    async def fake_stt(key, path, language=None):
        return {"language": "ru", "words": [{"word": "Смотрите", "start": 0.2, "end": 0.8}], "segments": []}

    monkeypatch.setattr(scrape, "fetch", fake_fetch)
    monkeypatch.setattr(scrape, "download_image", fake_image)
    monkeypatch.setattr(llm, "ask", fake_ask)
    monkeypatch.setattr(transcribe, "transcribe_file", fake_stt)

    assert await jobs.tick()  # сценарий + герой отправлен в Higgsfield
    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "queued" and job["scenes"]["total"] == 1, job
    actor = await complete(job_id, "image", lambda p: subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=576x1024", "-frames:v", "1", str(p)],
        check=True))
    assert actor[0].params["aspect_ratio"] == "9:16" and "a woman in her 20s" in actor[0].prompt

    assert await jobs.tick()  # герой готов → куски Seedance
    async with db.SessionLocal() as session:
        segs = (await session.scalars(select(Generation).where(Generation.job_id == job_id,
                                                               Generation.status == "queued"))).all()
    assert len(segs) == 2
    p = segs[0].params
    assert p["duration"] == 10 and p["generate_audio"] is True and p["aspect_ratio"] == "9:16"
    assert p["image_urls"][0].endswith(".png") and len(p["image_urls"]) == 3
    assert "Смотрите, что мне пришло!" in p["prompt"] and "русский" in p["prompt"]

    await complete(job_id, "video", lambda path: make_clip(path, 4, "720x1280"))
    assert await jobs.tick()
    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "completed", job["error"]
    video = get_storage().path(job["clips"][0]["files"][0]["key"])
    info = await media_tools.probe(video)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio and 7.5 <= info.duration <= 8.6
    lib = (await owner_client.get("/api/generations")).json()
    assert lib["total"] == 1 and lib["items"][0]["model_title"] == "UGC-реклама"
