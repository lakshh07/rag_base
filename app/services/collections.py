"""Collection CRUD. Every function requires tenant_id and filters by it."""

import asyncio
import uuid
from typing import Any

from qdrant_client import QdrantClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Collection
from app.services import storage, vector_store
from app.services.errors import ConflictError, NotFoundError


async def _commit_or_conflict(session: AsyncSession, name: str) -> None:
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ConflictError(f"Collection '{name}' already exists") from None


async def create_collection(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    name: str,
    description: str | None,
    config: dict[str, Any] | None = None,
) -> Collection:
    collection = Collection(
        tenant_id=tenant_id, name=name, description=description, config=config or {}
    )
    session.add(collection)
    await _commit_or_conflict(session, name)
    await session.refresh(collection)
    return collection


async def list_collections(
    session: AsyncSession, tenant_id: uuid.UUID, limit: int, offset: int
) -> list[Collection]:
    rows = await session.scalars(
        select(Collection)
        .where(Collection.tenant_id == tenant_id)
        .order_by(Collection.created_at.desc(), Collection.id)
        .limit(limit)
        .offset(offset)
    )
    return list(rows)


async def get_collection(
    session: AsyncSession, tenant_id: uuid.UUID, collection_id: uuid.UUID
) -> Collection:
    collection = await session.scalar(
        select(Collection).where(
            Collection.id == collection_id,
            Collection.tenant_id == tenant_id,
        )
    )
    if collection is None:
        # Same error whether it doesn't exist or belongs to another tenant.
        raise NotFoundError("Collection not found")
    return collection


async def update_collection(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    collection_id: uuid.UUID,
    changes: dict[str, Any],
) -> Collection:
    collection = await get_collection(session, tenant_id, collection_id)
    for field, value in changes.items():
        setattr(collection, field, value)
    await _commit_or_conflict(session, changes.get("name", collection.name))
    return collection


async def delete_collection(
    session: AsyncSession, tenant_id: uuid.UUID, collection_id: uuid.UUID, qdrant: QdrantClient
) -> None:
    collection = await get_collection(session, tenant_id, collection_id)
    # Row first: documents + jobs cascade, and leftovers become unreachable
    # (search needs the collection to exist). Then clean up vectors and files.
    await session.delete(collection)
    await session.commit()
    await asyncio.to_thread(vector_store.delete_collection, qdrant, tenant_id, collection_id)
    await asyncio.to_thread(
        storage.delete_prefix, storage.collection_prefix(tenant_id, collection_id)
    )
