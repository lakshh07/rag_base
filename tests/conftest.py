import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.db import Base, get_session
from app.main import app
from app.models import Tenant
from app.services import documents as documents_service
from app.services import storage, vector_store
from app.services.tenants import create_tenant

TEST_DB_URL = make_url(settings.database_url).set(database="rag_base_test")
ADMIN_KEY = "test-admin-key"


async def _reset_test_db() -> None:
    # 1) Create the test database if missing (must connect to another DB to do this).
    admin_engine = create_async_engine(
        make_url(settings.database_url).set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        poolclass=NullPool,
    )
    async with admin_engine.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :name"),
            {"name": TEST_DB_URL.database},
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{TEST_DB_URL.database}"'))
    await admin_engine.dispose()

    # 2) Fresh schema.
    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _test_db() -> None:
    # Sync fixture + asyncio.run: avoids sharing an event loop across tests.
    asyncio.run(_reset_test_db())


@pytest.fixture(autouse=True)
def _admin_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "admin_api_key", SecretStr(ADMIN_KEY))


@pytest.fixture
def admin_headers() -> dict[str, str]:
    return {"X-Admin-Key": ADMIN_KEY}


@pytest.fixture
async def db_session() -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(TEST_DB_URL, poolclass=NullPool)
    async with engine.connect() as conn:
        outer = await conn.begin()
        session = AsyncSession(
            bind=conn,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await outer.rollback()
    await engine.dispose()


@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncIterator[AsyncClient]:
    async def _override_session() -> AsyncIterator[AsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _override_session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def make_tenant(
    db_session: AsyncSession,
) -> Callable[..., Awaitable[tuple[Tenant, dict[str, str]]]]:

    async def _make(name: str = "Acme") -> tuple[Tenant, dict[str, str]]:
        tenant, _, key = await create_tenant(db_session, name)
        return tenant, {"Authorization": f"Bearer {key}"}

    return _make


@pytest.fixture
def fake_storage(monkeypatch: pytest.MonkeyPatch) -> dict[str, bytes]:
    blobs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "put_object", lambda key, data, ct: blobs.__setitem__(key, data))
    monkeypatch.setattr(storage, "get_object", lambda key: blobs[key])
    monkeypatch.setattr(storage, "delete_object", lambda key: blobs.pop(key, None))
    return blobs


@pytest.fixture
def enqueued(monkeypatch: pytest.MonkeyPatch) -> list[uuid.UUID]:
    jobs: list[uuid.UUID] = []
    monkeypatch.setattr(documents_service, "_enqueue", jobs.append)
    return jobs


@pytest.fixture
def qdrant(monkeypatch: pytest.MonkeyPatch):
    """Fresh, empty Qdrant collection just for tests."""
    monkeypatch.setattr(settings, "qdrant_collection", "chunks_test")
    client = vector_store.make_client()
    if client.collection_exists("chunks_test"):
        client.delete_collection("chunks_test")
    vector_store.ensure_collection(client)
    return client
