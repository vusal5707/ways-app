from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import db, llm, publishing, scenarios
from app.models import CatalogModel, Generation, Publication, Scenario, ScenarioRun, ServiceKey, now
from app.security import encrypt
from app.store import put_setting

pytestmark = pytest.mark.anyio

IDEA_JSON = ('{"title": "Кот-астронавт", "prompt": "A cat in a tiny spacesuit floats, slow dolly in", '
             '"caption": "Кот летит к звёздам", "hashtags": ["кот", "космос"]}')


def test_next_fire_schedule_and_calendar():
    after = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)  # понедельник, 11:00 в Москве
    t = {"type": "schedule", "times": ["09:00", "18:30"], "days": [], "timezone": "Europe/Moscow"}
    assert scenarios.next_fire(t, after) == datetime(2026, 12, 14, 15, 30, tzinfo=UTC)
    t["days"] = [3]  # только среда
    assert scenarios.next_fire(t, after) == datetime(2026, 12, 16, 6, 0, tzinfo=UTC)
    cal = {"type": "calendar", "time": "10:00", "days_before": 1, "timezone": "UTC",
           "dates": [{"date": "12-31", "name": "Канун"}]}
    assert scenarios.next_fire(cal, after) == datetime(2026, 12, 30, 10, 0, tzinfo=UTC)
    assert scenarios.next_fire({"type": "interval", "hours": 6}, after) == after + timedelta(hours=6)
    assert scenarios.next_fire({"type": "manual"}, after) is None


def test_render_and_feed():
    data = {"trigger": {"title": "Новинка", "link": "https://x"}, "videos": ["a", "b"]}
    assert scenarios.render("{{trigger.title}} — {{ trigger.link }} {{videos.1}} {{nope.x}}", data) == \
        "Новинка — https://x b"
    rss = """<rss><channel><item><title>Новость &amp; факт</title><link>https://s/1</link>
    <description>&lt;p&gt;Текст&lt;/p&gt;</description><guid>1</guid></item></channel></rss>"""
    assert scenarios.parse_feed(rss) == [{"title": "Новость & факт", "link": "https://s/1", "text": "Текст",
                                          "id": "1", "image": ""}]
    atom = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:yt="http://www.youtube.com/xml/schemas/2015"
    xmlns:media="http://search.yahoo.com/mrss/"><entry><yt:videoId>abc</yt:videoId><title>Видео</title>
    <link rel="alternate" href="https://youtube.com/watch?v=abc"/><media:group><media:description>Описание
    </media:description><media:thumbnail url="https://i/abc.jpg"/></media:group></entry></feed>"""
    item = scenarios.parse_feed(atom)[0]
    assert item["id"] == "abc" and item["link"] == "https://youtube.com/watch?v=abc" and item["text"] == "Описание"
    with pytest.raises(scenarios.FeedError):
        scenarios.parse_feed("not xml")


async def seed(llm_text: str = IDEA_JSON):
    async with db.SessionLocal() as session:
        session.add(CatalogModel(endpoint_id="kling/t2v", family="kling", title="Kling", category="video",
                                 enabled=True, price_per_run=Decimal("0.5"),
                                 input_schema={"properties": {"prompt": {"type": "string"}}, "required": ["prompt"]}))
        session.add(ServiceKey(service="higgsfield", secret=encrypt("hf"), hint="hf"))
        await session.commit()


@pytest.fixture
def fake_llm(monkeypatch):
    calls = []
    answers = {"text": IDEA_JSON}

    async def ask(session, task, system, prompt, user_id=None):
        calls.append((task, prompt))
        if system == scenarios.FILTER_SYSTEM:
            return llm.LLMResult(text=answers.get("filter", "ДА — подходит"), provider="x", model="x")
        return llm.LLMResult(text=answers["text"], provider="x", model="x")

    monkeypatch.setattr(llm, "ask", ask)
    return {"calls": calls, "answers": answers}


async def tick_until(run_id: str, statuses=("completed", "failed", "skipped"), rounds: int = 5) -> ScenarioRun:
    for _ in range(rounds):
        async with db.SessionLocal() as session:
            for r in (await session.scalars(select(ScenarioRun))).all():
                r.next_run_at = None
            await session.commit()
        await scenarios.tick()
        async with db.SessionLocal() as session:
            run = await session.get(ScenarioRun, run_id)
            if run.status in statuses:
                return run
            # имитируем готовые ролики
            for g in (await session.scalars(select(Generation).where(Generation.run_id == run_id))).all():
                g.status, g.files = "completed", [{"key": f"generations/1/{g.id}.mp4", "kind": "video"}]
            await session.commit()
    return run


async def test_autopilot_run_to_approval(owner_client, fake_llm):
    await seed()
    resp = await owner_client.post("/api/scenarios", json={"template": "autopilot"})
    assert resp.status_code == 200, resp.text
    sc = resp.json()
    assert sc["trigger"]["type"] == "schedule" and [s["type"] for s in sc["steps"]] == ["idea", "generate", "publish"]
    steps = sc["steps"]
    steps[0]["config"]["topics"] = ["котики", "космос"]
    steps[1]["config"]["endpoint_id"] = "kling/t2v"
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": steps, "enabled": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["enabled"] and resp.json()["next_run_at"]

    # время запуска наступило — воркер сам создаёт запуск
    async with db.SessionLocal() as session:
        row = await session.get(Scenario, sc["id"])
        row.next_run_at = now() - timedelta(seconds=1)
        await session.commit()
    await scenarios.tick()
    runs = (await owner_client.get(f"/api/scenarios/{sc['id']}/runs")).json()
    assert len(runs) == 1 and runs[0]["source"] == "schedule"
    run = await tick_until(runs[0]["id"])
    assert run.status == "completed", run.log
    assert "Рубрика сегодня: котики" in fake_llm["calls"][0][1]

    async with db.SessionLocal() as session:
        gens = (await session.scalars(select(Generation).where(Generation.run_id == run.id))).all()
        assert len(gens) == 1 and gens[0].params["prompt"].startswith("A cat in a tiny spacesuit")
        assert gens[0].preset_name == "Кот-астронавт"
        pubs = (await session.scalars(select(Publication))).all()
        assert len(pubs) == 1 and pubs[0].approval and pubs[0].source == "scenario"
        assert pubs[0].title == "Кот-астронавт" and pubs[0].hashtags == ["кот", "космос"]
        row = await session.get(Scenario, sc["id"])
        assert row.next_run_at > now() and row.state["recent_ideas"] == ["Кот-астронавт"]
        assert float(run.cost) == 0.5

    # авто-публикация из воркера не дублирует ролик сценария
    async with db.SessionLocal() as session:
        g = (await session.scalars(select(Generation).where(Generation.run_id == run.id))).first()
        assert await publishing.auto_create(session, g) is None

    detail = (await owner_client.get(f"/api/scenario-runs/{run.id}")).json()
    assert detail["idea"]["title"] == "Кот-астронавт" and detail["log"][-1]["message"] == "Готово"


async def test_condition_skips_and_budget_limit(owner_client, fake_llm):
    await seed()
    sc = (await owner_client.post("/api/scenarios", json={"template": "blank"})).json()
    steps = [{"type": "condition", "config": {"kind": "not_contains", "words": ["реклама"]}},
             {"type": "idea", "config": {}},
             {"type": "generate", "config": {"endpoint_id": "kling/t2v", "variants": 4}}]
    await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": steps,
                                                                 "limits": {"max_cost_per_run": 1}})
    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run",
                                   json={"title": "Это реклама казино"})).json()
    run = await tick_until(run["id"])
    assert run.status == "skipped" and "стоп-слово" in run.log[-1]["message"]

    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={"title": "Обычная новость"})).json()
    run = await tick_until(run["id"])
    assert run.status == "failed" and "дороже лимита" in run.error


async def test_ai_condition(owner_client, fake_llm):
    await seed()
    fake_llm["answers"]["filter"] = "НЕТ — не по теме канала"
    sc = (await owner_client.post("/api/scenarios", json={"template": "blank"})).json()
    await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": [
        {"type": "condition", "config": {"kind": "ai", "question": "Подходит?"}}, {"type": "notify", "config": {}}]})
    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={"title": "Курс валют"})).json()
    run = await tick_until(run["id"])
    assert run.status == "skipped" and "не по теме" in run.log[-1]["message"]


async def test_webhook(owner_client, fake_llm):
    sc = (await owner_client.post("/api/scenarios", json={"template": "product"})).json()
    url = sc["webhook_url"]
    assert url.startswith("https://ways.example.com/api/hooks/")
    path = url.split("ways.example.com")[1]
    assert (await owner_client.post(path, json={"link": "https://shop/1"})).status_code == 409  # выключен
    await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"enabled": True})
    bad = path.split("?")[0] + "?token=wrong"
    assert (await owner_client.post(bad, json={"link": "https://shop/1"})).status_code == 404
    assert (await owner_client.post(path, json={"link": "ftp://shop/1"})).status_code == 400
    resp = await owner_client.post(path, json={"title": "Новый чайник", "url": "https://shop/1", "price": 10})
    assert resp.status_code == 200, resp.text
    async with db.SessionLocal() as session:
        run = await session.get(ScenarioRun, resp.json()["run_id"])
        assert run.trigger_data == {"title": "Новый чайник", "link": "https://shop/1"}
    # новый токен — старый адрес перестаёт работать
    await owner_client.post(f"/api/scenarios/{sc['id']}/token")
    assert (await owner_client.post(path, json={"link": "https://shop/2"})).status_code == 404


async def test_rss_first_check_only_remembers(owner_client, fake_llm, monkeypatch):
    feed = {"items": [{"id": "1", "title": "Старая", "link": "https://s/1", "text": "", "image": ""}]}

    async def fetch(url):
        return feed["items"]

    monkeypatch.setattr(scenarios, "fetch_feed", fetch)
    sc = (await owner_client.post("/api/scenarios", json={"template": "news"})).json()
    trig = sc["trigger"] | {"url": "https://site/rss"}
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"trigger": trig, "enabled": True})
    assert resp.status_code == 200, resp.text
    async with db.SessionLocal() as session:
        assert await scenarios.fire_due(session) == 0
        row = await session.get(Scenario, sc["id"])
        assert row.state["seen"] == ["1"] and row.next_run_at > now()
        feed["items"] = [{"id": "2", "title": "Свежая", "link": "https://s/2", "text": "", "image": ""},
                         *feed["items"]]
        row.next_run_at = now() - timedelta(seconds=1)
        await session.commit()
        assert await scenarios.fire_due(session) == 1
        run = (await session.scalars(select(ScenarioRun))).one()
        assert run.trigger_data["title"] == "Свежая"


async def test_limits_validation_and_stop_all(owner_client, fake_llm):
    sc = (await owner_client.post("/api/scenarios", json={"template": "blank"})).json()
    assert (await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"enabled": True})).status_code == 400
    assert (await owner_client.patch(f"/api/scenarios/{sc['id']}", json={
        "trigger": {"type": "schedule", "times": ["25:00"]}})).status_code == 400
    assert (await owner_client.patch(f"/api/scenarios/{sc['id']}", json={
        "steps": [{"type": "rm -rf", "config": {}}]})).status_code == 400
    await owner_client.patch(f"/api/scenarios/{sc['id']}", json={
        "steps": [{"type": "notify", "config": {"text": "hi"}}], "limits": {"max_runs_per_day": 1}})
    async with db.SessionLocal() as session:
        row = await session.get(Scenario, sc["id"])
        assert await scenarios.start_run(session, row, "schedule") is not None
        await session.commit()
        assert await scenarios.start_run(session, row, "schedule") is None  # лимит в день
    # ручной запуск лимит обходит, но «Стоп всё» — нет
    assert (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={})).status_code == 200
    async with db.SessionLocal() as session:
        await put_setting(session, "system", {"stop_all": True})
        await session.commit()
    assert (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={})).status_code == 409


async def test_cancel_run(owner_client, fake_llm):
    await seed()
    sc = (await owner_client.post("/api/scenarios", json={"template": "blank"})).json()
    await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": [
        {"type": "generate", "config": {"endpoint_id": "kling/t2v", "prompt": "a dog"}}]})
    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={})).json()
    await scenarios.tick()
    resp = await owner_client.post(f"/api/scenario-runs/{run['id']}/cancel")
    assert resp.status_code == 200 and resp.json()["status"] == "canceled"
    async with db.SessionLocal() as session:
        g = (await session.scalars(select(Generation).where(Generation.run_id == run["id"]))).one()
        assert g.status == "canceled"
    assert (await owner_client.delete(f"/api/scenarios/{sc['id']}")).status_code == 200
    assert (await owner_client.get("/api/scenarios")).json()["items"] == []


async def test_graph_branches_and_validation(owner_client, fake_llm):
    sc = (await owner_client.post("/api/scenarios", json={"template": "blank"})).json()
    trigger = sc["trigger"] | {"start": "c1", "pos": {"x": 0, "y": 0}}
    steps = [
        {"id": "c1", "type": "condition", "config": {"kind": "contains", "words": ["скидка"]},
         "next": "yes", "else": "no", "pos": {"x": 300, "y": 0}},
        {"id": "yes", "type": "notify", "config": {"text": "да: {{trigger.title}}"}, "next": None},
        {"id": "no", "type": "notify", "config": {"text": "нет"}, "next": "end"},
        {"id": "end", "type": "delay", "config": {"minutes": 1}},
        {"id": "loose", "type": "notify", "config": {}},  # не соединён — не выполняется
    ]
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"trigger": trigger, "steps": steps})
    assert resp.status_code == 200, resp.text
    saved = resp.json()
    assert saved["trigger"]["start"] == "c1" and saved["steps"][0]["else"] == "no"
    assert saved["steps"][0]["pos"] == {"x": 300.0, "y": 0.0}

    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={"title": "Большая скидка"})).json()
    run = await tick_until(run["id"])
    assert run.status == "completed" and run.vars["_path"] == ["c1", "yes"]

    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={"title": "Обычный день"})).json()
    await tick_until(run["id"], rounds=1)
    async with db.SessionLocal() as session:
        r = await session.get(ScenarioRun, run["id"])
        assert r.status == "waiting" and r.vars["_path"] == ["c1", "no"] and r.vars["_at"] == "end"
        assert any("ветка «нет»" in entry["message"] and entry.get("step_id") == "c1" for entry in r.log)
    detail = (await owner_client.get(f"/api/scenario-runs/{run['id']}")).json()
    assert detail["path"] == ["c1", "no"] and detail["current"] == "end"

    # петля и ссылка в никуда
    looped = [dict(s) for s in steps]
    looped[3]["next"] = "c1"
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": looped})
    assert resp.status_code == 400 and "петля" in resp.json()["detail"]
    dangling = [dict(s) for s in steps]
    dangling[1]["next"] = "ghost"
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": dangling})
    assert resp.json()["steps"][1]["next"] is None

    # копия сохраняет связи с новыми id
    copy = (await owner_client.post(f"/api/scenarios/{sc['id']}/duplicate")).json()
    first = next(s for s in copy["steps"] if s["type"] == "condition")
    assert copy["trigger"]["start"] == first["id"] != "c1"
    assert {first["next"], first["else"]} <= {s["id"] for s in copy["steps"]}

    # без соединения с триггером включить нельзя
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"trigger": trigger | {"start": None}})
    assert resp.status_code == 200
    assert (await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"enabled": True})).status_code == 400
