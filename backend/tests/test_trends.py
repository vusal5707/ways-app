from datetime import timedelta

import pytest
from sqlalchemy import select

from app import db, scenarios, trends
from app.models import Scenario, ScenarioRun, ServiceKey, TrendItem, now
from app.security import encrypt
from app.store import get_setting

from .test_scenarios import IDEA_JSON, fake_llm, seed, tick_until  # noqa: F401

pytestmark = pytest.mark.anyio

GOOGLE_RSS = """<?xml version="1.0"?><rss xmlns:ht="https://trends.google.com/trending/rss" version="2.0"><channel>
<item><title>новогодний стол</title><ht:approx_traffic>20K+</ht:approx_traffic><ht:picture>https://p/1.jpg</ht:picture>
<ht:news_item><ht:news_item_title>Что приготовить</ht:news_item_title><ht:news_item_url>https://n/1</ht:news_item_url>
</ht:news_item></item>
<item><title>снегопад</title><ht:approx_traffic>500+</ht:approx_traffic></item>
</channel></rss>"""

YT = {"items": [
    {"id": "v1", "snippet": {"title": "Ёлка за 5 минут #diy", "channelTitle": "Канал", "tags": ["DIY", "новый год"],
                             "description": "", "thumbnails": {"medium": {"url": "https://i/1.jpg"}}},
     "statistics": {"viewCount": "120000", "likeCount": "500"}, "contentDetails": {"duration": "PT45S"}},
    {"id": "v2", "snippet": {"title": "Подарки", "tags": ["новый год", "подарки"], "description": "#diy"},
     "statistics": {"viewCount": "80000"}, "contentDetails": {"duration": "PT12M3S"}},
]}

TIKTOK = [
    {"type": "hashtag", "name": "#winterfit", "rank": 1, "videoViews": 1200000, "publishedVideoCount": 3000,
     "trendStage": "rising", "hashtagUrl": "https://www.tiktok.com/tag/winterfit", "industries": ["Apparel"]},
    {"type": "sound", "name": "Jingle", "soundId": "77", "soundAuthor": "Band", "videosInSample": 3,
     "linkedVideoUrl": "https://www.tiktok.com/music/x-77"},
]


def test_parsers():
    assert trends.parse_count("20K+") == 20000 and trends.parse_count("1,5 млн") == 1_500_000
    assert trends.parse_count("200+") == 200 and trends.parse_count("12,345") == 12345
    assert trends.iso_seconds("PT12M3S") == 723
    g = trends.parse_google(GOOGLE_RSS, "RU")
    assert [x["title"] for x in g] == ["новогодний стол", "снегопад"]
    assert g[0]["metric"] == 20000 and g[0]["url"] == "https://n/1" and g[0]["text"] == "Что приготовить"
    y = trends.parse_youtube(YT, "RU")
    videos = [x for x in y if x["kind"] == "video"]
    tags = {x["key"]: x for x in y if x["kind"] == "hashtag"}
    assert videos[0]["extra"]["short"] and not videos[1]["extra"]["short"]
    assert set(tags) == {"новый год", "diy"} and tags["новый год"]["metric"] == 200000
    t = trends.parse_tiktok(TIKTOK, "US")
    assert t[0]["title"] == "#winterfit" and t[0]["extra"]["stage"] == "rising"
    assert t[1]["title"] == "Jingle — Band" and t[1]["kind"] == "sound"


@pytest.fixture
def fake_sources(monkeypatch):
    data = {"google": GOOGLE_RSS}

    async def google(client, region):
        return trends.parse_google(data["google"], region)

    async def youtube(client, key, region, category=""):
        return trends.parse_youtube(YT, region)

    async def tiktok(client, key, actor, kind, region):
        return trends.parse_tiktok([r for r in TIKTOK if r["type"] == kind], region)

    monkeypatch.setattr(trends, "fetch_google", google)
    monkeypatch.setattr(trends, "fetch_youtube", youtube)
    monkeypatch.setattr(trends, "fetch_tiktok", tiktok)
    return data


async def test_collect_settings_and_page(owner_client, fake_sources):
    resp = await owner_client.put("/api/trends/settings", json={
        "enabled": True, "sources": {"google": True, "youtube": True, "tiktok": True},
        "regions": {"google": ["ru"], "youtube": ["RU"], "tiktok": ["US", "bad!"]}, "tiktok_kinds": ["hashtag", "sound"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["settings"]["regions"]["tiktok"] == ["US"]

    # без ключей YouTube и TikTok пишут понятную ошибку, Google собирается
    async with db.SessionLocal() as session:
        await trends.collect(session, force=True)
        state = await get_setting(session, "trends_state")
    assert state["google:RU"]["ok"] and state["google:RU"]["count"] == 2
    assert not state["youtube:RU"]["ok"] and "YouTube" in state["youtube:RU"]["message"]

    async with db.SessionLocal() as session:
        session.add(ServiceKey(service="youtube", secret=encrypt("yt"), hint="yt"))
        session.add(ServiceKey(service="apify", secret=encrypt("ap"), hint="ap"))
        await session.commit()
    # «Собрать сейчас» ставит флаг, воркер собирает всё
    assert (await owner_client.post("/api/trends/refresh")).json()["refreshing"]
    async with db.SessionLocal() as session:
        await trends.tick(session)
    page = (await owner_client.get("/api/trends")).json()
    kinds = {(i["source"], i["kind"]) for i in page["items"]}
    assert kinds == {("google", "topic"), ("youtube", "video"), ("youtube", "hashtag"), ("tiktok", "hashtag"),
                     ("tiktok", "sound")}
    assert not page["status"]["refreshing"] and all(s["ok"] for s in page["status"]["state"].values())
    assert all(i["new"] for i in page["items"])
    only = (await owner_client.get("/api/trends", params={"source": "tiktok", "kind": "hashtag"})).json()["items"]
    assert [i["title"] for i in only] == ["#winterfit"]

    # тренд пропал из выдачи — становится неактивным и не показывается
    fake_sources["google"] = GOOGLE_RSS.replace("<item><title>снегопад</title><ht:approx_traffic>500+</ht:approx_traffic></item>", "")
    async with db.SessionLocal() as session:
        await trends.collect(session, force=True, only="google")
    titles = [i["title"] for i in (await owner_client.get("/api/trends", params={"source": "google"})).json()["items"]]
    assert titles == ["новогодний стол"]


async def _collect():
    async with db.SessionLocal() as session:
        session.add(ServiceKey(service="youtube", secret=encrypt("yt"), hint="yt"))
        await session.commit()
        await trends.collect(session, force=True)


async def test_trends_trigger_and_idea(owner_client, fake_llm, fake_sources):  # noqa: F811
    await seed()
    await _collect()
    sc = (await owner_client.post("/api/scenarios", json={"template": "trend"})).json()
    assert sc["trigger"]["type"] == "trends"
    trig = sc["trigger"] | {"sources": ["google"], "max_per_check": 1}
    steps = sc["steps"]
    steps[2]["config"]["endpoint_id"] = "kling/t2v"
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"trigger": trig, "steps": steps, "enabled": True})
    assert resp.status_code == 200, resp.text

    async def fire():
        async with db.SessionLocal() as session:
            row = await session.get(Scenario, sc["id"])
            row.next_run_at = now() - timedelta(seconds=1)
            await session.commit()
        async with db.SessionLocal() as session:
            await scenarios.fire_due(session)

    # первая проверка только запоминает уже известные тренды
    await fire()
    assert (await owner_client.get(f"/api/scenarios/{sc['id']}/runs")).json() == []

    # появился новый тренд — запуск с его данными
    fake_sources["google"] = GOOGLE_RSS.replace("снегопад", "гирлянды своими руками")
    async with db.SessionLocal() as session:
        await trends.collect(session, force=True, only="google")
    await fire()
    runs = (await owner_client.get(f"/api/scenarios/{sc['id']}/runs")).json()
    assert len(runs) == 1 and runs[0]["title"] == "гирлянды своими руками" and runs[0]["source"] == "trends"
    run = await tick_until(runs[0]["id"])
    assert run.status == "completed", run.log
    assert any("Тренд" in p or "гирлянды" in p for _, p in fake_llm["calls"])
    await fire()
    assert len((await owner_client.get(f"/api/scenarios/{sc['id']}/runs")).json()) == 1

    # ручной запуск без данных берёт верхний неиспользованный тренд
    resp = await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["title"] == "новогодний стол"


async def test_idea_step_with_trends_and_trend_page_actions(owner_client, fake_llm, fake_sources):  # noqa: F811
    await seed()
    await _collect()
    fake_llm["answers"]["text"] = IDEA_JSON.replace("}", ', "trend": "новогодний стол"}')
    sc = (await owner_client.post("/api/scenarios", json={"template": "trend_autopilot"})).json()
    steps = sc["steps"]
    assert steps[0]["config"]["use_trends"]
    steps[1]["config"]["endpoint_id"] = "kling/t2v"
    await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"steps": steps})
    run = (await owner_client.post(f"/api/scenarios/{sc['id']}/run", json={})).json()
    done = await tick_until(run["id"])
    assert done.status == "completed", done.log
    prompt = fake_llm["calls"][0][1]
    assert "Что сейчас в трендах" in prompt and "новогодний стол" in prompt and "#diy" in prompt
    assert done.vars["idea"]["trend"] == "новогодний стол"
    async with db.SessionLocal() as session:
        row = await session.get(Scenario, sc["id"])
        assert row.state["used_trends"] == ["новогодний стол"]

    # со страницы трендов: идея ролика и запуск своего сценария по тренду
    item = (await owner_client.get("/api/trends", params={"source": "google"})).json()["items"][0]
    fake_llm["answers"]["text"] = IDEA_JSON
    idea = (await owner_client.post(f"/api/trends/{item['id']}/idea", json={"brief": "канал про еду"})).json()
    assert idea["title"] == "Кот-астронавт" and idea["prompt"]
    assert "канал про еду" in fake_llm["calls"][-1][1] and item["title"] in fake_llm["calls"][-1][1]
    resp = await owner_client.post(f"/api/trends/{item['id']}/run", json={"scenario_id": sc["id"]})
    assert resp.status_code == 200, resp.text
    assert resp.json()["source"] == "trends" and resp.json()["trigger_data"]["title"] == item["title"]


async def test_trends_validation(owner_client):
    sc = (await owner_client.post("/api/scenarios", json={"template": "blank"})).json()
    resp = await owner_client.patch(f"/api/scenarios/{sc['id']}", json={"trigger": {
        "type": "trends", "sources": ["google", "myspace"], "kinds": ["topic"], "regions": ["ru"],
        "check_minutes": 1, "max_per_check": 99}})
    t = resp.json()["trigger"]
    assert t["sources"] == ["google"] and t["regions"] == ["RU"] and t["check_minutes"] == 10 and t["max_per_check"] == 5
    resp = await owner_client.put("/api/trends/settings", json={"tiktok_actor": "bad actor"})
    assert resp.status_code == 400
    async with db.SessionLocal() as session:
        assert (await session.scalars(select(TrendItem))).all() == []
        assert (await session.scalars(select(ScenarioRun))).all() == []

