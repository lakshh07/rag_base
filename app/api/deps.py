import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from qdrant_client import QdrantClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_session
from app.core.plans import limits_for
from app.models import Tenant
from app.services import api_keys as api_key_service
from app.services.rate_limit import RateLimiter, get_rate_limiter
from app.services.vector_store import get_qdrant

SessionDep = Annotated[AsyncSession, Depends(get_session)]
QdrantDep = Annotated[QdrantClient, Depends(get_qdrant)]


_bearer = HTTPBearer(auto_error=False)
_admin_header = APIKeyHeader(name="X-Admin-Key", auto_error=False)


def _unauthorized(detail: str = "Invalid or missing API key") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_tenant(
    cred: Annotated[HTTPAuthorizationCredentials | None, Security(_bearer)],
    session: SessionDep,
    limiter: Annotated[RateLimiter, Depends(get_rate_limiter)],
) -> Tenant:
    if cred is None:
        raise _unauthorized()
    api_key = await api_key_service.authenticate(session, cred.credentials)
    if api_key is None:
        raise _unauthorized()
    tenant = await session.get(Tenant, api_key.tenant_id)
    if tenant is None:
        raise _unauthorized()

    # Here, not per route: every tenant endpoint is limited and none can forget it.
    result = await limiter.hit(tenant.id, limits_for(tenant.plan).requests_per_minute)
    if not result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(result.retry_after_s)},
        )
    return tenant


CurrentTenant = Annotated[Tenant, Depends(get_current_tenant)]


async def require_admin(key: Annotated[str | None, Security(_admin_header)]) -> None:
    expected = settings.admin_api_key
    if (
        expected is None
        or key is None
        or not hmac.compare_digest(key.encode(), expected.get_secret_value().encode())
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin key")
