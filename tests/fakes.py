"""Deterministic stand-ins for the real providers: no network, no model downloads."""

import re
import zlib
from collections import Counter
from collections.abc import Iterator

from qdrant_client import models

from app.core.config import settings
from app.providers.usage import TokenUsage


def _word_buckets(text: str, size: int) -> Counter[int]:
    return Counter(zlib.crc32(w.encode()) % size for w in re.findall(r"\w+", text.lower()))


class FakeEmbedder:
    """Bag-of-words vector: texts sharing words are 'similar'."""

    model = "text-embedding-3-small"  # a priced model, so cost math is exercised
    dim = settings.embedding_dim

    def embed(self, texts: list[str], usage: TokenUsage | None = None) -> list[list[float]]:
        if usage is not None:
            usage.input_tokens += sum(len(t.split()) for t in texts)  # 1 word = 1 "token"
        out = []
        for t in texts:
            v = [0.0] * self.dim
            for i, c in _word_buckets(t, self.dim).items():
                v[i] = float(c)
            v[-1] += 0.01  # never an all-zero vector (cosine needs a length)
            out.append(v)
        return out


class FakeSparse:
    def embed(self, texts: list[str]) -> list[models.SparseVector]:
        return [self.embed_query(t) for t in texts]

    def embed_query(self, text: str) -> models.SparseVector:
        b = _word_buckets(text, 2**20)
        idx = sorted(b)
        return models.SparseVector(indices=idx, values=[float(b[i]) for i in idx])


class FakeReranker:
    """Scores chunks by whether they contain a chosen word."""

    model = "fake-reranker"

    def __init__(self, favourite: str) -> None:
        self.favourite = favourite

    def score(self, query: str, texts: list[str]) -> list[float]:
        return [1.0 if self.favourite in t.lower() else 0.0 for t in texts]


class FakeLLM:
    model = "gpt-4o-mini"

    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.prompts: list[str] = []

    def stream(self, system: str, user: str, usage: TokenUsage | None = None) -> Iterator[str]:
        self.prompts.append(user)
        yield from re.findall(r"\S+\s*", self.reply)  # word by word, like a real model
        if usage is not None:  # like OpenAI: counts arrive at the end
            usage.input_tokens += len((system + " " + user).split())
            usage.output_tokens += len(self.reply.split())
