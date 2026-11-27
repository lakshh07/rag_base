import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.api_key import ApiKeyCreated


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    created_at: datetime


class TenantCreated(BaseModel):
    tenant: TenantOut
    api_key: ApiKeyCreated
