"""Per-tenant token bucket in Redis. Over the limit = 429 + Retry-After."""

import uuid

import pytest

from app.core.plans import PLANS, Plan, PlanLimits
from app.main import app
from app.services.rate_limit import RateLimiter, get_rate_limiter


@pytest.fixture
def three_per_minute(monkeypatch):
    monkeypatch.setitem(
        PLANS, Plan.FREE, PlanLimits(documents=100, queries_per_month=100, requests_per_minute=3)
    )


@pytest.mark.usefixtures("three_per_minute")
async def test_fourth_request_in_a_minute_is_429(client, make_tenant):
    _, h = await make_tenant()
    for _ in range(3):
        assert (await client.get("/v1/collections", headers=h)).status_code == 200
    r = await client.get("/v1/collections", headers=h)
    assert r.status_code == 429
    assert 1 <= int(r.headers["Retry-After"]) <= 20  # one token refills in 20s at 3/min


@pytest.mark.usefixtures("three_per_minute")
async def test_limit_is_per_tenant(client, make_tenant):
    _, noisy = await make_tenant("Noisy")
    _, quiet = await make_tenant("Quiet")
    for _ in range(4):
        await client.get("/v1/collections", headers=noisy)
    assert (await client.get("/v1/collections", headers=quiet)).status_code == 200


@pytest.mark.usefixtures("three_per_minute")
async def test_pro_plan_gets_its_own_limit(client, make_tenant, admin_headers, monkeypatch):
    monkeypatch.setitem(
        PLANS, Plan.PRO, PlanLimits(documents=100, queries_per_month=100, requests_per_minute=10)
    )
    tenant, h = await make_tenant()
    await client.patch(f"/v1/tenants/{tenant.id}", json={"plan": "pro"}, headers=admin_headers)
    for _ in range(5):
        assert (await client.get("/v1/collections", headers=h)).status_code == 200


async def test_bucket_math(rate_limiter):
    tenant = uuid.uuid4()
    assert (await rate_limiter.hit(tenant, per_minute=1)).allowed
    denied = await rate_limiter.hit(tenant, per_minute=1)
    assert not denied.allowed
    assert 59 <= denied.retry_after_s <= 60  # 1 per minute: wait about a minute


async def test_redis_down_fails_open(client, make_tenant):
    broken = RateLimiter("redis://localhost:1/0")  # nothing listens on port 1
    app.dependency_overrides[get_rate_limiter] = lambda: broken
    _, h = await make_tenant()
    assert (await client.get("/v1/collections", headers=h)).status_code == 200
    await broken.aclose()
