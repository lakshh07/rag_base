from collections.abc import Awaitable, Callable

import pytest
from httpx import AsyncClient

from app.models import Tenant

MakeTenant = Callable[..., Awaitable[tuple[Tenant, dict[str, str]]]]


@pytest.mark.usefixtures("qdrant", "fake_storage")  # delete cleans up vectors + files
async def test_collection_crud(client: AsyncClient, make_tenant: MakeTenant) -> None:
    _, h = await make_tenant()

    r = await client.post("/v1/collections", json={"name": "docs", "description": "d"}, headers=h)
    assert r.status_code == 201
    cid = r.json()["id"]

    r = await client.get("/v1/collections", headers=h)
    assert [c["id"] for c in r.json()] == [cid]

    r = await client.get(f"/v1/collections/{cid}", headers=h)
    assert r.status_code == 200
    assert r.json()["name"] == "docs"

    r = await client.patch(f"/v1/collections/{cid}", json={"description": "new"}, headers=h)
    assert r.status_code == 200
    assert r.json()["description"] == "new"
    assert r.json()["name"] == "docs"

    r = await client.delete(f"/v1/collections/{cid}", headers=h)
    assert r.status_code == 204
    assert (await client.get(f"/v1/collections/{cid}", headers=h)).status_code == 404


async def test_duplicate_name_409(client: AsyncClient, make_tenant: MakeTenant) -> None:
    _, h = await make_tenant()
    assert (await client.post("/v1/collections", json={"name": "x"}, headers=h)).status_code == 201
    assert (await client.post("/v1/collections", json={"name": "x"}, headers=h)).status_code == 409


async def test_same_name_allowed_across_tenants(
    client: AsyncClient, make_tenant: MakeTenant
) -> None:
    _, a = await make_tenant("A")
    _, b = await make_tenant("B")
    assert (await client.post("/v1/collections", json={"name": "x"}, headers=a)).status_code == 201
    assert (await client.post("/v1/collections", json={"name": "x"}, headers=b)).status_code == 201


async def test_patch_null_name_422(client: AsyncClient, make_tenant: MakeTenant) -> None:
    _, h = await make_tenant()
    cid = (await client.post("/v1/collections", json={"name": "x"}, headers=h)).json()["id"]
    r = await client.patch(f"/v1/collections/{cid}", json={"name": None}, headers=h)
    assert r.status_code == 422


async def test_cross_tenant_access_returns_404(
    client: AsyncClient, make_tenant: MakeTenant
) -> None:
    _, a = await make_tenant("A")
    _, b = await make_tenant("B")
    cid = (await client.post("/v1/collections", json={"name": "secret"}, headers=a)).json()["id"]

    assert (await client.get(f"/v1/collections/{cid}", headers=b)).status_code == 404
    r = await client.patch(f"/v1/collections/{cid}", json={"description": "pwned"}, headers=b)
    assert r.status_code == 404
    assert (await client.delete(f"/v1/collections/{cid}", headers=b)).status_code == 404
    assert (await client.get("/v1/collections", headers=b)).json() == []

    r = await client.get(f"/v1/collections/{cid}", headers=a)
    assert r.status_code == 200
    assert r.json()["description"] is None
