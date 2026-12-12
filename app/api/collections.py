import uuid

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentTenant, QdrantDep, SessionDep
from app.models import Collection
from app.schemas.collection import CollectionCreate, CollectionOut, CollectionUpdate
from app.services import collections as collection_service

router = APIRouter(prefix="/collections", tags=["Collections"])


@router.post("", response_model=CollectionOut, status_code=status.HTTP_201_CREATED)
async def create_collection(
    body: CollectionCreate, tenant: CurrentTenant, session: SessionDep
) -> Collection:
    return await collection_service.create_collection(
        session, tenant.id, body.name, body.description, body.config.model_dump()
    )


@router.get("", response_model=list[CollectionOut])
async def list_collections(
    tenant: CurrentTenant,
    session: SessionDep,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[Collection]:
    return await collection_service.list_collections(session, tenant.id, limit, offset)


@router.get("/{collection_id}", response_model=CollectionOut)
async def get_collection(
    collection_id: uuid.UUID, tenant: CurrentTenant, session: SessionDep
) -> Collection:
    return await collection_service.get_collection(session, tenant.id, collection_id)


@router.patch("/{collection_id}", response_model=CollectionOut)
async def update_collection(
    collection_id: uuid.UUID, body: CollectionUpdate, tenant: CurrentTenant, session: SessionDep
) -> Collection:
    return await collection_service.update_collection(
        session, tenant.id, collection_id, body.model_dump(exclude_unset=True)
    )


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(
    collection_id: uuid.UUID, tenant: CurrentTenant, session: SessionDep, qdrant: QdrantDep
) -> None:
    await collection_service.delete_collection(session, tenant.id, collection_id, qdrant)
