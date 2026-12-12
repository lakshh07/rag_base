import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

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
    if not client.collection_exists(name):
        _create_collection(client, name)
    # Indexes added in later phases: creating an existing index is a no-op.
    client.create_payload_index(name, "document_version", models.PayloadSchemaType.INTEGER)


def _create_collection(client: QdrantClient, name: str) -> None:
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


def _delete(client: QdrantClient, *conditions: models.Condition) -> None:
    flt = models.Filter(must=list(conditions))
    client.delete(
        settings.qdrant_collection, points_selector=models.FilterSelector(filter=flt), wait=True
    )


def upsert_document_chunks(
    client: QdrantClient,
    *,
    tenant_id: uuid.UUID,
    collection_id: uuid.UUID,
    document_id: uuid.UUID,
    version: int,
    chunks: list[Chunk],
    vectors: list[list[float]],
    sparse_vectors: list[models.SparseVector],
    metadata: dict[str, Any],
) -> None:
    """Write one version's chunks. Same ids on re-run (overwrite, never duplicate)."""
    points = [
        models.PointStruct(
            id=point_id(document_id, version, c.index),
            vector={DENSE: v, SPARSE: s},
            payload={
                "tenant_id": str(tenant_id),
                "collection_id": str(collection_id),
                "document_id": str(document_id),
                "document_version": version,
                "chunk_index": c.index,
                "page": c.page,
                "text": c.text,
                "metadata": metadata,  # searched as metadata.<key> by search_filter
            },
        )
        for c, v, s in zip(chunks, vectors, sparse_vectors, strict=True)
    ]
    for i in range(0, len(points), 256):
        client.upsert(settings.qdrant_collection, points=points[i : i + 256], wait=True)


def delete_older_versions(
    client: QdrantClient, tenant_id: uuid.UUID, document_id: uuid.UUID, version: int
) -> None:
    """Drop chunks of versions < `version`. Never touches a newer version."""
    _delete(
        client,
        _match("tenant_id", tenant_id),
        _match("document_id", document_id),
        models.FieldCondition(key="document_version", range=models.Range(lt=version)),
    )


def delete_version(
    client: QdrantClient, tenant_id: uuid.UUID, document_id: uuid.UUID, version: int
) -> None:
    _delete(
        client,
        _match("tenant_id", tenant_id),
        _match("document_id", document_id),
        models.FieldCondition(key="document_version", match=models.MatchValue(value=version)),
    )


def delete_document(client: QdrantClient, tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
    _delete(client, _match("tenant_id", tenant_id), _match("document_id", document_id))


def delete_collection(client: QdrantClient, tenant_id: uuid.UUID, collection_id: uuid.UUID) -> None:
    _delete(client, _match("tenant_id", tenant_id), _match("collection_id", collection_id))


def count_document_points(
    client: QdrantClient, tenant_id: uuid.UUID, document_id: uuid.UUID
) -> int:
    flt = models.Filter(must=[_match("tenant_id", tenant_id), _match("document_id", document_id)])
    return client.count(settings.qdrant_collection, count_filter=flt, exact=True).count


@dataclass(frozen=True)
class Hit:
    document_id: uuid.UUID
    document_version: int
    chunk_index: int
    page: int | None
    text: str
    score: float


def search_filter(
    tenant_id: uuid.UUID, collection_id: uuid.UUID, metadata: dict[str, Any]
) -> models.Filter:
    must: list[models.Condition] = [
        _match("tenant_id", tenant_id),
        _match("collection_id", collection_id),
    ]
    must += [
        models.FieldCondition(key=f"metadata.{k}", match=models.MatchValue(value=v))
        for k, v in metadata.items()
    ]

    return models.Filter(must=must)


def hybrid_search(
    client: QdrantClient,
    *,
    tenant_id: uuid.UUID,
    collection_id: uuid.UUID,
    dense: list[float],
    sparse: models.SparseVector,
    limit: int,
    metadata: dict[str, Any] | None = None,
) -> list[Hit]:
    """Dense (meaning) + BM25 (keywords) searched separately, merged with RRF"""
    flt = search_filter(tenant_id, collection_id, metadata or {})
    res = client.query_points(
        settings.qdrant_collection,
        prefetch=[
            # Tenant filter on EACH sub-search, not just the final one.
            models.Prefetch(query=dense, using=DENSE, filter=flt, limit=limit * 2),
            models.Prefetch(query=sparse, using=SPARSE, filter=flt, limit=limit * 2),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        query_filter=flt,
        limit=limit,
        with_payload=True,
    )
    hits: list[Hit] = []
    for p in res.points:
        pl = p.payload or {}
        hits.append(
            Hit(
                document_id=uuid.UUID(pl["document_id"]),
                document_version=pl["document_version"],
                chunk_index=pl["chunk_index"],
                page=pl.get("page"),
                text=pl["text"],
                score=p.score,
            )
        )
    return hits
