import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models import IngestionJob
from app.services.ingestion import mark_failed

pytestmark = pytest.mark.usefixtures("fake_storage")


async def _collection(client: AsyncClient, headers: dict[str, str]) -> str:
    r = await client.post("/v1/collections", json={"name": "docs"}, headers=headers)
    return r.json()["id"]


async def _upload(client, headers, cid, name="a.md", body=b"# Hello\nworld"):
    return await client.post(
        f"/v1/collections/{cid}/documents", files={"file": (name, body)}, headers=headers
    )


async def test_upload_queues_job(client, make_tenant, enqueued):
    _, h = await make_tenant()
    cid = await _collection(client, h)
    r = await _upload(client, h, cid)
    assert r.status_code == 202
    assert r.json()["status"] == "queued"
    assert len(enqueued) == 1


async def test_duplicate_upload_returns_existing(client, make_tenant, enqueued):
    _, h = await make_tenant()
    cid = await _collection(client, h)
    first = await _upload(client, h, cid)
    second = await _upload(client, h, cid, name="renamed.md")  # same bytes
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert len(enqueued) == 1


async def test_unsupported_type(client, make_tenant, enqueued):
    _, h = await make_tenant()
    cid = await _collection(client, h)
    assert (await _upload(client, h, cid, name="x.exe")).status_code == 415


async def test_other_tenant_cannot_see_or_upload(client, make_tenant, enqueued):
    _, a = await make_tenant("A")
    _, b = await make_tenant("B")
    cid = await _collection(client, a)
    doc_id = (await _upload(client, a, cid)).json()["id"]
    assert (await client.get(f"/v1/documents/{doc_id}", headers=b)).status_code == 404
    assert (await _upload(client, b, cid)).status_code == 404


async def test_empty_file_rejected(client, make_tenant, enqueued):
    _, h = await make_tenant()
    cid = await _collection(client, h)
    r = await _upload(client, h, cid, body=b"")
    assert r.status_code == 400
    assert enqueued == []


async def test_reupload_of_failed_document_requeues(client, make_tenant, enqueued, db_session):
    tenant, h = await make_tenant()
    cid = await _collection(client, h)
    first = (await _upload(client, h, cid)).json()
    await mark_failed(db_session, enqueued[0], "boom")

    r = await _upload(client, h, cid)
    assert r.status_code == 202
    assert r.json()["id"] == first["id"]
    assert r.json()["status"] == "queued"
    assert r.json()["error"] is None
    assert len(enqueued) == 2 and enqueued[0] != enqueued[1]  # new job, history kept

    jobs = (
        await db_session.scalars(
            select(IngestionJob).where(
                IngestionJob.tenant_id == tenant.id,
                IngestionJob.document_id == uuid.UUID(first["id"]),
            )
        )
    ).all()
    assert sorted(j.status for j in jobs) == ["failed", "queued"]
