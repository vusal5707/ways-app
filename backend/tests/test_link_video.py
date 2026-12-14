import json
import shutil
import subprocess

import pytest
from sqlalchemy import select

from app import db, higgsfield, jobs, link_video, llm, media_tools, production, scrape, transcribe
from app.catalog import Workflow, save
from app.models import Generation
from app.storage import get_storage

ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="нет ffmpeg")

HTML = """<html><head><title>Магазин</title>
<meta property="og:title" content="Кружка-термос 450 мл">
<meta property="og:image" content="/img/mug.jpg">
<script type="application/ld+json">{"@context":"https://schema.org","@graph":[{"@type":"Product",
 "name":"Термокружка Ways","description":"Держит тепло 8 часов","brand":{"name":"Ways"},
 "image":["https://cdn.shop.test/mug-1.jpg","https://cdn.shop.test/logo.svg"],
 "offers":{"price":"1290","priceCurrency":"RUB"}}]}</script></head>
<body><nav>Меню каталога</nav><h1>Термокружка</h1><p>Стальная колба, крышка без протечек.</p>
<img src="/img/icon-cart.png"><img data-src="/img/mug-2.jpg"><script>var x=1</script></body></html>"""

SCHEMA = {"type": "object", "required": ["prompt", "image_url"], "properties": {
    "prompt": {"type": "string"}, "image_url": {"type": "string"},
    "duration": {"type": "integer", "enum": [5, 10], "default": 5},
    "sound": {"type": "string", "enum": ["on", "off"]},
    "aspect_ratio": {"type": "string", "enum": ["16:9", "9:16", "1:1"]}}}


def test_parse_product_page():
    page = scrape.parse(HTML, "https://shop.test/p/1")
    assert page["title"] == "Термокружка Ways"
    assert page["price"] == "1290 RUB" and page["brand"] == "Ways" and page["kind"] == "product"
    assert page["images"][0] == "https://cdn.shop.test/mug-1.jpg"
    assert "https://shop.test/img/mug.jpg" in page["images"] and "https://shop.test/img/mug-2.jpg" in page["images"]
    assert not any("logo" in i or "icon" in i for i in page["images"])
    assert "Стальная колба" in page["text"] and "Меню каталога" not in page["text"] and "var x" not in page["text"]


def test_internal_urls_are_refused():
    for url in ("http://127.0.0.1:8010/api", "http://localhost/", "ftp://x.test/"):
        with pytest.raises(scrape.ScrapeError):
            scrape.check_public(url)


def test_scene_params_follow_schema():
    from app.models import CatalogModel
    m = CatalogModel(endpoint_id="k/i2v", family="k", title="K", input_schema=SCHEMA)
    p = production.scene_params(m, "slow push in", "https://x/img.jpg", 6, "9:16", {"sound": "off", "junk": 1})
    assert p == {"prompt": "slow push in", "image_url": "https://x/img.jpg", "duration": 5, "aspect_ratio": "9:16",
                 "sound": "off"}
    assert production.fit_duration(m, 9) == 10
    m2 = CatalogModel(endpoint_id="s/r2v", family="s", title="S", input_schema={"properties": {
        "prompt": {}, "image_urls": {"type": "array"}, "duration": {"type": "integer", "minimum": 4, "maximum": 15}}})
    p2 = production.scene_params(m2, "x", "https://x/a.jpg", 20)
    assert p2["image_urls"] == ["https://x/a.jpg"] and p2["duration"] == 15


def make_video(path, seconds=5, size="720x1280"):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=24:d={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", str(path)], check=True)


@ffmpeg
@pytest.mark.asyncio
async def test_link_video_end_to_end(owner_client, monkeypatch, tmp_path):
    async def ok_hf(key):
        return True, "ok"

    async def ok_llm(provider, key):
        return True, "ok", []
    monkeypatch.setattr(higgsfield, "check_key", ok_hf)
    monkeypatch.setattr(llm, "check_key", ok_llm)
    await owner_client.put("/api/admin/keys/higgsfield", json={"value": "id:secret"})
    await owner_client.put("/api/admin/keys/openai", json={"value": "sk-test-123456"})
    async with db.SessionLocal() as session:
        await save(session, [Workflow(endpoint_id="kling/i2v", family="kling", family_name="Kling", title="Kling i2v",
                                      category="video", input_schema=SCHEMA),
                             Workflow(endpoint_id="kling/t2v", family="kling", family_name="Kling", title="Kling t2v",
                                      category="video", input_schema={"properties": {"prompt": {}}})])
    resp = await owner_client.post("/api/link-video", json={"url": "https://shop.test/p/1", "endpoint_id": "kling/t2v"})
    assert resp.status_code == 400  # модель без картинки
    resp = await owner_client.post("/api/link-video", json={"url": "https://shop.test/p/1", "endpoint_id": "kling/i2v",
                                                            "seconds": 10, "style": "ad"})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["id"]

    async def fake_fetch(url):
        return scrape.parse(HTML, url)

    async def fake_image(url, max_bytes=0):
        return b"\xff\xd8" + b"0" * 9000, ".jpg"

    class Answer:
        text = json.dumps({"title": "Кружка", "caption": "Тепло весь день #кружка", "scenes": [
            {"image": 0, "prompt": "slow orbit around the mug", "voice": "Кофе горячий даже вечером."},
            {"image": 7, "prompt": "steam rises", "voice": "Термокружка Ways за 1290 рублей."}]})

    async def fake_ask(session, task, system, prompt, user_id=None):
        assert task == "link_video" and "1290 RUB" in prompt and "продающая" in prompt
        return Answer()

    async def fake_tts(key, text, out, voice="nova", instructions=""):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=7", str(out)], check=True)
        from decimal import Decimal
        return Decimal("0.001")

    async def fake_stt(key, path, language=None):
        words = [{"word": w, "start": i * 0.6, "end": i * 0.6 + 0.5} for i, w in enumerate("Кофе горячий даже вечером".split())]
        return {"language": "ru", "words": words, "segments": []}

    monkeypatch.setattr(scrape, "fetch", fake_fetch)
    monkeypatch.setattr(scrape, "download_image", fake_image)
    monkeypatch.setattr(llm, "ask", fake_ask)
    monkeypatch.setattr(production, "tts", fake_tts)
    monkeypatch.setattr(transcribe, "transcribe_file", fake_stt)

    assert await jobs.tick()  # страница, сценарий, запуск сцен → ждёт Higgsfield
    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "queued" and job["scenes"]["total"] == 2, job

    # Higgsfield «сделал» сцены
    storage = get_storage()
    async with db.SessionLocal() as session:
        scenes = (await session.scalars(select(Generation).where(Generation.job_id == job_id))).all()
        assert scenes[0].params["image_url"].startswith("https://ways.example.com/media/jobs/")
        assert scenes[0].params["sound"] == "off" and scenes[0].params["aspect_ratio"] == "9:16"
        for i, g in enumerate(scenes):
            key = f"generations/1/{g.id}-0.mp4"
            storage.path(key).parent.mkdir(parents=True, exist_ok=True)
            make_video(storage.path(key), 5, "720x1280" if i else "1280x720")
            g.status, g.files = "completed", [{"key": key, "kind": "video"}]
        jobs_row = await session.get(jobs.Job, job_id)
        jobs_row.next_run_at = None
        await session.commit()
    # сцены не попадают в библиотеку
    assert (await owner_client.get("/api/generations")).json()["total"] == 0

    assert await jobs.tick()
    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "completed", job["error"]
    assert job["result"]["caption"].startswith("Тепло") and len(job["clips"]) == 1
    video = storage.path(job["clips"][0]["files"][0]["key"])
    info = await media_tools.probe(video)
    assert (info.width, info.height) == (1080, 1920) and info.has_audio
    assert 7.2 <= info.duration <= 8.0  # длина = озвучка + 0.6 с
    assert (await owner_client.get("/api/generations")).json()["total"] == 1
