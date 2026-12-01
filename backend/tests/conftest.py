from __future__ import annotations

import os

os.environ["BLOGFLOW_ENV_FILE"] = ""  # never read a developer .env (real API keys) during tests
os.environ.setdefault("BLOGFLOW_ENV", "test")
for _k in [k for k in os.environ if k.startswith("BLOGFLOW_") and k.endswith("_API_KEY")]:
    del os.environ[_k]  # nor keys exported in the shell
os.environ["BLOGFLOW_ALLOW_PRIVATE_FETCH"] = "false"
os.environ["BLOGFLOW_FETCH_PER_HOST_DELAY_S"] = "0"

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.config import get_settings


@pytest_asyncio.fixture
async def engine(tmp_path):
    import app.models  # noqa: F401
    from app.database import session as sess
    from app.database.base import Base

    get_settings.cache_clear()
    eng = sess.init_engine(f"sqlite+aiosqlite:///{tmp_path}/test.db")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def client(engine):
    from app.main import create_app

    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def register_user(client: AsyncClient, email: str = "a@example.com", password: str = "Str0ngPassw0rd") -> dict:
    r = await client.post("/api/v1/auth/register", json={"email": email, "password": password, "display_name": "T"})
    assert r.status_code == 201, r.text
    return r.json()


@pytest_asyncio.fixture
async def auth(client):
    tokens = await register_user(client)
    return {"Authorization": f"Bearer {tokens['access_token']}"}, tokens
