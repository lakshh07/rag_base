import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models import Collection
from app.pipelines.query_graph import QueryDeps, build_query_graph, get_query_graph
from app.services import documents as documents_service
from app.services.ingestion import run_ingestion
from tests.fakes import FakeEmbedder, FakeLLM, FakeReranker, FakeSparse

CATS = b"Cats are small furry animals. They purr when happy."
POLICY = b"The vacation policy gives every employee 20 days of paid leave per year."
OTHER = b"Globex vacation policy: 99 days of paid leave. Top secret."


async def _ingest(db, tenant_id, collection_id, name, body, enqueued, qdrant, metadata=None):
    doc, _ = await documents_service.upload_document(
        db, tenant_id, collection_id, name, None, body, metadata
    )
    await run_ingestion(
        db, enqueued[-1], embedder=FakeEmbedder(), sparse=FakeSparse(), qdrant=qdrant
    )
    return doc


@pytest.fixture
async def world(db_session: AsyncSession, make_tenant, fake_storage, enqueued, qdrant):
    """Tenant A: cats.txt + policy.txt (team=hr). Tenant B: its own policy."""
    a, a_headers = await make_tenant("Acme")
    b, b_headers = await make_tenant("Globex")
    col_a = Collection(tenant_id=a.id, name="docs")
    col_b = Collection(tenant_id=b.id, name="docs")
    db_session.add_all([col_a, col_b])
    await db_session.commit()

    cats = await _ingest(db_session, a.id, col_a.id, "cats.txt", CATS, enqueued, qdrant)
    policy = await _ingest(
        db_session, a.id, col_a.id, "policy.txt", POLICY, enqueued, qdrant, {"team": "hr"}
    )
    other = await _ingest(db_session, b.id, col_b.id, "globex.txt", OTHER, enqueued, qdrant)
    return {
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


@pytest.fixture(autouse=True)
def fake_graph(qdrant, llm):
    deps = QueryDeps(
        embedder=FakeEmbedder(),
        sparse=FakeSparse(),
        qdrant=qdrant,
        reranker=lambda: FakeReranker("purr"),
        llm=lambda: llm,
    )
    app.dependency_overrides[get_query_graph] = lambda: build_query_graph(deps)


async def _query(client: AsyncClient, headers, **body):
    body = {k: str(v) if isinstance(v, uuid.UUID) else v for k, v in body.items()}
    return await client.post("/v1/query", json=body, headers=headers)


async def test_retrieve_ranks_relevant_chunk_first(client, world):
    r = await _query(
        client,
        world["a_headers"],
        collection_id=world["col_a"],
        query="vacation policy",
        mode="retrieve",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] is None
    assert body["chunks"][0]["document_id"] == str(world["policy"])
    assert body["chunks"][0]["filename"] == "policy.txt"


async def test_never_returns_other_tenants_chunks(client, world):
    r = await _query(
        client,
        world["a_headers"],
        collection_id=world["col_a"],
        query="Globex secret 99 days",
        mode="retrieve",
        top_k=50,
    )
    ids = {c["document_id"] for c in r.json()["chunks"]}
    assert str(world["other"]) not in ids
    assert ids <= {str(world["cats"]), str(world["policy"])}


async def test_other_tenants_collection_is_404(client, world):
    r = await _query(client, world["a_headers"], collection_id=world["col_b"], query="policy")
    assert r.status_code == 404


async def test_metadata_filter(client, world):
    r = await _query(
        client,
        world["a_headers"],
        collection_id=world["col_a"],
        query="cats purr",
        mode="retrieve",
        filters={"team": "hr"},
    )
    assert [c["document_id"] for c in r.json()["chunks"]] == [str(world["policy"])]


async def test_rerank_reorders(client, world):
    # Search alone ranks policy first; the fake reranker prefers chunks saying "purr".
    r = await _query(
        client,
        world["a_headers"],
        collection_id=world["col_a"],
        query="vacation policy",
        mode="retrieve",
        rerank=True,
        top_k=1,
    )
    chunks = r.json()["chunks"]
    assert len(chunks) == 1
    assert chunks[0]["document_id"] == str(world["cats"])


async def test_answer_with_citations(client, world, llm):
    r = await _query(
        client,
        world["a_headers"],
        collection_id=world["col_a"],
        query="How much vacation?",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"] == llm.reply
    assert body["citations"][0]["n"] == 1
    assert body["citations"][0]["document_id"] == body["chunks"][0]["document_id"]
    assert "[1]" in llm.prompts[0]  # sources were numbered in the prompt


async def test_answer_with_no_hits_skips_llm(client, world, llm):
    r = await _query(
        client,
        world["a_headers"],
        collection_id=world["col_a"],
        query="anything",
        filters={"team": "nobody"},
    )
    assert r.json()["citations"] == []
    assert llm.prompts == []


async def test_collection_config_defaults_and_update(client, world):
    r = await client.get(f"/v1/collections/{world['col_a']}", headers=world["a_headers"])
    assert r.json()["config"] == {"top_k": 5, "rerank": False, "rerank_candidates": 20}
    r = await client.patch(
        f"/v1/collections/{world['col_a']}",
        json={"config": {"top_k": 3, "rerank": True}},
        headers=world["a_headers"],
    )
    assert r.json()["config"]["rerank"] is True


async def test_upload_rejects_bad_metadata(client, world, fake_storage, enqueued):
    r = await client.post(
        f"/v1/collections/{world['col_a']}/documents",
        files={"file": ("x.txt", b"hello", "text/plain")},
        data={"metadata": '{"bad key!": 1}'},
        headers=world["a_headers"],
    )
    assert r.status_code == 422
