"""Python client for the RAGBase API.

from ragbase import RagBase

rb = RagBase(api_key="rb_...", base_url="http://localhost:8000")
rb.documents.upload(collection_id, "handbook.pdf")
print(rb.query(collection_id, "What is the PTO policy?").answer)
"""

from .async_client import AsyncRagBase
from .client import RagBase
from .errors import (
    AuthError,
    ConflictError,
    DocumentFailedError,
    NotFoundError,
    QuotaExceededError,
    RagBaseError,
    RateLimitError,
    ServerError,
    StreamError,
    ValidationError,
    WaitTimeoutError,
)
from .models import (
    Chunk,
    Citation,
    Collection,
    CollectionConfig,
    Document,
    DoneEvent,
    QueryResult,
    SourcesEvent,
    StreamEvent,
    TokenEvent,
    Usage,
)

__all__ = [
    "AsyncRagBase",
    "AuthError",
    "Chunk",
    "Citation",
    "Collection",
    "CollectionConfig",
    "ConflictError",
    "DocumentFailedError",
    "DoneEvent",
    "Document",
    "NotFoundError",
    "QueryResult",
    "QuotaExceededError",
    "RagBase",
    "RagBaseError",
    "RateLimitError",
    "ServerError",
    "SourcesEvent",
    "StreamError",
    "StreamEvent",
    "TokenEvent",
    "Usage",
    "ValidationError",
    "WaitTimeoutError",
]
