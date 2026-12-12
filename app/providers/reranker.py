"""Cross-encoder reranker: reads (query, chunk) together and scores relevance."""

from functools import lru_cache
from typing import Protocol

from app.core.config import settings


class Reranker(Protocol):
    model: str

    def score(self, query: str, texts: list[str]) -> list[float]: ...


class FastEmbedReranker:
    def __init__(self, model: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model = model
        self._model = TextCrossEncoder(model)

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [float(s) for s in self._model.rerank(query, texts)]


@lru_cache
def get_reranker() -> Reranker:
    return FastEmbedReranker(settings.reranker_model)
