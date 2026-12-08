"""BM25 sparse vector (keyword matching) via fastembed. Runs locally, no API key"""

from functools import lru_cache
from typing import Any, Protocol

from qdrant_client import models

from app.core.config import settings


class SparseEncoder(Protocol):
    def embed(self, texts: list[str]) -> list[models.SparseVector]: ...

    def embed_query(self, text: str) -> models.SparseVector: ...


def _to_qdrant(e: Any) -> models.SparseVector:
    return models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())


class FastEmbedBM25:
    def __init__(self, model: str) -> None:
        from fastembed import SparseTextEmbedding

        self._model = SparseTextEmbedding(model)

    def embed(self, texts: list[str]) -> list[models.SparseVector]:
        return [_to_qdrant(e) for e in self._model.embed(texts)]

    def embed_query(self, text: str) -> models.SparseVector:
        return _to_qdrant(next(iter(self._model.query_embed(text))))


@lru_cache
def get_sparse_encoder() -> SparseEncoder:
    return FastEmbedBM25(settings.sparse_model)
