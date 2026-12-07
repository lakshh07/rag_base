import uuid
from typing import Annotated

from fastapi import APIRouter, File, Response, UploadFile, status

from app.api.deps import CurrentTenant, SessionDep
from app.core.config import settings
from app.models import Document
from app.schemas.document import DocumentOut
from app.services import documents as document_service

router = APIRouter(tags=["Documents"])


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
) -> Document:
    data = await file.read(settings.max_upload_bytes + 1)  # +1 so the service can detect too big
    doc, created = await document_service.upload_document(
        session, tenant.id, collection_id, file.filename or "upload", file.content_type, data
    )
    if not created:
        response.status_code = status.HTTP_200_OK  # duplicate: return existing file
    return doc


@router.get("/documents/{document_id}", response_model=DocumentOut)
async def get_document(
    document_id: uuid.UUID, tenant: CurrentTenant, session: SessionDep
) -> Document:
    return await document_service.get_document(session, tenant.id, document_id)
