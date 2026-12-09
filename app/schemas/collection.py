import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CollectionConfig(BaseModel):
    top_k: int = Field(default=5, ge=1, le=50)
    rerank: bool = False
    rerank_candidates: int = Field(default=20, ge=1, le=100)  # fetched before reranking


class CollectionCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    config: CollectionConfig = Field(default_factory=CollectionConfig)


class CollectionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    config: CollectionConfig | None = None  # replaces the whole config

    @field_validator("name", "config")
    @classmethod
    def not_null[T](cls, v: T | None) -> T:
        # Only runs if the fields was sent. Omit it to leave unchanged; null isn't allowed.
        if v is None:
            raise ValueError("cannot be null")
        return v


class CollectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    created_at: datetime
    config: CollectionConfig
