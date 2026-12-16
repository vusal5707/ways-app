import shutil
import subprocess

import pytest
from sqlalchemy import select

from app import db, jobs, llm, media_tools, reformat, transcribe
from app.models import Generation, Publication
from app.storage import get_storage

ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="нет ffmpeg")


def test_aspect_name():
    assert reformat.aspect_name(1920, 1080) == "16:9"
    assert reformat.aspect_name(720, 1280) == "9:16"
    assert reformat.aspect_name(1080, 1080) == "1:1"
    assert reformat.aspect_name(1080, 1350) == "4:5"
    assert reformat.aspect_name(2560, 1080) == "2.37:1"
    assert reformat.aspect_name(0, 0) == ""


def test_best_window_finds_busy_area_and_prefers_center():
    flat = [1.0] * 100
    assert reformat.best_window(flat, 40) == 0.5
    right = [0.0] * 70 + [10.0] * 30
    assert reformat.best_window(right, 30) == 1.0
    left = [10.0] * 20 + [0.0] * 80
    assert reformat.best_window(left, 30) == 0.0
    assert reformat.best_window([1.0] * 10, 20) == 0.5


def test_energy_profile_sees_detail():
    w, h = 8, 4
    frame = bytearray(w * h)
    for y in range(h):
        frame[y * w + 6] = 255  # яркая полоса справа
    profile = reformat.energy_profile([bytes(frame), bytes(frame)], w, h, "x")
    assert max(range(w), key=lambda i: profile[i]) in (5, 6)


def test_subtitle_style_scales_for_wide_frames():
    sub = {"size": 84, "outline": 6}
    assert reformat.subtitle_style(sub, 1920)["size"] == 84
    assert reformat.subtitle_style(sub, 1080)["size"] == round(84 * 0.65)


def make_video(path, size="1280x720", seconds=3):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size={size}:rate=25:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(path)], check=True)


@ffmpeg
@pytest.mark.asyncio
async def test_render_crop_and_blur(tmp_path):
    src = tmp_path / "src.mp4"
    make_video(src)
    info = await media_tools.probe(src)
    focus = await reformat.smart_focus(src, info, 1080, 1920)
    assert 0 <= focus <= 1
    for fit, (w, h) in (("crop", (1080, 1920)), ("blur", (1080, 1080))):
        out = tmp_path / f"{fit}.mp4"
        await reformat.render(src, out, w, h, fit, focus, True)
        got = await media_tools.probe(out)
        assert (got.width, got.height) == (w, h) and got.has_audio


async def _source(owner_client, tmp_path) -> Generation:
    src = tmp_path / "src.mp4"
    make_video(src)
    me = (await owner_client.get("/api/auth/me")).json()
    key = f"generations/{me['id']}/source-0.mp4"
    target = get_storage().path(key)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(src, target)
    async with db.SessionLocal() as session:
        gen = Generation(user_id=me["id"], endpoint_id="higgsfield/x", model_title="X", category="video",
                         prompt="Кот в космосе", status="completed", files=[{"key": key, "kind": "video"}])
        session.add(gen)
        await session.commit()
        return gen


@ffmpeg
@pytest.mark.asyncio
async def test_reformat_job_and_publish_per_network(owner_client, monkeypatch, tmp_path):
    gen = await _source(owner_client, tmp_path)

    info = (await owner_client.get(f"/api/generations/{gen.id}/formats")).json()
    assert info["source"]["aspect"] == "16:9" and info["variants"] == [] and info["job"] is None

    # субтитры без ключа OpenAI не запускаются
    resp = await owner_client.post("/api/reformat", json={"generation_id": gen.id, "formats": ["9:16"],
                                                          "subtitles": True})
    assert resp.status_code == 400
    resp = await owner_client.post("/api/reformat", json={"generation_id": gen.id, "formats": ["3:2"]})
    assert resp.status_code == 422

    async def fake_llm_check(provider, key):
        return True, "ok", []
    monkeypatch.setattr(llm, "check_key", fake_llm_check)
    await owner_client.put("/api/admin/keys/openai", json={"value": "sk-test-123456"})

    async def fake_transcribe(key, path, language=None):
        words = [{"word": f"слово{i}", "start": i * 0.5, "end": i * 0.5 + 0.4} for i in range(5)]
        return {"language": "russian", "words": words, "segments": []}
    monkeypatch.setattr(transcribe, "transcribe_file", fake_transcribe)

    resp = await owner_client.post("/api/reformat", json={
        "generation_id": gen.id, "formats": ["9:16", "1:1", "9:16"], "fit": "crop", "subtitles": True})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["id"]
    # второй раз, пока идёт первая задача, нельзя
    resp = await owner_client.post("/api/reformat", json={"generation_id": gen.id, "formats": ["16:9"]})
    assert resp.status_code == 409

    assert await jobs.tick()
    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "completed", job["error"]
    assert job["result"]["source_aspect"] == "16:9" and job["result"]["subtitles"]
    assert len(job["clips"]) == 2

    info = (await owner_client.get(f"/api/generations/{gen.id}/formats")).json()
    aspects = {v["aspect"]: v for v in info["variants"]}
    assert set(aspects) == {"9:16", "1:1"}
    vertical = aspects["9:16"]
    probe = await media_tools.probe(get_storage().path(vertical["files"][0]["key"]))
    assert (probe.width, probe.height) == (1080, 1920)
    # из карточки формата видна вся семья
    same = (await owner_client.get(f"/api/generations/{vertical['id']}/formats")).json()
    assert same["source"]["id"] == gen.id and len(same["variants"]) == 2

    # форматы в библиотеке, автопубликации нет
    lib = (await owner_client.get("/api/generations")).json()
    assert lib["total"] == 3

    # публикация: TikTok и Instagram получают 9:16, YouTube — исходник 16:9
    resp = await owner_client.post("/api/publications", json={
        "generation_id": gen.id, "platforms": ["tiktok", "instagram", "youtube"], "caption": "Привет",
        "formats": {"tiktok": vertical["id"], "instagram": vertical["id"]}})
    assert resp.status_code == 200, resp.text
    assert resp.json()["created"] == 2
    async with db.SessionLocal() as session:
        pubs = (await session.scalars(select(Publication))).all()
    by_gen = {p.generation_id: sorted(p.platforms) for p in pubs}
    assert by_gen == {gen.id: ["youtube"], vertical["id"]: ["instagram", "tiktok"]}

    # чужой ролик как формат не принимается
    resp = await owner_client.post("/api/publications", json={
        "generation_id": gen.id, "platforms": ["tiktok"], "formats": {"tiktok": "nope"}})
    assert resp.status_code == 400
