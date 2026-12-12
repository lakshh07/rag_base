import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.plans import Plan
from app.schemas.api_key import ApiKeyCreated


class TenantCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    plan: Plan = Plan.FREE


class TenantUpdate(BaseModel):
    plan: Plan


class TenantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    plan: Plan
    created_at: datetime


class TenantCreated(BaseModel):
    tenant: TenantOut
    api_key: ApiKeyCreated
