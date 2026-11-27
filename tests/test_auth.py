from collections.abc import Awaitable, Callable

from httpx import AsyncClient

from app.models import Tenant

MakeTenant = Callable[..., Awaitable[tuple[Tenant, dict[str, str]]]]


async def test_missing_key_401(client: AsyncClient) -> None:
    r = await client.get("/v1/api-keys")
    assert r.status_code == 401


async def test_bad_key_401(client: AsyncClient) -> None:
    r = await client.get("/v1/api-keys", headers={"Authorization": "Bearer rb_notarealkey123"})
    assert r.status_code == 401


async def test_wrong_scheme_401(client: AsyncClient, make_tenant: MakeTenant) -> None:
    _, headers = await make_tenant()
    key = headers["Authorization"].removeprefix("Bearer ")
    r = await client.get("/v1/api-keys", headers={"Authorization": f"Basic {key}"})
    assert r.status_code == 401


async def test_valid_key_200(client: AsyncClient, make_tenant: MakeTenant) -> None:
    _, headers = await make_tenant()
    r = await client.get("/v1/api-keys", headers=headers)
    assert r.status_code == 200
