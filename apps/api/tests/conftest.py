"""Test harness. Runs against a real PostgreSQL database (`insani_test`).

Override with TEST_DATABASE_URL. Every test starts from empty tables.
"""

import inspect
import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+asyncpg://insani:insani@localhost:5432/insani_test"
)
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["API_PUBLIC_URL"] = "https://api.insani-test.com"
os.environ["WEB_PUBLIC_URL"] = "https://app.insani-test.com"
os.environ["DEVELOPMENT_SOURCE"] = "mock"
os.environ["BUSINESS_SOURCE"] = "mock"
os.environ["DISCOVERY_INTERVAL_HOURS"] = "0"
os.environ["EXTERNAL_ACTIONS_ENABLED"] = "false"

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from insani_api.core.db import async_session_factory, engine  # noqa: E402
from insani_api.core.security import hash_password  # noqa: E402
from insani_api.main import app  # noqa: E402
from insani_api.models import Base, Organization, User  # noqa: E402

PASSWORD = "correct-horse-battery"


def pytest_collection_modifyitems(items):
    # One event loop for the whole session, so the module-level engine's
    # connection pool is never used from two loops.
    marker = pytest.mark.asyncio(loop_scope="session")
    for item in items:
        if inspect.iscoroutinefunction(getattr(item, "function", None)):
            item.add_marker(marker, append=False)


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _schema():
    assert "test" in os.environ["DATABASE_URL"], "refusing to run against a non-test database"
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pg_trgm"))
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _clean():
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def factory():
    return async_session_factory


async def bootstrap(client, email="admin@insani-test.com") -> dict:
    r = await client.post(
        "/v1/auth/bootstrap",
        json={
            "organization_name": "Insani Test",
            "name": "Admin",
            "email": email,
            "password": PASSWORD,
        },
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest_asyncio.fixture
async def admin(client) -> dict:
    return await bootstrap(client)


async def login(client, email) -> dict:
    r = await client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def make_user(client, admin, email, role) -> dict:
    r = await client.post(
        "/v1/users",
        headers=admin,
        json={"name": role, "email": email, "password": PASSWORD, "role": role},
    )
    assert r.status_code == 201, r.text
    return await login(client, email)


@pytest_asyncio.fixture
async def other_org(client) -> dict:
    """An admin in a second organization (bootstrap only works once)."""
    async with async_session_factory() as db:
        org = Organization(name="Other Org", slug="other-org")
        db.add(org)
        await db.flush()
        db.add(
            User(
                organization_id=org.id,
                email="other@insani-test.com",
                name="Other",
                role="admin",
                password_hash=hash_password(PASSWORD),
            )
        )
        await db.commit()
    return await login(client, "other@insani-test.com")
