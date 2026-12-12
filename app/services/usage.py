import uuid
from dataclasses import asdict
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.plans import Plan
from app.models import Tenant
from app.schemas.usage import KindUsage, Limits, UsageOut, Used
from app.services import metering, quotas


async def usage_report(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    start: datetime | None = None,
    end: datetime | None = None,
) -> UsageOut:
    """Plan, limits, quota usage, and token/cost totals between start and end.

    Defaults to the current calendar month (UTC) up to now.
    """
    end = end or datetime.now(UTC)
    start = start or metering.month_start(end)
    tenant = await session.get(Tenant, tenant_id)
    assert tenant is not None  # comes from the authenticated API key
    limits = await quotas.limits(session, tenant_id)
    totals = await metering.totals_by_kind(session, tenant_id, start, end)
    return UsageOut(
        plan=Plan(tenant.plan),
        limits=Limits(**asdict(limits)),
        used=Used(
            documents=await quotas.document_count(session, tenant_id),
            queries_this_month=await quotas.queries_this_month(session, tenant_id),
        ),
        period_start=start,
        period_end=end,
        by_kind=[
            KindUsage(
                kind=t.kind,
                events=t.events,
                input_tokens=t.input_tokens,
                output_tokens=t.output_tokens,
                cost_usd=float(t.cost_usd),
            )
            for t in totals
        ],
        total_cost_usd=float(sum(t.cost_usd for t in totals)),
    )
