import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    collection_id: uuid.UUID
    filename: str
    mime_type: str
    content_hash: str
    version: int
    status: str
    error: str | None
    chunk_count: int
    created_at: datetime
    updated_at: datetime
