import asyncio
import uuid

from celery import Task

from app.providers.embeddings import get_embedder
from app.providers.sparse import get_sparse_encoder
from app.services.ingestion import (
    PermanentIngestionError,
    mark_failed,
    run_ingestion,
    worker_session,
)
from app.services.vector_store import get_qdrant
from app.workers.celery_app import INGEST_TASK, celery_app


async def _run(job_id: uuid.UUID) -> None:
    async with worker_session() as s:
        await run_ingestion(
            s, job_id, embedder=get_embedder(), sparse=get_sparse_encoder(), qdrant=get_qdrant()
        )


async def _fail(job_id: uuid.UUID, error: str) -> None:
    async with worker_session() as s:
        await mark_failed(s, job_id, error)


@celery_app.task(name=INGEST_TASK, bind=True, max_retries=3)
def ingest_document(self: Task, job_id: str) -> None:
    jid = uuid.UUID(job_id)
    try:
        asyncio.run(_run(jid))
    except PermanentIngestionError as e:
        asyncio.run(_fail(jid, str(e)))  # bad file: fail now, no retry
    except Exception as e:
        if self.request.retries >= self.max_retries:
            asyncio.run(_fail(jid, f"Failed after {self.max_retries} retries: {e}"))
            raise
        # Backoff: 10s, 20s, 40s
        raise self.retry(exc=e, countdown=10 * 2**self.request.retries) from e
