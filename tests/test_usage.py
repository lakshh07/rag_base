"""GET /v1/usage and admin plan changes."""

import pytest

pytestmark = pytest.mark.usefixtures("fake_graph")


async def _usage(client, headers, **params):
    return await client.get("/v1/usage", params=params, headers=headers)


async def test_usage_report(client, world, llm):
    body = {"collection_id": str(world["col_a"]), "query": "How much vacation?"}
    await client.post("/v1/query", json=body, headers=world["a_headers"])

    r = await _usage(client, world["a_headers"])
    assert r.status_code == 200, r.text
    u = r.json()
    assert u["plan"] == "free"
    assert u["limits"] == {"documents": 100, "queries_per_month": 1000, "requests_per_minute": 60}
    assert u["used"] == {"documents": 2, "queries_this_month": 1}
    kinds = {k["kind"]: k for k in u["by_kind"]}
    assert kinds["embed"]["events"] == 3  # 2 ingested docs + the query's embedding
    assert kinds["query"]["events"] == 1
    assert kinds["query"]["output_tokens"] == len(llm.reply.split())
    assert u["total_cost_usd"] == pytest.approx(sum(k["cost_usd"] for k in u["by_kind"]))
    assert u["total_cost_usd"] > 0


async def test_usage_only_shows_own_tenant(client, world):
    body = {"collection_id": str(world["col_a"]), "query": "How much vacation?"}
    await client.post("/v1/query", json=body, headers=world["a_headers"])

    u = (await _usage(client, world["b_headers"])).json()
    assert u["used"] == {"documents": 1, "queries_this_month": 0}
    assert [k["kind"] for k in u["by_kind"]] == ["embed"]
    assert u["by_kind"][0]["events"] == 1


async def test_usage_period(client, world):
    u = (await _usage(client, world["a_headers"], start="2099-01-01T00:00:00Z")).json()
    assert u["by_kind"] == []
    r = await _usage(
        client, world["a_headers"], start="2026-02-01T00:00:00Z", end="2026-01-01T00:00:00Z"
    )
    assert r.status_code == 422


async def test_change_plan_requires_admin(client, world, admin_headers):
    url = f"/v1/tenants/{world['a']}"
    assert (await client.patch(url, json={"plan": "pro"})).status_code == 401
    r = await client.patch(url, json={"plan": "pro"}, headers=world["a_headers"])
    assert r.status_code == 401  # a tenant key is not an admin key
    r = await client.patch(url, json={"plan": "gold"}, headers=admin_headers)
    assert r.status_code == 422
    r = await client.patch(
        "/v1/tenants/00000000-0000-0000-0000-000000000000",
        json={"plan": "pro"},
        headers=admin_headers,
    )
    assert r.status_code == 404

    assert (await client.patch(url, json={"plan": "pro"}, headers=admin_headers)).status_code == 200
    u = (await _usage(client, world["a_headers"])).json()
    assert u["plan"] == "pro"
    assert u["limits"]["documents"] == 10_000


async def test_create_tenant_with_plan(client, admin_headers):
    r = await client.post(
        "/v1/tenants", json={"name": "Big Co", "plan": "pro"}, headers=admin_headers
    )
    assert r.status_code == 201
    assert r.json()["tenant"]["plan"] == "pro"
