from fastapi import APIRouter, Depends, status

from app.api.deps import SessionDep, require_admin
from app.schemas.api_key import ApiKeyCreated
from app.schemas.tenant import TenantCreate, TenantCreated, TenantOut
from app.services import tenants as tenant_service

router = APIRouter(prefix="/tenants", tags=["Tenants (admin)"])


@router.post(
    "",
    response_model=TenantCreated,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
async def create_tenant(body: TenantCreate, session: SessionDep) -> TenantCreated:
    tenant, api_key, key = await tenant_service.create_tenant(session, body.name)
    return TenantCreated(
        tenant=TenantOut.model_validate(tenant),
        api_key=ApiKeyCreated.from_row(api_key, key),
    )
