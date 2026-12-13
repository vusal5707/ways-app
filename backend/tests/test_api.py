from decimal import Decimal

import pytest

from app import db, higgsfield, worker
from app.catalog import Workflow, save
from app.models import Generation, ServiceKey, SpendEntry

SCHEMA = {"type": "object", "properties": {"prompt": {"type": "string"},
                                           "duration": {"type": "integer", "default": 5}}, "required": ["prompt"]}


async def seed_model(price: float | None = 0.1):
    async with db.SessionLocal() as session:
        await save(session, [Workflow(endpoint_id="kling/test", family="kling", family_name="Kling", title="Kling test",
                                      category="video", input_schema=SCHEMA)])
    return price


@pytest.mark.asyncio
async def test_login_required(app_client):
    assert (await app_client.get("/api/dashboard")).status_code == 401
    bad = await app_client.post("/api/auth/login", json={"email": "owner@example.com", "password": "nope"})
    assert bad.status_code == 401


@pytest.mark.asyncio
async def test_keys_are_encrypted_and_masked(owner_client, monkeypatch):
    async def fake_check(key):
        return True, "Ключ принят"
    monkeypatch.setattr(higgsfield, "check_key", fake_check)
    resp = await owner_client.put("/api/admin/keys/higgsfield", json={"value": "abcd1234:secretsecret"})
    assert resp.status_code == 200, resp.text
    key = next(k for k in resp.json()["keys"] if k["service"] == "higgsfield")
    assert key["set"] and key["check_ok"] and "secretsecret" not in key["hint"]
    async with db.SessionLocal() as session:
        row = await session.get(ServiceKey, "higgsfield")
        assert "secretsecret" not in row.secret


@pytest.mark.asyncio
async def test_generation_flow(owner_client, monkeypatch):
    await seed_model()
    resp = await owner_client.patch("/api/admin/catalog/kling/test", json={"price_per_second": 0.1})
    assert resp.status_code == 200
    # без ключа Higgsfield запуск невозможен
    resp = await owner_client.post("/api/generations", json={"endpoint_id": "kling/test", "params": {"prompt": "cat"}})
    assert resp.status_code == 400
    async def fake_check(key):
        return True, "ok"
    monkeypatch.setattr(higgsfield, "check_key", fake_check)
    await owner_client.put("/api/admin/keys/higgsfield", json={"value": "id:secret"})

    # обязательное поле
    resp = await owner_client.post("/api/generations", json={"endpoint_id": "kling/test", "params": {}})
    assert resp.status_code == 400
    # лишние параметры отбрасываются, цена = 5 с × $0.1
    resp = await owner_client.post("/api/generations", json={"endpoint_id": "kling/test",
                                                             "params": {"prompt": "cat", "junk": 1}})
    assert resp.status_code == 200, resp.text
    gen = resp.json()[0]
    assert gen["params"] == {"prompt": "cat"} and gen["estimated_cost"] == pytest.approx(0.5)

    calls = {}

    async def fake_submit(key, endpoint_id, params, idempotency_key):
        calls["submit"] = (endpoint_id, params, idempotency_key)
        return {"status": "queued", "request_id": "r1", "status_url": "https://api.higgsfield.ai/requests/r1/status"}

    async def fake_status(key, url):
        return {"status": "completed", "video": {"url": "https://cdn.example.com/out.mp4"}}

    async def fake_download(self, url, key):
        self.save_bytes(key, b"video")
        return key

    monkeypatch.setattr(higgsfield, "submit", fake_submit)
    monkeypatch.setattr(higgsfield, "status", fake_status)
    monkeypatch.setattr("app.storage.LocalStorage.download", fake_download)

    await worker.tick()
    assert calls["submit"] == ("kling/test", {"prompt": "cat"}, gen["id"])
    async with db.SessionLocal() as session:
        g = await session.get(Generation, gen["id"])
        g.next_poll_at = None
        await session.commit()
    await worker.tick()

    resp = await owner_client.get(f"/api/generations/{gen['id']}")
    data = resp.json()
    assert data["status"] == "completed" and data["files"][0]["url"].endswith(".mp4")
    async with db.SessionLocal() as session:
        spend = (await session.execute(SpendEntry.__table__.select())).all()
        assert sum(Decimal(r.amount) for r in spend) == Decimal("0.5")

    dash = (await owner_client.get("/api/dashboard")).json()
    assert dash["budget"]["today"] == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_budget_and_stop_all(owner_client, monkeypatch):
    await seed_model()
    await owner_client.patch("/api/admin/catalog/kling/test", json={"price_per_second": 1})
    async def fake_check(key):
        return True, "ok"
    monkeypatch.setattr(higgsfield, "check_key", fake_check)
    await owner_client.put("/api/admin/keys/higgsfield", json={"value": "id:secret"})
    await owner_client.put("/api/admin/budget", json={"daily_usd": 3, "monthly_usd": 100, "per_generation_usd": 10})
    resp = await owner_client.post("/api/generations", json={"endpoint_id": "kling/test", "params": {"prompt": "x"}})
    assert resp.status_code == 402  # 5 с × $1 > $3 в день

    await owner_client.put("/api/admin/budget", json={"daily_usd": 100, "monthly_usd": 100, "per_generation_usd": 10})
    await owner_client.post("/api/admin/stop", json={"stop": True})
    resp = await owner_client.post("/api/generations", json={"endpoint_id": "kling/test", "params": {"prompt": "x"}})
    assert resp.status_code == 409
    await owner_client.post("/api/admin/stop", json={"stop": False})
    resp = await owner_client.post("/api/generations", json={"endpoint_id": "kling/test", "params": {"prompt": "x"}})
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_update_requires_running_updater(owner_client):
    view = (await owner_client.get("/api/admin/update")).json()
    assert view["online"] is False
    resp = await owner_client.post("/api/admin/update", json={"action": "update"})
    assert resp.status_code == 409


def test_public_inputs():
    out = worker.public_inputs({"image_url": "/media/uploads/1/a.png", "image_urls": ["/media/x.png", "https://a/b"]})
    assert out["image_url"] == "https://ways.example.com/media/uploads/1/a.png"
    assert out["image_urls"] == ["https://ways.example.com/media/x.png", "https://a/b"]
