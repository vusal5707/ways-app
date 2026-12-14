from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import bot, db, publishing, telegram, uploadpost
from app.models import Generation, Publication, ServiceKey, User
from app.security import encrypt


async def seed_video(status: str = "completed") -> str:
    async with db.SessionLocal() as session:
        g = Generation(user_id=1, endpoint_id="kling/test", model_title="Kling test", category="video",
                       prompt="A cat in space", params={"prompt": "A cat in space"}, status=status,
                       files=[{"key": "generations/1/x-0.mp4", "kind": "video"}], ai_label=True)
        session.add(g)
        for service in ("uploadpost", "telegram"):
            if not await session.get(ServiceKey, service):
                session.add(ServiceKey(service=service, secret=encrypt("k-" + service), hint="k"))
        await session.commit()
        return g.id


@pytest.fixture
def fake_services(monkeypatch):
    sent = {"texts": [], "videos": [], "edits": [], "uploads": [], "status": {}}

    async def send_text(token, chat_id, text, markup=None):
        sent["texts"].append((str(chat_id), text, markup))
        return {"message_id": 1}

    async def send_video(token, chat_id, path, caption, markup=None, fallback_url=""):
        sent["videos"].append((str(chat_id), caption, markup))
        return {"message_id": 77, "video": {}}

    async def edit(token, chat_id, message_id, text, markup=None, is_media=True):
        sent["edits"].append((str(chat_id), message_id, text, markup))

    async def answer(token, callback_id, text=""):
        pass

    async def upload(key, payload, idempotency_key):
        sent["uploads"].append(payload)
        return {"success": True, "request_id": payload["request_id"]}

    async def status(key, request_id):
        return sent["status"].get(request_id, {"status": "in_progress", "results": []})

    async def caption(session, user, gen, conf, hint="", previous=""):
        return {"title": "Кот в космосе", "caption": "Кот летит к звёздам", "hashtags": ["кот", "#космос"]}

    monkeypatch.setattr(telegram, "send_text", send_text)
    monkeypatch.setattr(telegram, "send_video", send_video)
    monkeypatch.setattr(telegram, "edit", edit)
    monkeypatch.setattr(telegram, "answer", answer)
    monkeypatch.setattr(uploadpost, "upload", upload)
    monkeypatch.setattr(uploadpost, "status", status)
    monkeypatch.setattr(publishing, "write_caption", caption)
    return sent


async def link_owner(chat_id: str = "555") -> None:
    async with db.SessionLocal() as session:
        user = await session.get(User, 1)
        prefs = dict(user.prefs or {})
        prefs["telegram"] = {"chat_id": chat_id}
        prefs["publish"] = {"profile": "me", "platforms": ["tiktok", "youtube"]}
        user.prefs = prefs
        await session.commit()


async def run_pass():
    async with db.SessionLocal() as session:
        # проверки статуса в тестах не ждём
        for p in (await session.scalars(select(Publication).where(Publication.status == "publishing"))).all():
            p.next_check_at = None
        await session.commit()
        events = await publishing.process(session)
        await bot.handle_events(session, "token", events)
        return [(k, p.id) for k, p in events]


async def get_pub(pub_id: str) -> Publication:
    async with db.SessionLocal() as session:
        return await session.get(Publication, pub_id)


def test_next_slot_uses_timezone():
    conf = {"slots": ["10:00", "19:00"], "timezone": "Europe/Riga"}
    at = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)  # 14:00 по Риге
    assert publishing.next_slot(conf, at) == datetime(2026, 12, 14, 17, 0, tzinfo=UTC)
    late = datetime(2026, 12, 14, 18, 0, tzinfo=UTC)  # 20:00 по Риге
    assert publishing.next_slot(conf, late) == datetime(2026, 12, 15, 8, 0, tzinfo=UTC)


def test_split_hashtags_and_text():
    assert bot.split_hashtags("Привет мир #кот #космос") == ("Привет мир", ["кот", "космос"])
    assert bot.split_hashtags("Без тегов") == ("Без тегов", [])
    p = Publication(caption="Текст", hashtags=["кот", "#Кот", "космос"], options={}, overrides={})
    assert publishing.full_text(p) == "Текст\n\n#кот #космос"


@pytest.mark.asyncio
async def test_settings_roundtrip(owner_client):
    resp = await owner_client.get("/api/publish/settings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["publish"]["approval"] is True and "tiktok" in data["platforms"]
    data["publish"]["slots"] = ["9:5", "19:00", "19:00"]
    data["publish"]["platforms"] = ["tiktok", "nope"]
    resp = await owner_client.put("/api/publish/settings", json={"publish": data["publish"], "alerts": data["alerts"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["publish"]["slots"] == ["09:05", "19:00"]
    assert resp.json()["publish"]["platforms"] == ["tiktok"]
    data["publish"]["slots"] = ["25:00"]
    bad = await owner_client.put("/api/publish/settings", json={"publish": data["publish"], "alerts": data["alerts"]})
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_full_publication_flow(owner_client, fake_services):
    await link_owner()
    gen_id = await seed_video()
    resp = await owner_client.post("/api/publications", json={"generation_id": gen_id})
    assert resp.status_code == 200, resp.text
    pub_id = resp.json()["id"]

    # подпись от ИИ и отправка в Telegram на одобрение
    await run_pass()
    p = await get_pub(pub_id)
    assert p.status == "awaiting" and p.caption == "Кот летит к звёздам" and p.tg_message_id == 77
    assert fake_services["videos"] and "Кот в космосе" in fake_services["videos"][0][1]

    # одобрение кнопкой из чужого чата не проходит
    async with db.SessionLocal() as session:
        await bot.on_callback(session, "token", {"id": "1", "data": f"p:ok:{pub_id}",
                                                 "message": {"chat": {"id": 999}}})
    assert (await get_pub(pub_id)).status == "awaiting"
    async with db.SessionLocal() as session:
        await bot.on_callback(session, "token", {"id": "2", "data": f"p:ok:{pub_id}",
                                                 "message": {"chat": {"id": 555}}})
    assert (await get_pub(pub_id)).status == "scheduled"

    # отправка в Upload-Post
    await run_pass()
    p = await get_pub(pub_id)
    assert p.status == "publishing"
    payload = fake_services["uploads"][-1]
    assert payload["video"] == "https://ways.example.com/media/generations/1/x-0.mp4"
    assert payload["user"] == "me" and payload["platform"] == ["tiktok", "youtube"]
    assert payload["is_ai_generated"] is True and payload["youtube_title"] == "Кот в космосе"
    assert payload["tiktok_title"].endswith("#кот #космос")

    # результат: YouTube прошёл, TikTok нет → частично, повтор только TikTok
    fake_services["status"][p.request_id] = {"status": "completed", "results": [
        {"platform": "youtube", "success": True, "post_url": "https://youtu.be/x"},
        {"platform": "tiktok", "success": False, "error": "quota"}]}
    events = await run_pass()
    assert ("partial", pub_id) in events
    p = await get_pub(pub_id)
    assert p.status == "partial" and "quota" in p.error
    assert any("не везде" in t for _, t, _ in fake_services["texts"])

    resp = await owner_client.post(f"/api/publications/{pub_id}/retry")
    assert resp.status_code == 200, resp.text
    assert resp.json()["platforms"] == ["tiktok"] and resp.json()["status"] == "scheduled"
    await run_pass()
    assert fake_services["uploads"][-1]["platform"] == ["tiktok"]

    listing = (await owner_client.get("/api/publications?group=scheduled")).json()
    assert listing["total"] == 1 and listing["items"][0]["generation"]["video_url"]


@pytest.mark.asyncio
async def test_edit_caption_in_telegram_and_reject(owner_client, fake_services):
    await link_owner()
    gen_id = await seed_video()
    pub_id = (await owner_client.post("/api/publications", json={"generation_id": gen_id})).json()["id"]
    await run_pass()
    async with db.SessionLocal() as session:
        await bot.on_callback(session, "token", {"id": "1", "data": f"p:edit:{pub_id}",
                                                 "message": {"chat": {"id": 555}}})
    async with db.SessionLocal() as session:
        await bot.on_message(session, "token", {"chat": {"id": 555, "type": "private"},
                                                "text": "Новая подпись #один #два"})
    p = await get_pub(pub_id)
    assert p.caption == "Новая подпись" and p.hashtags == ["один", "два"]
    resp = await owner_client.post(f"/api/publications/{pub_id}/reject")
    assert resp.json()["status"] == "rejected"
    assert (await owner_client.post(f"/api/publications/{pub_id}/approve", json={"when": "now"})).status_code == 409


@pytest.mark.asyncio
async def test_link_telegram_by_code(owner_client, fake_services, monkeypatch):
    async def username(token):
        return "ways_bot"
    monkeypatch.setattr(telegram, "bot_username", username)
    await seed_video()
    resp = await owner_client.post("/api/telegram/link")
    assert resp.status_code == 200, resp.text
    code = resp.json()["code"]
    assert resp.json()["url"] == f"https://t.me/ways_bot?start={code}"
    async with db.SessionLocal() as session:
        await bot.on_message(session, "token", {"chat": {"id": 42, "type": "private"}, "from": {"username": "m"},
                                                "text": "/start wrongcode"})
        await bot.on_message(session, "token", {"chat": {"id": 42, "type": "private"}, "from": {"username": "m"},
                                                "text": f"/start {code}"})
    settings = (await owner_client.get("/api/publish/settings")).json()
    assert settings["telegram"]["linked"] and settings["telegram"]["username"] == "m"
    # код одноразовый
    async with db.SessionLocal() as session:
        user = await session.get(User, 1)
        assert "tg_link" not in user.prefs


@pytest.mark.asyncio
async def test_auto_send_and_failed_generation(owner_client, fake_services):
    await link_owner()
    async with db.SessionLocal() as session:
        g = Generation(user_id=1, endpoint_id="kling/test", category="video", prompt="x", status="queued")
        session.add(g)
        await session.commit()
        gen_id = g.id
    async with db.SessionLocal() as session:
        g = await session.get(Generation, gen_id)
        g.status = "completed"
        g.files = [{"key": "generations/1/y.mp4", "kind": "video"}]
        assert await publishing.auto_create(session, g) is not None
        await session.commit()
        assert await publishing.auto_create(session, g) is None  # второй раз не создаётся
    await run_pass()
    async with db.SessionLocal() as session:
        pubs = (await session.scalars(select(Publication).where(Publication.generation_id == gen_id))).all()
        assert len(pubs) == 1 and pubs[0].status == "awaiting" and pubs[0].source == "auto"

    failed_id = await seed_video(status="failed")
    resp = await owner_client.post("/api/publications", json={"generation_id": failed_id})
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_scheduled_time_and_stop_all(owner_client, fake_services):
    await link_owner()
    gen_id = await seed_video()
    at = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    resp = await owner_client.post("/api/publications", json={"generation_id": gen_id, "approval": False,
                                                              "when": "at", "scheduled_at": at,
                                                              "caption": "Готовая подпись"})
    assert resp.status_code == 200, resp.text
    pub_id = resp.json()["id"]
    await run_pass()
    p = await get_pub(pub_id)
    assert p.status == "scheduled" and p.scheduled_at > datetime.now(UTC) + timedelta(hours=1)
    assert not fake_services["uploads"]  # время ещё не пришло
    # «Стоп всё» останавливает и публикации
    async with db.SessionLocal() as session:
        p = await session.get(Publication, pub_id)
        p.scheduled_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()
    await owner_client.post("/api/admin/stop", json={"stop": True})
    await run_pass()
    assert not fake_services["uploads"]
    await owner_client.post("/api/admin/stop", json={"stop": False})
    await run_pass()
    assert len(fake_services["uploads"]) == 1
