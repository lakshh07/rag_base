import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.pipelines.query_graph import QueryGraph
from app.schemas.collection import CollectionConfig
from app.schemas.query import ChunkOut, Citation, QueryRequest, QueryResponse
from app.services.collections import get_collection
from app.services.generation import cited_numbers
from app.services.vector_store import Hit


async def _filenames(
    session: AsyncSession, tenant_id: uuid.UUID, ids: set[uuid.UUID]
) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    rows = await session.execute(
        select(Document.id, Document.filename).where(
            Document.tenant_id == tenant_id, Document.id.in_(ids)
        )
    )
    return {r.id: r.filename for r in rows}


async def run_query(
    session: AsyncSession, tenant_id: uuid.UUID, req: QueryRequest, graph: QueryGraph
) -> QueryResponse:
    collection = await get_collection(session, tenant_id, req.collection_id)  # 404 if not ours
    cfg = CollectionConfig.model_validate(collection.config)

    state = await graph.ainvoke(
        {
            "tenant_id": tenant_id,  # from the API key, never from the request body
            "collection_id": collection.id,
            "query": req.query,
            "mode": req.mode,
            "top_k": req.top_k or cfg.top_k,
            "rerank": cfg.rerank if req.rerank is None else req.rerank,
            "rerank_candidates": cfg.rerank_candidates,
            "filters": req.filters,
        }
    )
    hits: list[Hit] = state.get("hits", [])
    names = await _filenames(session, tenant_id, {h.document_id for h in hits})

    def filename(h: Hit) -> str:
        return names.get(h.document_id, "(deleted)")

    chunks = [
        ChunkOut(
            document_id=h.document_id,
            filename=filename(h),
            page=h.page,
            chunk_index=h.chunk_index,
            text=h.text,
            score=h.score,
        )
        for h in hits
    ]
    if req.mode == "retrieve":
        return QueryResponse(mode="retrieve", answer=None, citations=[], chunks=chunks)

    answer = state.get("answer", "")
    citations = [
        Citation(
            n=n,
            document_id=hits[n - 1].document_id,
            filename=filename(hits[n - 1]),
            page=hits[n - 1].page,
            chunk_index=hits[n - 1].chunk_index,
        )
        for n in cited_numbers(answer, len(hits))
    ]
    return QueryResponse(mode="answer", answer=answer, citations=citations, chunks=chunks)
