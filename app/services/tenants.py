from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ApiKey, Tenant
from app.services.api_keys import create_api_key


async def create_tenant(session: AsyncSession, name: str) -> tuple[Tenant, ApiKey, str]:
    tenant = Tenant(name=name)
    session.add(tenant)

    await session.flush()

    api_key, key = await create_api_key(session=session, tenant_id=tenant.id, name="default")

    await session.refresh(tenant)
    return tenant, api_key, key
