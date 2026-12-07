import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Collection, DocumentStatus
from app.services import documents as documents_service
from app.services import vector_store
from app.services.ingestion import PermanentIngestionError, mark_failed, run_ingestion


class FakeEmbedder:
    dim = settings.embedding_dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [[(len(t) % 10 + 1) / 10] * self.dim for t in texts]


@pytest.fixture
def qdrant(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "qdrant_collection", "chunks_test")
    client = vector_store.make_client()
    if client.collection_exists("chunks_test"):
        client.delete_collection("chunks_test")
    vector_store.ensure_collection(client)
    return client


async def _setup(db: AsyncSession, make_tenant, body: bytes, name: str = "a.txt"):
    tenant, _ = await make_tenant()
    col = Collection(tenant_id=tenant.id, name="c")
    db.add(col)
    await db.commit()
    doc, _ = await documents_service.upload_document(db, tenant.id, col.id, name, None, body)
    return tenant, doc


async def test_happy_path_and_idempotent(db_session, make_tenant, fake_storage, enqueued, qdrant):
    tenant, doc = await _setup(db_session, make_tenant, b"hello world " * 500)
    job_id = enqueued[0]

    await run_ingestion(db_session, job_id, embedder=FakeEmbedder(), qdrant=qdrant)
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.READY
    assert doc.chunk_count > 1
    n = vector_store.count_document_points(qdrant, tenant.id, doc.id)
    assert n == doc.chunk_count

    # Re-run (simulate redelivery after resetting status): still no duplicate vectors.
    doc.status = DocumentStatus.QUEUED
    from app.models import IngestionJob

    job = await db_session.get(IngestionJob, job_id)
    job.status = DocumentStatus.QUEUED
    await db_session.commit()
    await run_ingestion(db_session, job_id, embedder=FakeEmbedder(), qdrant=qdrant)
    assert vector_store.count_document_points(qdrant, tenant.id, doc.id) == n


async def test_empty_text_fails_permanently(
    db_session, make_tenant, fake_storage, enqueued, qdrant
):
    _, doc = await _setup(db_session, make_tenant, b"   \n  ")
    with pytest.raises(PermanentIngestionError):
        await run_ingestion(db_session, enqueued[0], embedder=FakeEmbedder(), qdrant=qdrant)
    await mark_failed(db_session, enqueued[0], "No text found")
    await db_session.refresh(doc)
    assert doc.status == DocumentStatus.FAILED
