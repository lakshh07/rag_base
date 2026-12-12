import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plans import Plan
from app.models import ApiKey, Tenant
from app.services.api_keys import create_api_key
from app.services.errors import NotFoundError


async def create_tenant(
    session: AsyncSession, name: str, plan: Plan = Plan.FREE
) -> tuple[Tenant, ApiKey, str]:
    tenant = Tenant(name=name, plan=plan)
    session.add(tenant)

    await session.flush()

    api_key, key = await create_api_key(session=session, tenant_id=tenant.id, name="default")

    await session.refresh(tenant)
    return tenant, api_key, key


async def set_plan(session: AsyncSession, tenant_id: uuid.UUID, plan: Plan) -> Tenant:
    """Admin only (no tenant scoping: the admin manages all tenants)."""
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFoundError("Tenant not found")
    tenant.plan = plan
    await session.commit()
    return tenant
