import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.models import Document, DocumentStatus, IngestionJob, UsageKind
from app.providers import parsers
from app.providers.embeddings import Embedder
from app.providers.sparse import SparseEncoder
from app.providers.usage import TokenUsage
from app.services import metering, storage, vector_store
from app.services.chunking import chunk_pages


class PermanentIngestionError(Exception):
    """Retrying won't help (corrupt file, no text...)."""


@asynccontextmanager
async def worker_session() -> AsyncIterator[AsyncSession]:
    # Fresh engine per task: each Celery task runs its own asyncio.run() event loop.
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()


async def _load(session: AsyncSession, job_id: uuid.UUID) -> tuple[IngestionJob, Document] | None:
    job = await session.get(IngestionJob, job_id)
    if job is None:
        return None
    doc = await session.scalar(
        select(Document).where(Document.id == job.document_id, Document.tenant_id == job.tenant_id)
    )
    return (job, doc) if doc else None


async def run_ingestion(
    session: AsyncSession,
    job_id: uuid.UUID,
    *,
    embedder: Embedder,
    sparse: SparseEncoder,
    qdrant: QdrantClient,
) -> None:
    loaded = await _load(session, job_id)
    if loaded is None:
        return  # deleted meanwhile
    job, doc = loaded
    if job.status == DocumentStatus.READY or doc.status == DocumentStatus.DELETING:
        return  # duplicate delivery / being deleted
    version = doc.version  # the version this run indexes

    job.status = doc.status = DocumentStatus.PROCESSING
    job.attempts += 1
    job.started_at = datetime.now(UTC)
    job.error = doc.error = None
    await session.commit()

    data = storage.get_object(doc.storage_key)
    try:
        pages = parsers.parse(data, doc.mime_type)
    except Exception as e:
        raise PermanentIngestionError(f"Could not parse file: {e}") from e
    chunks = chunk_pages(pages, settings.chunk_size, settings.chunk_overlap)
    if not chunks:
        raise PermanentIngestionError("No text found in document")

    texts = [c.text for c in chunks]
    tokens, start = TokenUsage(), time.perf_counter()
    vectors = embedder.embed(texts, tokens)
    sparse_vector = sparse.embed(texts)
    # Save the cost right away: it was spent even if a later step fails.
    record = metering.UsageRecord(
        UsageKind.EMBED, embedder.model, tokens.input_tokens, 0, metering.ms_since(start)
    )
    metering.add_events(session, doc.tenant_id, doc.collection_id, [record])
    await session.commit()
    vector_store.upsert_document_chunks(
        qdrant,
        tenant_id=doc.tenant_id,
        collection_id=doc.collection_id,
        document_id=doc.id,
        version=version,
        chunks=chunks,
        vectors=vectors,
        sparse_vectors=sparse_vector,
        metadata=doc.meta,
    )

    # Embedding takes a while: the document may have been replaced or deleted meanwhile.
    # Check AFTER writing, so whoever changed it either deletes our points or we do.
    current = (
        await session.execute(
            select(Document.version, Document.status).where(
                Document.id == doc.id, Document.tenant_id == doc.tenant_id
            )
        )
    ).first()
    if current is None or current.status == DocumentStatus.DELETING or current.version != version:
        vector_store.delete_version(qdrant, doc.tenant_id, doc.id, version)
        if current is not None and current.status != DocumentStatus.DELETING:
            job.status = DocumentStatus.FAILED
            job.error = f"Superseded by version {current.version}"
            job.finished_at = datetime.now(UTC)
            await session.commit()
        return

    # New version is fully written: only now drop the old one (no gap where search finds nothing).
    vector_store.delete_older_versions(qdrant, doc.tenant_id, doc.id, version)

    job.status = doc.status = DocumentStatus.READY
    doc.chunk_count = len(chunks)
    job.finished_at = datetime.now(UTC)
    await session.commit()


async def mark_failed(session: AsyncSession, job_id: uuid.UUID, error: str) -> None:
    await session.rollback()  # discard anything half-done
    loaded = await _load(session, job_id)
    if loaded is None:
        return
    job, doc = loaded
    job.status = doc.status = DocumentStatus.FAILED
    job.error = doc.error = error[:2000]
    job.finished_at = datetime.now(UTC)
    await session.commit()
