from celery import Celery
from celery.signals import worker_ready

from app.core.config import settings

INGEST_TASK = "ingest_document"

celery_app = Celery("ragbase", broker=settings.redis_url, include=["app.workers.tasks"])
celery_app.conf.update(
    task_serializer="json",
    task_acks_late=True,  # only ack after the task finishes -> crash = redelivery
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # long tasks: don't hoard jobs
)


@worker_ready.connect
def _setup_vector_store(**_: object) -> None:
    from app.services.vector_store import ensure_collection, make_client

    ensure_collection(make_client())
