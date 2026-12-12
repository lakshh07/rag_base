from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.deps import CurrentTenant, SessionDep
from app.schemas.usage import UsageOut
from app.services import usage as usage_service

router = APIRouter(tags=["Usage"])


@router.get("/usage", response_model=UsageOut)
async def get_usage(
    tenant: CurrentTenant,
    session: SessionDep,
    start: Annotated[
        datetime | None, Query(description="Default: start of this month (UTC)")
    ] = None,
    end: Annotated[datetime | None, Query(description="Default: now")] = None,
) -> UsageOut:
    if start and end and start >= end:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "start must be before end")
    return await usage_service.usage_report(session, tenant.id, start, end)
