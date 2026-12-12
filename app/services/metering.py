"""Usage logging (tokens, cost, latency) and the numbers behind quotas and /v1/usage."""

import time
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.pricing import cost_usd
from app.models import UsageEvent, UsageKind


@dataclass(frozen=True)
class UsageRecord:
    """One provider call, before it's saved. Built where the call happens."""

    kind: UsageKind
    model: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


def ms_since(start: float) -> int:
    """Milliseconds since `start` (a time.perf_counter() value)."""
    return round((time.perf_counter() - start) * 1000)


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def add_events(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    collection_id: uuid.UUID | None,
    records: list[UsageRecord],
) -> None:
    """Stage usage rows; they're saved with the caller's next commit."""
    session.add_all(
        UsageEvent(
            tenant_id=tenant_id,
            collection_id=collection_id,
            kind=r.kind,
            model=r.model,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            cost_usd=cost_usd(r.model, r.input_tokens, r.output_tokens),
            latency_ms=r.latency_ms,
        )
        for r in records
    )


def with_query_event(records: list[UsageRecord], latency_ms: int) -> list[UsageRecord]:
    """Exactly one `query` event per request, timed end to end.

    The generate node adds one with the LLM tokens; retrieve-only queries don't, so add it here.
    """
    others = [r for r in records if r.kind != UsageKind.QUERY]
    query = next(
        (r for r in records if r.kind == UsageKind.QUERY), UsageRecord(UsageKind.QUERY, None)
    )
    return [*others, replace(query, latency_ms=latency_ms)]


async def count_events(
    session: AsyncSession, tenant_id: uuid.UUID, kind: UsageKind, since: datetime
) -> int:
    return (
        await session.scalar(
            select(func.count()).where(
                UsageEvent.tenant_id == tenant_id,
                UsageEvent.kind == kind,
                UsageEvent.created_at >= since,
            )
        )
        or 0
    )


@dataclass(frozen=True)
class KindTotals:
    kind: str
    events: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


async def totals_by_kind(
    session: AsyncSession, tenant_id: uuid.UUID, start: datetime, end: datetime
) -> list[KindTotals]:
    rows = await session.execute(
        select(
            UsageEvent.kind,
            func.count(),
            func.coalesce(func.sum(UsageEvent.input_tokens), 0),
            func.coalesce(func.sum(UsageEvent.output_tokens), 0),
            func.coalesce(func.sum(UsageEvent.cost_usd), 0),
        )
        .where(
            UsageEvent.tenant_id == tenant_id,
            UsageEvent.created_at >= start,
            UsageEvent.created_at < end,
        )
        .group_by(UsageEvent.kind)
        .order_by(UsageEvent.kind)
    )
    return [KindTotals(k, n, int(i), int(o), Decimal(c)) for k, n, i, o, c in rows]
