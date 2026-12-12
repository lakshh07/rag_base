import uuid
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from pydantic import TypeAdapter, ValidationError

from app.api.deps import CurrentTenant, QdrantDep, SessionDep
from app.core.config import settings
from app.models import Document
from app.schemas.document import DocumentOut
from app.schemas.metadata import Metadata
from app.services import documents as document_service

router = APIRouter(tags=["Documents"])

_metadata_adapter = TypeAdapter(Metadata)


def _parse_metadata(raw: str | None) -> Metadata | None:
    if not raw:
        return None
    try:
        return _metadata_adapter.validate_json(raw)
    except ValidationError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Invalid metadata: {e}") from e


@router.post(
    "/collections/{collection_id}/documents",
    response_model=DocumentOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def upload_document(
    collection_id: uuid.UUID,
    tenant: CurrentTenant,
    session: SessionDep,
    response: Response,
    file: Annotated[UploadFile, File()],
    metadata: Annotated[str | None, Form(description='JSON object, e.g. {"team": "hr"}')] = None,
) -> Document:
    meta = _parse_metadata(metadata) or {}
    data = await file.read(settings.max_upload_bytes + 1)  # +1 so the service can detect too big
    doc, created = await document_service.upload_document(
        session, tenant.id, collection_id, file.filename or "upload", file.content_type, data, meta
    )
    if not created:
        response.status_code = status.HTTP_200_OK  # duplicate: return existing file
    return doc


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID, tenant: CurrentTenant, session: SessionDep
) -> Document:
    return await document_service.get_document(session, tenant.id, document_id)


@router.put(
    "/documents/{document_id}", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED
)
async def replace_document(
    document_id: uuid.UUID,
    tenant: CurrentTenant,
    session: SessionDep,
    response: Response,
    file: Annotated[UploadFile, File()],
    metadata: Annotated[
        str | None, Form(description="JSON object. Leave out to keep the current metadata.")
    ] = None,
) -> Document:
    meta = _parse_metadata(metadata)
    data = await file.read(settings.max_upload_bytes + 1)
    doc, queued = await document_service.replace_document(
        session, tenant.id, document_id, file.filename or "upload", file.content_type, data, meta
    )
    if not queued:
        response.status_code = status.HTTP_200_OK  # same file + metadata: nothing to do
    return doc


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(
    document_id: uuid.UUID, tenant: CurrentTenant, session: SessionDep, qdrant: QdrantDep
) -> None:
    await document_service.delete_document(session, tenant.id, document_id, qdrant)
