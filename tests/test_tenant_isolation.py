"""Cross-tenant leakage: tenant B must never see, change or retrieve tenant A's data.

Every route that takes an id is tried with B's key and A's ids. Then the vector store
itself is checked, below the API, so a missing filter can't hide behind a 404.
"""

import uuid

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.models import Document
from app.services import vector_store
from tests.conftest import POLICY
from tests.fakes import FakeEmbedder, FakeSparse

pytestmark = pytest.mark.usefixtures("fake_graph")

FILE = {"file": ("x.txt", b"tenant B trying to write", "text/plain")}


def _attempts(w: dict) -> list[tuple[str, str, dict]]:
    """(method, url, kwargs) for every route that takes a collection or document id."""
    col, doc = w["col_a"], w["policy"]
    query = {"collection_id": str(col), "query": "vacation policy"}
    return [
        ("GET", f"/v1/collections/{col}", {}),
        ("PATCH", f"/v1/collections/{col}", {"json": {"name": "hijacked"}}),
        ("DELETE", f"/v1/collections/{col}", {}),
        ("POST", f"/v1/collections/{col}/documents", {"files": FILE}),
        ("GET", f"/v1/documents/{doc}", {}),
        ("PUT", f"/v1/documents/{doc}", {"files": FILE}),
        ("DELETE", f"/v1/documents/{doc}", {}),
        ("POST", "/v1/query", {"json": query}),
        ("POST", "/v1/query", {"json": {**query, "mode": "retrieve"}}),
        ("POST", "/v1/query/stream", {"json": query}),
    ]


def _all_points(qdrant) -> list[dict]:
    points, _ = qdrant.scroll(settings.qdrant_collection, limit=10_000, with_payload=True)
    return [p.payload or {} for p in points]


async def test_tenant_b_gets_404_for_everything_of_tenant_a(client, world, qdrant, db_session):
    points_before = len(_all_points(qdrant))
    for method, url, kwargs in _attempts(world):
        r = await client.request(method, url, headers=world["b_headers"], **kwargs)
        # 404, not 403: B can't even learn that A's ids exist.
        assert r.status_code == 404, f"{method} {url} -> {r.status_code} {r.text}"

    # ...and none of those attempts changed anything of A's.
    r = await client.get(f"/v1/collections/{world['col_a']}", headers=world["a_headers"])
    assert r.json()["name"] == "docs"
    doc = await db_session.get(Document, world["policy"])
    assert doc is not None
    assert doc.version == 1
    assert len(_all_points(qdrant)) == points_before


async def test_same_file_in_two_tenants_stays_separate(world, ingest, db_session, qdrant):
    """Dedupe is per collection: B uploading A's exact file gets its own copy."""
    b_doc = await ingest(world["b"], world["col_b"], "policy.txt", POLICY)
    assert b_doc.id != world["policy"]
    owners = {p["tenant_id"] for p in _all_points(qdrant) if "20 days" in p["text"]}
    assert owners == {str(world["a"]), str(world["b"])}


@pytest.mark.parametrize("rerank", [False, True])
@pytest.mark.parametrize("mode", ["retrieve", "answer"])
async def test_query_returns_only_own_chunks(client, world, mode, rerank):
    # Tenant B asks about A's content (and its own), with a huge top_k.
    r = await client.post(
        "/v1/query",
        json={
            "collection_id": str(world["col_b"]),
            "query": "cats purr vacation policy 20 days paid leave",
            "mode": mode,
            "rerank": rerank,
            "top_k": 50,
        },
        headers=world["b_headers"],
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert {c["document_id"] for c in body["chunks"]} == {str(world["other"])}
    assert {c["document_id"] for c in body["citations"]} <= {str(world["other"])}


async def test_every_vector_belongs_to_its_documents_tenant(world, qdrant, db_session):
    """Payload tenant_id must match Postgres: a wrong payload would leak through filters."""
    rows = await db_session.execute(select(Document.id, Document.tenant_id))
    owners = {r.id: r.tenant_id for r in rows}
    points = _all_points(qdrant)
    assert points
    for p in points:
        assert p["tenant_id"] == str(owners[uuid.UUID(p["document_id"])])


async def test_search_layer_filters_even_with_a_forged_collection_id(world, qdrant):
    """Below the API: B's tenant id + A's collection id must find nothing."""
    q = "vacation policy 20 days"
    hits = vector_store.hybrid_search(
        qdrant,
        tenant_id=world["b"],
        collection_id=world["col_a"],
        dense=FakeEmbedder().embed([q])[0],
        sparse=FakeSparse().embed_query(q),
        limit=50,
    )
    assert hits == []


async def test_metadata_filter_cannot_widen_the_search(client, world):
    """filters={"tenant_id": A} matches metadata.tenant_id, never the real tenant field."""
    r = await client.post(
        "/v1/query",
        json={
            "collection_id": str(world["col_b"]),
            "query": "vacation policy",
            "mode": "retrieve",
            "filters": {"tenant_id": str(world["a"])},
        },
        headers=world["b_headers"],
    )
    assert r.status_code == 200
    assert r.json()["chunks"] == []
