from datetime import datetime

from pydantic import BaseModel

from app.core.plans import Plan


class Limits(BaseModel):
    documents: int
    queries_per_month: int
    requests_per_minute: int


class Used(BaseModel):
    documents: int
    queries_this_month: int  # always the current month: that's what the quota counts


class KindUsage(BaseModel):
    kind: str
    events: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class UsageOut(BaseModel):
    plan: Plan
    limits: Limits
    used: Used
    period_start: datetime
    period_end: datetime
    by_kind: list[KindUsage]  # within the period
    total_cost_usd: float
