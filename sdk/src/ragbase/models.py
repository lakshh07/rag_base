from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    # Ignore fields the server adds later, so an older SDK keeps working.
    model_config = ConfigDict(extra="ignore")


class CollectionConfig(_Model):
    top_k: int = 5
    rerank: bool = False
    rerank_candidates: int = 20


class Collection(_Model):
    id: str
    name: str
    description: str | None = None
    created_at: datetime
    config: CollectionConfig


class Document(_Model):
    id: str
    collection_id: str
    filename: str
    mime_type: str
    content_hash: str
    version: int
    status: str  # queued | processing | ready | failed | deleting
    error: str | None = None
    chunk_count: int = 0
    created_at: datetime
    updated_at: datetime

    @property
    def is_ready(self) -> bool:
        return self.status == "ready"


class Chunk(_Model):
    document_id: str
    filename: str
    page: int | None = None
    chunk_index: int
    text: str
    score: float


class Citation(_Model):
    n: int  # the [n] marker used in the answer
    document_id: str
    filename: str
    page: int | None = None
    chunk_index: int


class QueryResult(_Model):
    mode: Literal["answer", "retrieve"]
    answer: str | None = None
    citations: list[Citation] = Field(default_factory=list)
    chunks: list[Chunk] = Field(default_factory=list)


class Limits(_Model):
    documents: int
    queries_per_month: int
    requests_per_minute: int


class Used(_Model):
    documents: int
    queries_this_month: int


class KindUsage(_Model):
    kind: str
    events: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class Usage(_Model):
    plan: str
    limits: Limits
    used: Used
    period_start: datetime
    period_end: datetime
    by_kind: list[KindUsage]
    total_cost_usd: float


# --- streaming events (POST /v1/query/stream) ---------------------------------------------


class SourcesEvent(_Model):
    """Sent first: the chunks the answer will be based on."""

    chunks: list[Chunk]


class TokenEvent(_Model):
    """A piece of the answer text."""

    text: str


class DoneEvent(_Model):
    """Sent last: the full answer plus its citations."""

    answer: str
    citations: list[Citation]


StreamEvent = SourcesEvent | TokenEvent | DoneEvent

Metadata = dict[str, Any]
