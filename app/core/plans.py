"""Plan limits. One place to change what each plan allows."""

import enum
from dataclasses import dataclass


class Plan(enum.StrEnum):
    FREE = "free"
    PRO = "pro"


@dataclass(frozen=True)
class PlanLimits:
    documents: int  # total, across all collections
    queries_per_month: int  # calendar month, UTC
    requests_per_minute: int  # every authenticated API call


PLANS: dict[Plan, PlanLimits] = {
    Plan.FREE: PlanLimits(documents=100, queries_per_month=1_000, requests_per_minute=60),
    Plan.PRO: PlanLimits(documents=10_000, queries_per_month=100_000, requests_per_minute=600),
}


def limits_for(plan: str) -> PlanLimits:
    return PLANS[Plan(plan)]
