import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApiKey
from app.services.errors import NotFoundError

KEY_PREFIX = "rb_"
PREFIX_LEN = 8


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def extract_prefix(key: str) -> str:
    return key[len(KEY_PREFIX) : len(KEY_PREFIX) + PREFIX_LEN]


def generate_key() -> tuple[str, str, str]:
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    return key, extract_prefix(key), hash_key(key)


async def create_api_key(
    session: AsyncSession, tenant_id: uuid.UUID, name: str
) -> tuple[ApiKey, str]:
    key, prefix, key_hash = generate_key()
    row = ApiKey(tenant_id=tenant_id, name=name, prefix=prefix, key_hash=key_hash)
    session.add(row)

    await session.commit()
    await session.refresh(row)
    return row, key


async def list_api_keys(session: AsyncSession, tenant_id: uuid.UUID) -> list[ApiKey]:
    rows = await session.scalars(
        select(ApiKey).where(ApiKey.tenant_id == tenant_id).order_by(ApiKey.created_at)
    )
    return list(rows)


async def authenticate(session: AsyncSession, key: str) -> ApiKey | None:
    if not key.startswith(KEY_PREFIX) or len(key) < len(KEY_PREFIX) + PREFIX_LEN:
        return None

    row = await session.scalar(select(ApiKey).where(ApiKey.prefix == extract_prefix(key)))

    if row is None or row.revoked_at is not None:
        return None

    if not hmac.compare_digest(row.key_hash, hash_key(key)):
        return None

    row.last_used_at = datetime.now(UTC)

    await session.commit()
    return row


async def revoke_api_key(session: AsyncSession, tenant_id: uuid.UUID, key_id: uuid.UUID) -> None:
    row = await session.scalar(
        select(ApiKey).where(ApiKey.tenant_id == tenant_id, ApiKey.id == key_id)
    )

    if row is None:
        raise NotFoundError("API key not found")
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        await session.commit()
