import uuid

from fastapi import APIRouter, Depends, status

from app.api.deps import SessionDep, require_admin
from app.models import Tenant
from app.schemas.api_key import ApiKeyCreated
from app.schemas.tenant import TenantCreate, TenantCreated, TenantOut, TenantUpdate
from app.services import tenants as tenant_service

router = APIRouter(prefix="/tenants", tags=["Tenants (admin)"])


@router.post(
    "",
    response_model=TenantCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
async def create_tenant(body: TenantCreate, session: SessionDep) -> TenantCreated:
    tenant, api_key, key = await tenant_service.create_tenant(session, body.name, body.plan)
    return TenantCreated(
        tenant=TenantOut.model_validate(tenant),
        api_key=ApiKeyCreated.from_row(api_key, key),
    )


@router.patch("/{tenant_id}", response_model=TenantOut, dependencies=[Depends(require_admin)])
async def update_tenant(tenant_id: uuid.UUID, body: TenantUpdate, session: SessionDep) -> Tenant:
    """Change a tenant's plan (e.g. after they pay). New limits apply immediately."""
    return await tenant_service.set_plan(session, tenant_id, body.plan)
