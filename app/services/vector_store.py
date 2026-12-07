import uuid
from functools import lru_cache

from qdrant_client import QdrantClient, models

from app.core.config import settings
from app.services.chunking import Chunk

DENSE = "dense"
SPARSE = "bm25"


def make_client() -> QdrantClient:
    key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
    return QdrantClient(url=settings.qdrant_url, api_key=key)


@lru_cache
def get_qdrant() -> QdrantClient:
    return make_client()


def ensure_collection(client: QdrantClient) -> None:
    name = settings.qdrant_collection
    if client.collection_exists(name):
        return
    client.create_collection(
        name,
        vectors_config={
            DENSE: models.VectorParams(size=settings.embedding_dim, distance=models.Distance.COSINE)
        },
        sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
    )
    # is_tenant=True: Qdrant stores each tenant's points together -> fast filtered search.
    client.create_payload_index(
        name,
        "tenant_id",
        models.KeywordIndexParams(type=models.KeywordIndexType.KEYWORD, is_tenant=True),
    )
    for field in ("collection_id", "document_id"):
        client.create_payload_index(name, field, models.PayloadSchemaType.KEYWORD)


def _match(key: str, value: uuid.UUID) -> models.FieldCondition:
    return models.FieldCondition(key=key, match=models.MatchValue(value=str(value)))


def point_id(document_id: uuid.UUID, version: int, chunk_index: int) -> str:
    # Deterministic: re-running a job overwrites the same points instead of duplicating.
    return str(uuid.uuid5(document_id, f"{version}:{chunk_index}"))


def replace_document_chunks(
    client: QdrantClient,
    *,
    tenant_id: uuid.UUID,
    collection_id: uuid.UUID,
    document_id: uuid.UUID,
    version: int,
    chunks: list[Chunk],
    vectors: list[list[float]],
) -> None:
    name = settings.qdrant_collection
    # Clear leftovers from a previous half-finished run (always tenant-scoped).
    client.delete(
        name,
        points_selector=models.FilterSelector(
            filter=models.Filter(
                must=[_match("tenant_id", tenant_id), _match("document_id", document_id)]
            )
        ),
        wait=True,
    )
    points = [
        models.PointStruct(
            id=point_id(document_id, version, c.index),
            vector={DENSE: v},
            payload={
                "tenant_id": str(tenant_id),
                "collection_id": str(collection_id),
                "document_id": str(document_id),
                "document_version": version,
                "chunk_index": c.index,
                "page": c.page,
                "text": c.text,
            },
        )
        for c, v in zip(chunks, vectors, strict=True)
    ]
    for i in range(0, len(points), 256):
        client.upsert(name, points=points[i : i + 256], wait=True)


def count_document_points(
    client: QdrantClient, tenant_id: uuid.UUID, document_id: uuid.UUID
) -> int:
    flt = models.Filter(must=[_match("tenant_id", tenant_id), _match("document_id", document_id)])
    return client.count(settings.qdrant_collection, count_filter=flt, exact=True).count
