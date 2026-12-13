import os
import tempfile

os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://postgres@/ways_test?host=/tmp&port=5544")
os.environ["MEDIA_DIR"] = tempfile.mkdtemp(prefix="ways-media-")
os.environ["STATE_DIR"] = tempfile.mkdtemp(prefix="ways-state-")
os.environ["SECRET_KEY"] = "test-secret"
os.environ["OWNER_EMAIL"] = "owner@example.com"
os.environ["OWNER_PASSWORD"] = "password123"
os.environ["PUBLIC_BASE_URL"] = "https://ways.example.com"

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy.ext.asyncio import create_async_engine  # noqa: E402

from app import db  # noqa: E402
from app.config import settings  # noqa: E402


@pytest_asyncio.fixture
async def app_client():
    from sqlalchemy.pool import NullPool
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(db.Base.metadata.drop_all)
        await conn.run_sync(db.Base.metadata.create_all)
    await engine.dispose()
    db.engine = create_async_engine(settings.database_url, poolclass=NullPool)
    from sqlalchemy.ext.asyncio import async_sessionmaker
    db.SessionLocal = async_sessionmaker(db.engine, expire_on_commit=False)
    from app.main import app, ensure_owner
    await ensure_owner()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await db.engine.dispose()


@pytest_asyncio.fixture
async def owner_client(app_client):
    resp = await app_client.post("/api/auth/login", json={"email": "owner@example.com", "password": "password123"})
    assert resp.status_code == 200, resp.text
    return app_client


@pytest.fixture
def anyio_backend():
    return "asyncio"
