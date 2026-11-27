from collections.abc import Awaitable, Callable

from httpx import AsyncClient

from app.models import Tenant

MakeTenant = Callable[..., Awaitable[tuple[Tenant, dict[str, str]]]]


async def test_create_tenant_requires_admin(client: AsyncClient) -> None:
    r = await client.post("/v1/tenants", json={"name": "Acme"})
    assert r.status_code == 401
    r = await client.post("/v1/tenants", json={"name": "Acme"}, headers={"X-Admin-Key": "wrong"})
    assert r.status_code == 401


async def test_create_tenant_returns_working_key(
    client: AsyncClient, admin_headers: dict[str, str]
) -> None:
    r = await client.post("/v1/tenants", json={"name": "Acme"}, headers=admin_headers)
    assert r.status_code == 201
    body = r.json()
    assert body["tenant"]["name"] == "Acme"
    key = body["api_key"]["key"]

    r = await client.get("/v1/api-keys", headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 200
    keys = r.json()
    assert len(keys) == 1
    assert "key" not in keys[0]  # plaintext never listed


async def test_revoked_key_is_rejected(client: AsyncClient, make_tenant: MakeTenant) -> None:
    _, headers = await make_tenant()

    r = await client.post("/v1/api-keys", json={"name": "second"}, headers=headers)
    assert r.status_code == 201
    second = r.json()
    second_headers = {"Authorization": f"Bearer {second['key']}"}
    assert (await client.get("/v1/api-keys", headers=second_headers)).status_code == 200

    r = await client.delete(f"/v1/api-keys/{second['id']}", headers=headers)
    assert r.status_code == 204

    assert (await client.get("/v1/api-keys", headers=second_headers)).status_code == 401
    assert (await client.get("/v1/api-keys", headers=headers)).status_code == 200


async def test_cannot_revoke_other_tenants_key(
    client: AsyncClient, make_tenant: MakeTenant
) -> None:
    _, a = await make_tenant("A")
    _, b = await make_tenant("B")
    a_key_id = (await client.get("/v1/api-keys", headers=a)).json()[0]["id"]

    r = await client.delete(f"/v1/api-keys/{a_key_id}", headers=b)
    assert r.status_code == 404
    assert (await client.get("/v1/api-keys", headers=a)).status_code == 200
