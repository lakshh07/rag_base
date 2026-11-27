import uuid

from fastapi import APIRouter, status

from app.api.deps import CurrentTenant, SessionDep
from app.models import ApiKey
from app.schemas.api_key import ApiKeyCreate, ApiKeyCreated, ApiKeyOut
from app.services import api_keys as api_key_service

router = APIRouter(prefix="/api-keys", tags=["API keys"])


@router.get("", response_model=list[ApiKeyOut])
async def list_api_keys(tenant: CurrentTenant, session: SessionDep) -> list[ApiKey]:
    return await api_key_service.list_api_keys(session, tenant.id)


@router.post("", response_model=ApiKeyCreated, status_code=status.HTTP_201_CREATED)
async def create_api_key(
    body: ApiKeyCreate, tenant: CurrentTenant, session: SessionDep
) -> ApiKeyCreated:
    row, key = await api_key_service.create_api_key(session, tenant.id, body.name)
    return ApiKeyCreated.from_row(row, key)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_api_key(key_id: uuid.UUID, tenant: CurrentTenant, session: SessionDep) -> None:
    await api_key_service.revoke_api_key(session, tenant.id, key_id)
