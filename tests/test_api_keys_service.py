from sqlalchemy.ext.asyncio import AsyncSession

from app.services.api_keys import authenticate, generate_key, hash_key, revoke_api_key
from app.services.tenants import create_tenant


def test_generate_key_shape() -> None:
    key, prefix, key_hash = generate_key()

    assert key.startswith("rb_")
    assert prefix == key[3:11]
    assert len(prefix) == 8
    assert key_hash == hash_key(key)
    assert len(key_hash) == 64


def test_generated_keys_are_unique() -> None:
    assert generate_key()[0] != generate_key()[0]


async def test_authenticate_valid_key(db_session: AsyncSession) -> None:
    _, row, key = await create_tenant(db_session, "Acme")
    found = await authenticate(db_session, key)

    assert found is not None
    assert found.id == row.id
    assert found.last_used_at is not None


async def test_authenticate_wrong_key(db_session: AsyncSession) -> None:
    _, _, key = await create_tenant(db_session, "Acme")
    wrong = key[:-1] + ("a" if key[-1] != "a" else "b")

    assert await authenticate(db_session, wrong) is None
    assert await authenticate(db_session, "garbage") is None


async def test_authenticate_revoked_key(db_session: AsyncSession) -> None:
    tenant, row, key = await create_tenant(db_session, "Acme")
    await revoke_api_key(db_session, tenant.id, row.id)

    assert await authenticate(db_session, key) is None


async def test_plain_text_key_not_stored(db_session: AsyncSession) -> None:
    _, row, key = await create_tenant(db_session, "Acme")

    assert row.key_hash != key
    assert key not in row.key_hash
