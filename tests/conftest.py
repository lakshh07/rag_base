import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator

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
from app.models import Collection, Document, Tenant
from app.pipelines.query_graph import QueryDeps, build_query_graph, get_query_graph
from app.services import documents as documents_service
from app.services import storage, vector_store
from app.services.ingestion import run_ingestion
from app.services.rate_limit import RateLimiter, get_rate_limiter
from app.services.tenants import create_tenant
from tests.fakes import FakeEmbedder, FakeLLM, FakeReranker, FakeSparse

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


@pytest.fixture(autouse=True)
async def rate_limiter() -> AsyncIterator[RateLimiter]:
    """Real Redis, but a fresh client per test (each test has its own event loop).

    Tenants are new in every test, so their buckets never collide.
    """
    limiter = RateLimiter(settings.redis_url)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    yield limiter
    app.dependency_overrides.pop(get_rate_limiter, None)
    await limiter.aclose()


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
    app.dependency_overrides.pop(get_session, None)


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

    def delete_prefix(prefix: str) -> None:
        for key in [k for k in blobs if k.startswith(prefix)]:
            del blobs[key]

    monkeypatch.setattr(storage, "delete_prefix", delete_prefix)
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


# --- Ingested data + fake query pipeline (used by query, streaming, lifecycle, isolation) ---

CATS = b"Cats are small furry animals. They purr when happy."
POLICY = b"The vacation policy gives every employee 20 days of paid leave per year."
OTHER = b"Globex vacation policy: 99 days of paid leave. Top secret."

Ingest = Callable[..., Awaitable[Document]]


@pytest.fixture
def run_latest_job(db_session: AsyncSession, enqueued: list[uuid.UUID], qdrant):
    """Run the most recently enqueued ingestion job, like the worker would."""

    async def _run() -> None:
        await run_ingestion(
            db_session, enqueued[-1], embedder=FakeEmbedder(), sparse=FakeSparse(), qdrant=qdrant
        )

    return _run


@pytest.fixture
def ingest(db_session: AsyncSession, fake_storage, run_latest_job) -> Ingest:
    async def _ingest(tenant_id, collection_id, name, body, metadata=None) -> Document:
        doc, _ = await documents_service.upload_document(
            db_session, tenant_id, collection_id, name, None, body, metadata
        )
        await run_latest_job()
        return doc

    return _ingest


@pytest.fixture
async def world(db_session: AsyncSession, make_tenant, ingest: Ingest) -> dict:
    """Tenant A: cats.txt + policy.txt (team=hr). Tenant B: its own policy."""
    a, a_headers = await make_tenant("Acme")
    b, b_headers = await make_tenant("Globex")
    col_a = Collection(tenant_id=a.id, name="docs")
    col_b = Collection(tenant_id=b.id, name="docs")
    db_session.add_all([col_a, col_b])
    await db_session.commit()

    cats = await ingest(a.id, col_a.id, "cats.txt", CATS)
    policy = await ingest(a.id, col_a.id, "policy.txt", POLICY, {"team": "hr"})
    other = await ingest(b.id, col_b.id, "globex.txt", OTHER)
    return {
        "a": a.id,
        "b": b.id,
        "a_headers": a_headers,
        "b_headers": b_headers,
        "col_a": col_a.id,
        "col_b": col_b.id,
        "cats": cats.id,
        "policy": policy.id,
        "other": other.id,
    }


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM("Employees get 20 days of paid leave per year [1].")


@pytest.fixture
def fake_graph(qdrant, llm: FakeLLM) -> Iterator[QueryDeps]:
    """Point /v1/query at fake providers. Tests may swap deps.llm / deps.reranker."""
    deps = QueryDeps(
        embedder=FakeEmbedder(),
        sparse=FakeSparse(),
        qdrant=qdrant,
        reranker=lambda: FakeReranker("purr"),
        llm=lambda: llm,
    )
    app.dependency_overrides[get_query_graph] = lambda: build_query_graph(deps)
    yield deps
    app.dependency_overrides.pop(get_query_graph, None)
