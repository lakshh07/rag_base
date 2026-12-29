import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.metadata import Metadata


class QueryRequest(BaseModel):
    collection_id: uuid.UUID
    query: str = Field(min_length=1, max_length=2000)
    mode: Literal["answer", "retrieve"] = "answer"
    top_k: int | None = Field(default=None, ge=1, le=50)  # None -> collection config
    rerank: bool | None = None  # None -> collection config
    filters: Metadata = Field(default_factory=dict)


class ChunkOut(BaseModel):
    document_id: uuid.UUID
    document_version: int  # lower than the document's current version = since replaced
    filename: str
    page: int | None
    chunk_index: int
    text: str
    score: float


class Citation(BaseModel):
    n: int  # the [n] marker used in the answer
    document_id: uuid.UUID
    document_version: int
    filename: str
    page: int | None
    chunk_index: int


class QueryResponse(BaseModel):
    mode: Literal["answer", "retrieve"]
    answer: str | None
    citations: list[Citation]
    chunks: list[ChunkOut]
