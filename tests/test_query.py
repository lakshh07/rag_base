import uuid

import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.usefixtures("fake_graph")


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
