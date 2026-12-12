import asyncio
import hashlib
import uuid
from typing import Any

from qdrant_client import QdrantClient
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Document, DocumentStatus, IngestionJob
from app.providers import parsers
from app.services import quotas, storage, vector_store
from app.services.collections import get_collection
from app.services.errors import ConflictError, EmptyFileError, FileTooLargeError, NotFoundError
from app.workers.celery_app import INGEST_TASK, celery_app


def _enqueue(job_id: uuid.UUID) -> None:
    celery_app.send_task(INGEST_TASK, args=[str(job_id)])


async def _find_by_hash(
    session: AsyncSession, tenant_id: uuid.UUID, collection_id: uuid.UUID, content_hash: str
) -> Document | None:
    return await session.scalar(
        select(Document).where(
            Document.tenant_id == tenant_id,
            Document.collection_id == collection_id,
            Document.content_hash == content_hash,
        )
    )


async def _requeue(session: AsyncSession, doc: Document) -> tuple[Document, bool]:
    """Re-upload of a failed file: give it a fresh job instead of returning the failure."""
    # Conditional UPDATE: if two re-uploads race, only one flips FAILED -> QUEUED.
    flipped = await session.scalar(
        update(Document)
        .where(
            Document.id == doc.id,
            Document.tenant_id == doc.tenant_id,
            Document.status == DocumentStatus.FAILED,
        )
        .values(status=DocumentStatus.QUEUED, error=None)
        .returning(Document.id)
    )
    if flipped is None:  # someone else already re-queued it
        await session.refresh(doc)
        return doc, False

    job = IngestionJob(tenant_id=doc.tenant_id, document_id=doc.id, status=DocumentStatus.QUEUED)
    session.add(job)
    await session.commit()
    await session.refresh(doc)
    _enqueue(job.id)
    return doc, True


def _check_file(filename: str, content_type: str | None, data: bytes) -> tuple[str, str]:
    """Validate an uploaded file; returns (mime type, sha256)."""
    if len(data) > settings.max_upload_bytes:
        raise FileTooLargeError(f"Max upload size is {settings.max_upload_bytes} bytes")
    if not data:
        raise EmptyFileError("File is empty")
    mime = parsers.resolve_mime(filename, content_type)
    return mime, hashlib.sha256(data).hexdigest()


async def upload_document(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    collection_id: uuid.UUID,
    filename: str,
    content_type: str | None,
    data: bytes,
    metadata: dict[str, Any] | None = None,
) -> tuple[Document, bool]:
    """Returns (document, created). created = False means it was a duplicate"""
    await get_collection(session, tenant_id, collection_id)  # 404 if not this tenants
    mime, content_hash = _check_file(filename, content_type, data)
    if existing := await _find_by_hash(session, tenant_id, collection_id, content_hash):
        if existing.status == DocumentStatus.FAILED:
            return await _requeue(session, existing)
        return existing, False

    await quotas.check_documents(session, tenant_id)  # 402; duplicates above don't count
    doc_id = uuid.uuid4()
    key = storage.build_key(tenant_id, collection_id, doc_id, version=1)
    doc = Document(
        id=doc_id,
        tenant_id=tenant_id,
        collection_id=collection_id,
        filename=filename,
        mime_type=mime,
        storage_key=key,
        content_hash=content_hash,
        status=DocumentStatus.QUEUED,
        meta=metadata or {},
    )
    job = IngestionJob(tenant_id=tenant_id, document_id=doc_id, status=DocumentStatus.QUEUED)

    await asyncio.to_thread(storage.put_object, key, data, mime)
    session.add_all([doc, job])

    try:
        await session.commit()
    except IntegrityError:
        # Same file uploaded twice at the same moment: the other request won.
        await session.rollback()
        await asyncio.to_thread(storage.delete_object, key)
        existing = await _find_by_hash(session, tenant_id, collection_id, content_hash)
        if existing is None:
            raise
        return existing, False

    await session.refresh(doc)
    _enqueue(job.id)  # AFTER commit, so the worker can see the rows
    return doc, True


async def get_document(
    session: AsyncSession, tenant_id: uuid.UUID, document_id: uuid.UUID
) -> Document:
    doc = await session.scalar(
        select(Document).where(Document.id == document_id, Document.tenant_id == tenant_id)
    )
    if doc is None:
        raise NotFoundError("Document not found")

    return doc


async def replace_document(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    document_id: uuid.UUID,
    filename: str,
    content_type: str | None,
    data: bytes,
    metadata: dict[str, Any] | None = None,
) -> tuple[Document, bool]:
    """Upload a new version. Old chunks stay searchable until the new ones are indexed.

    Returns (document, queued). queued = False means nothing changed (same file + metadata).
    metadata=None keeps the current metadata.
    """
    mime, content_hash = _check_file(filename, content_type, data)
    # FOR UPDATE: two replaces at once can't both become version N+1.
    doc = await session.scalar(
        select(Document)
        .where(Document.id == document_id, Document.tenant_id == tenant_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if doc is None or doc.status == DocumentStatus.DELETING:
        raise NotFoundError("Document not found")

    new_meta = doc.meta if metadata is None else metadata
    if (
        content_hash == doc.content_hash
        and new_meta == doc.meta
        and doc.status != DocumentStatus.FAILED
    ):
        await session.commit()  # nothing changed; just ends the transaction (releases the lock)
        return doc, False

    old_key = doc.storage_key
    new_key = storage.build_key(tenant_id, doc.collection_id, doc.id, version=doc.version + 1)
    await asyncio.to_thread(storage.put_object, new_key, data, mime)

    doc.version += 1
    doc.filename, doc.mime_type, doc.content_hash = filename, mime, content_hash
    doc.storage_key, doc.meta = new_key, new_meta
    doc.status, doc.error = DocumentStatus.QUEUED, None
    job = IngestionJob(tenant_id=tenant_id, document_id=doc.id, status=DocumentStatus.QUEUED)
    session.add(job)
    try:
        await session.commit()
    except IntegrityError:
        # unique (collection_id, content_hash): another document already has this content.
        await session.rollback()
        await asyncio.to_thread(storage.delete_object, new_key)
        raise ConflictError("Another document in this collection has the same content") from None

    await session.refresh(doc)
    _enqueue(job.id)
    if old_key != new_key:
        await asyncio.to_thread(storage.delete_object, old_key)
    return doc, True


async def delete_document(
    session: AsyncSession, tenant_id: uuid.UUID, document_id: uuid.UUID, qdrant: QdrantClient
) -> None:
    """Remove vectors, file and row. Every step is safe to repeat, so a failed DELETE
    can simply be called again (the document stays visible as `deleting` until then)."""
    doc = await get_document(session, tenant_id, document_id)
    doc.status = DocumentStatus.DELETING
    await session.commit()  # from here on, running ingestion jobs throw their output away

    await asyncio.to_thread(vector_store.delete_document, qdrant, tenant_id, doc.id)
    await asyncio.to_thread(
        storage.delete_prefix, storage.document_prefix(tenant_id, doc.collection_id, doc.id)
    )
    await session.delete(doc)  # ingestion_jobs go with it (ON DELETE CASCADE)
    await session.commit()
