"""Replace (new version) and delete: no orphaned vectors or files, ever."""

import uuid

from qdrant_client import models
from sqlalchemy import func, select

from app.core.config import settings
from app.models import Document, DocumentStatus, IngestionJob
from app.services import documents as documents_service
from app.services.ingestion import run_ingestion
from tests.conftest import CATS, POLICY
from tests.fakes import FakeEmbedder, FakeSparse

POLICY_V2 = b"The vacation policy now gives every employee 25 days of paid leave."


def _points(qdrant, document_id: uuid.UUID) -> list[dict]:
    flt = models.Filter(
        must=[
            models.FieldCondition(
                key="document_id", match=models.MatchValue(value=str(document_id))
            )
        ]
    )
    points, _ = qdrant.scroll(
        settings.qdrant_collection, scroll_filter=flt, limit=1000, with_payload=True
    )
    return [p.payload or {} for p in points]


async def _put(client, world, doc_id, body: bytes, name="policy.txt", **form):
    return await client.put(
        f"/v1/documents/{doc_id}",
        files={"file": (name, body, "text/plain")},
        data=form,
        headers=world["a_headers"],
    )


# --- delete -------------------------------------------------------------------------------


async def test_delete_removes_row_jobs_vectors_and_file(
    client, world, qdrant, fake_storage, db_session
):
    key = (await db_session.get(Document, world["policy"])).storage_key
    assert _points(qdrant, world["policy"])
    assert key in fake_storage

    r = await client.delete(f"/v1/documents/{world['policy']}", headers=world["a_headers"])
    assert r.status_code == 204

    assert _points(qdrant, world["policy"]) == []
    assert key not in fake_storage
    r = await client.get(f"/v1/documents/{world['policy']}", headers=world["a_headers"])
    assert r.status_code == 404
    jobs = await db_session.scalar(
        select(func.count()).where(IngestionJob.document_id == world["policy"])
    )
    assert jobs == 0
    assert _points(qdrant, world["cats"])  # neighbours untouched


async def test_delete_twice_is_404(client, world):
    url = f"/v1/documents/{world['cats']}"
    assert (await client.delete(url, headers=world["a_headers"])).status_code == 204
    assert (await client.delete(url, headers=world["a_headers"])).status_code == 404


async def test_worker_discards_output_if_deleted_mid_run(world, qdrant, db_session, enqueued):
    doc, _ = await documents_service.upload_document(
        db_session, world["a"], world["col_a"], "late.txt", None, b"late arriving text"
    )

    class DeletedWhileEmbedding(FakeEmbedder):
        def embed(self, texts, usage=None):
            doc.status = DocumentStatus.DELETING  # what DELETE does first (autoflushed)
            return super().embed(texts, usage)

    await run_ingestion(
        db_session,
        enqueued[-1],
        embedder=DeletedWhileEmbedding(),
        sparse=FakeSparse(),
        qdrant=qdrant,
    )
    assert _points(qdrant, doc.id) == []


async def test_delete_collection_removes_vectors_and_files(client, world, qdrant, fake_storage):
    prefix = f"{world['a']}/{world['col_a']}/"
    assert any(k.startswith(prefix) for k in fake_storage)

    r = await client.delete(f"/v1/collections/{world['col_a']}", headers=world["a_headers"])
    assert r.status_code == 204

    assert _points(qdrant, world["cats"]) == []
    assert _points(qdrant, world["policy"]) == []
    assert not any(k.startswith(prefix) for k in fake_storage)
    assert _points(qdrant, world["other"])  # other tenant untouched


# --- replace ------------------------------------------------------------------------------


async def test_replace_indexes_new_version_and_drops_old(
    client, world, qdrant, fake_storage, enqueued, run_latest_job
):
    old_keys = {k for k in fake_storage if str(world["policy"]) in k}
    r = await _put(client, world, world["policy"], POLICY_V2, name="policy-2025.txt")
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["version"] == 2
    assert body["status"] == "queued"
    assert body["filename"] == "policy-2025.txt"

    # Until the new version is indexed, the old one is still searchable.
    assert {p["document_version"] for p in _points(qdrant, world["policy"])} == {1}

    await run_latest_job()
    points = _points(qdrant, world["policy"])
    assert {p["document_version"] for p in points} == {2}
    assert "25 days" in points[0]["text"]
    assert points[0]["metadata"] == {"team": "hr"}  # kept: no metadata field sent
    assert not old_keys & set(fake_storage)  # old file deleted


async def test_query_reports_the_version_each_source_came_from(
    client, world, fake_graph, run_latest_job
):
    async def versions() -> tuple[set[int], set[int]]:
        r = await client.post(
            "/v1/query",
            json={
                "collection_id": str(world["col_a"]),
                "query": "vacation policy",
                "filters": {"team": "hr"},  # only the policy document
            },
            headers=world["a_headers"],
        )
        assert r.status_code == 200, r.text
        body = r.json()
        return (
            {c["document_version"] for c in body["chunks"]},
            {c["document_version"] for c in body["citations"]},
        )

    r = await _put(client, world, world["policy"], POLICY_V2)
    assert r.json()["version"] == 2
    # v2 isn't indexed yet: the answer still comes from v1 and says so.
    assert await versions() == ({1}, {1})

    await run_latest_job()
    assert await versions() == ({2}, {2})


async def test_replace_can_change_metadata(client, world, qdrant, run_latest_job):
    r = await _put(client, world, world["policy"], POLICY_V2, metadata='{"team": "legal"}')
    assert r.status_code == 202
    await run_latest_job()
    assert _points(qdrant, world["policy"])[0]["metadata"] == {"team": "legal"}


async def test_replace_with_same_file_is_noop(client, world, enqueued):
    before = len(enqueued)
    r = await _put(client, world, world["policy"], POLICY)
    assert r.status_code == 200
    assert r.json()["version"] == 1
    assert len(enqueued) == before


async def test_replace_with_content_of_another_document_is_409(client, world):
    r = await _put(client, world, world["policy"], CATS)
    assert r.status_code == 409


async def test_worker_for_old_version_discards_output(world, qdrant, db_session, enqueued):
    """v1 job is still embedding when v2 is uploaded: v1 must not overwrite v2."""
    doc = await db_session.get(Document, world["policy"])
    job = await db_session.scalar(select(IngestionJob).where(IngestionJob.document_id == doc.id))
    job_id = job.id
    job.status = DocumentStatus.QUEUED  # pretend v1's job is being redelivered
    await db_session.commit()

    class ReplacedWhileEmbedding(FakeEmbedder):
        def embed(self, texts, usage=None):
            doc.version = 2  # what PUT does (autoflushed before the worker's check)
            return super().embed(texts, usage)

    await run_ingestion(
        db_session, job_id, embedder=ReplacedWhileEmbedding(), sparse=FakeSparse(), qdrant=qdrant
    )
    assert _points(qdrant, world["policy"]) == []  # v1 points removed; v2 job will write its own
    await db_session.refresh(job)
    assert job.error == "Superseded by version 2"
