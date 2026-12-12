"""Plan quotas. Soft limits: two requests at the same instant may go one over."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plans import PlanLimits, limits_for
from app.models import Document, Tenant, UsageKind
from app.services import metering
from app.services.errors import NotFoundError, QuotaExceededError


async def limits(session: AsyncSession, tenant_id: uuid.UUID) -> PlanLimits:
    # Usually no query: the auth step already loaded this tenant into the session.
    tenant = await session.get(Tenant, tenant_id)
    if tenant is None:
        raise NotFoundError("Tenant not found")
    return limits_for(tenant.plan)


async def document_count(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    n = await session.scalar(select(func.count()).where(Document.tenant_id == tenant_id))
    return n or 0


async def queries_this_month(session: AsyncSession, tenant_id: uuid.UUID) -> int:
    return await metering.count_events(session, tenant_id, UsageKind.QUERY, metering.month_start())


async def check_documents(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    limit = (await limits(session, tenant_id)).documents
    if await document_count(session, tenant_id) >= limit:
        raise QuotaExceededError(f"Document limit reached ({limit}) for your plan")


async def check_queries(session: AsyncSession, tenant_id: uuid.UUID) -> None:
    limit = (await limits(session, tenant_id)).queries_per_month
    if await queries_this_month(session, tenant_id) >= limit:
        raise QuotaExceededError(f"Monthly query limit reached ({limit}) for your plan")
