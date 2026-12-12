from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.api_keys import router as api_keys_router
from app.api.collections import router as collections_router
from app.api.documents import router as documents_router
from app.api.health import router as health_router
from app.api.query import router as query_router
from app.api.tenants import router as tenants_router
from app.api.usage import router as usage_router
from app.core.config import settings
from app.services.errors import (
    ConflictError,
    EmptyFileError,
    FileTooLargeError,
    NotFoundError,
    QuotaExceededError,
    UnsupportedFileError,
)

app = FastAPI(title=settings.app_name, debug=settings.debug)


@app.exception_handler(NotFoundError)
async def not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def conflict_handler(_: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(UnsupportedFileError)
async def unsupported_file_handler(_: Request, exc: UnsupportedFileError) -> JSONResponse:
    return JSONResponse(status_code=415, content={"detail": str(exc)})


@app.exception_handler(EmptyFileError)
async def empty_file_handler(_: Request, exc: EmptyFileError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(FileTooLargeError)
async def file_too_large_handler(_: Request, exc: FileTooLargeError) -> JSONResponse:
    return JSONResponse(status_code=413, content={"detail": str(exc)})


@app.exception_handler(QuotaExceededError)
async def quota_handler(_: Request, exc: QuotaExceededError) -> JSONResponse:
    # 402, not 429: waiting won't help, upgrading the plan will.
    return JSONResponse(status_code=402, content={"detail": str(exc)})


app.include_router(health_router, tags=["Health"])
app.include_router(tenants_router, prefix="/v1")
app.include_router(api_keys_router, prefix="/v1")
app.include_router(collections_router, prefix="/v1")
app.include_router(documents_router, prefix="/v1")
app.include_router(query_router, prefix="/v1")
app.include_router(usage_router, prefix="/v1")
