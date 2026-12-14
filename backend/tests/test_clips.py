import json
import shutil
import subprocess

import pytest

from app import clips, db, jobs, llm, media_tools, transcribe
from app.models import Generation, Job, SpendEntry
from app.storage import get_storage

ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="нет ffmpeg")

WORDS = [{"word": w, "start": i * 0.5, "end": i * 0.5 + 0.4}
         for i, w in enumerate("Привет это тест нарезки. Здесь самый важный момент видео и он про деньги.".split())]


def test_snap_aligns_to_words_and_limits():
    raw = [{"start": 0.7, "end": 3.1, "score": 9, "title": "a"},
           {"start": 1.0, "end": 2.0, "score": 5},  # пересекается с первым — отбрасывается
           {"start": "x", "end": 1}]
    out = clips.snap(raw, WORDS, duration=10, min_len=2, max_len=4, count=5)
    assert len(out) == 1
    c = out[0]
    assert c["start"] == pytest.approx(0.35)  # начало слова 0.5–0.9 минус запас
    assert 2 <= c["end"] - c["start"] <= 4
    assert c["score"] == 9


def test_build_ass_highlights_current_word():
    text = media_tools.build_ass(WORDS, offset=1.0, length=2.0)
    events = [line for line in text.splitlines() if line.startswith("Dialogue:")]
    assert events and all("0:00:0" in e for e in events)
    assert "ТЕСТ" in text and "\\c&H0000E5FF&" in text
    groups = media_tools.group_words(WORDS)
    assert all(len(g) <= 3 for g in groups)
    # конец предложения начинает новую фразу
    assert any(g[-1]["word"].endswith(".") for g in groups)


def test_parse_json_tolerates_wrapping():
    assert clips.parse_json('Вот: ```json\n{"clips": []}\n```')["clips"] == []
    with pytest.raises(jobs.JobError):
        clips.parse_json("нет json")


def make_video(path, seconds=8):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=640x360:rate=25:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(path)], check=True)


@ffmpeg
@pytest.mark.asyncio
async def test_cut_vertical_with_subtitles(tmp_path):
    src = tmp_path / "src.mp4"
    make_video(src)
    subs = tmp_path / "s.ass"
    subs.write_text(media_tools.build_ass(WORDS, 1.0, 3.0), encoding="utf-8")
    for layout in ("crop", "blur"):
        out = tmp_path / f"{layout}.mp4"
        await media_tools.cut(src, out, 1.0, 3.0, layout, subs)
        info = await media_tools.probe(out)
        assert (info.width, info.height) == (1080, 1920)
        assert 2.8 <= info.duration <= 3.3 and info.has_audio


@ffmpeg
@pytest.mark.asyncio
async def test_clips_job_end_to_end(owner_client, monkeypatch, tmp_path):
    # без ключа OpenAI задача не создаётся
    resp = await owner_client.post("/api/clips", json={"url": "https://youtu.be/x"})
    assert resp.status_code == 400
    async def fake_llm_check(provider, key):
        return True, "ok", []
    monkeypatch.setattr(llm, "check_key", fake_llm_check)
    await owner_client.put("/api/admin/keys/openai", json={"value": "sk-test-123456"})

    # загрузка файла
    src = tmp_path / "long.mp4"
    make_video(src, 12)
    with open(src, "rb") as f:
        resp = await owner_client.post("/api/uploads/video", files={"file": ("long.mp4", f, "video/mp4")})
    assert resp.status_code == 200, resp.text
    upload_key = resp.json()["key"]

    resp = await owner_client.post("/api/clips", json={"url": "https://a", "upload_key": upload_key})
    assert resp.status_code == 422  # и ссылка, и файл
    resp = await owner_client.post("/api/clips", json={"upload_key": upload_key, "count": 2, "min_seconds": 5,
                                                       "max_seconds": 10, "layout": "crop"})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["id"]

    calls = {"stt": 0, "llm": 0}

    async def fake_transcribe(key, path, language=None):
        calls["stt"] += 1
        words = [{"word": f"слово{i}", "start": i * 0.5, "end": i * 0.5 + 0.4} for i in range(22)]
        return {"language": "russian", "words": words,
                "segments": [{"text": "первая часть", "start": 0, "end": 5.5},
                             {"text": "вторая часть", "start": 5.5, "end": 11}]}

    class Answer:
        text = json.dumps({"clips": [{"start": 0.5, "end": 6, "title": "Первый", "score": 8},
                                     {"start": 6.5, "end": 11, "title": "Второй", "score": 6}]})
        provider, model, used_fallback = "openai", "gpt", False

    async def fake_ask(session, task, system, prompt, user_id=None):
        calls["llm"] += 1
        assert task == "clips" and "[0.0-5.5] первая часть" in prompt
        return Answer()

    monkeypatch.setattr(transcribe, "transcribe_file", fake_transcribe)
    monkeypatch.setattr(llm, "ask", fake_ask)
    assert await jobs.tick()

    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "completed", job["error"]
    assert len(job["clips"]) == 2 and job["cost"] > 0
    assert calls == {"stt": 1, "llm": 1}
    clip = job["clips"][0]
    assert clip["prompt"] == "Первый" and clip["files"][0]["url"].endswith(".mp4")
    path = get_storage().path(clip["files"][0]["key"])
    assert (await media_tools.probe(path)).height == 1920
    # исходник и рабочая папка удалены
    assert not get_storage().path(upload_key).exists()
    assert not get_storage().path(f"jobs/1/{job_id}").exists()
    async with db.SessionLocal() as session:
        spend = (await session.execute(SpendEntry.__table__.select())).all()
        assert any(s.model == transcribe.MODEL for s in spend)

    # ролики видны в библиотеке
    lib = (await owner_client.get("/api/generations")).json()
    assert lib["total"] == 2

    # удаление задачи вместе с роликами
    resp = await owner_client.delete(f"/api/jobs/{job_id}?with_videos=true")
    assert resp.status_code == 200
    assert not path.exists()
    assert (await owner_client.get("/api/generations")).json()["total"] == 0


@pytest.mark.asyncio
async def test_failed_job_keeps_progress_and_retries(owner_client, monkeypatch):
    async def fake_llm_check(provider, key):
        return True, "ok", []
    monkeypatch.setattr(llm, "check_key", fake_llm_check)
    await owner_client.put("/api/admin/keys/openai", json={"value": "sk-test-123456"})
    resp = await owner_client.post("/api/clips", json={"url": "https://www.youtube.com/watch?v=x"})
    job_id = resp.json()["id"]

    from app import ytdl

    async def blocked(url, cookies=None, proxy=None):
        raise ytdl.DownloadError("YouTube не отдаёт видео серверу")
    monkeypatch.setattr(ytdl, "info", blocked)
    assert await jobs.tick()
    job = (await owner_client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "failed" and "YouTube" in job["error"]

    resp = await owner_client.post(f"/api/jobs/{job_id}/retry")
    assert resp.status_code == 200 and resp.json()["status"] == "queued"
    resp = await owner_client.post(f"/api/jobs/{job_id}/cancel")
    assert resp.json()["status"] == "canceled"
    async with db.SessionLocal() as session:
        assert (await session.get(Job, job_id)).status == "canceled"
        assert not (await session.scalars(Generation.__table__.select())).all()


@pytest.mark.asyncio
async def test_cookie_key_is_saved_without_network_check(owner_client):
    resp = await owner_client.put("/api/admin/keys/youtube_cookies",
                                  json={"value": "# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSID\tsecretvalue"})
    assert resp.status_code == 200, resp.text
    key = next(k for k in resp.json()["keys"] if k["service"] == "youtube_cookies")
    assert key["set"] and key["check_ok"] and "secret" not in key["hint"]
