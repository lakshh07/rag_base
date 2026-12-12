"""Plan quotas: documents and monthly queries. Over the limit = 402."""

import pytest

from app.core.plans import PLANS, Plan, PlanLimits
from tests.conftest import CATS

pytestmark = pytest.mark.usefixtures("fake_graph")


@pytest.fixture
def tiny_free_plan(monkeypatch):
    # world gives tenant A 2 documents: exactly at the limit.
    monkeypatch.setitem(
        PLANS, Plan.FREE, PlanLimits(documents=2, queries_per_month=1, requests_per_minute=1000)
    )


def _upload(client, world, body: bytes, name: str = "new.txt"):
    return client.post(
        f"/v1/collections/{world['col_a']}/documents",
        files={"file": (name, body, "text/plain")},
        headers=world["a_headers"],
    )


def _query(client, world, path="/v1/query"):
    body = {"collection_id": str(world["col_a"]), "query": "vacation"}
    return client.post(path, json=body, headers=world["a_headers"])


@pytest.mark.usefixtures("tiny_free_plan")
async def test_document_limit(client, world):
    r = await _upload(client, world, b"one document too many")
    assert r.status_code == 402
    assert "Document limit" in r.json()["detail"]

    # Re-uploading an existing file is not a new document: still allowed.
    assert (await _upload(client, world, CATS, "cats.txt")).status_code == 200


@pytest.mark.usefixtures("tiny_free_plan")
async def test_deleting_frees_a_slot(client, world):
    await client.delete(f"/v1/documents/{world['cats']}", headers=world["a_headers"])
    assert (await _upload(client, world, b"fits now")).status_code == 202


@pytest.mark.usefixtures("tiny_free_plan")
async def test_monthly_query_limit_covers_all_query_routes(client, world):
    assert (await _query(client, world)).status_code == 200
    r = await _query(client, world)
    assert r.status_code == 402
    assert "query limit" in r.json()["detail"]
    assert (await _query(client, world, "/v1/query/stream")).status_code == 402


@pytest.mark.usefixtures("tiny_free_plan")
async def test_query_quota_is_per_tenant(client, world):
    assert (await _query(client, world)).status_code == 200
    body = {"collection_id": str(world["col_b"]), "query": "vacation"}
    r = await client.post("/v1/query", json=body, headers=world["b_headers"])
    assert r.status_code == 200  # B has its own count


@pytest.mark.usefixtures("tiny_free_plan")
async def test_upgrading_lifts_the_limit(client, world, admin_headers):
    r = await client.patch(f"/v1/tenants/{world['a']}", json={"plan": "pro"}, headers=admin_headers)
    assert r.status_code == 200
    assert r.json()["plan"] == "pro"
    assert (await _upload(client, world, b"room on the pro plan")).status_code == 202
