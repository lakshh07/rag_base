import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any, cast

from fastapi.sse import format_sse_event
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Document
from app.pipelines.query_graph import QueryGraph, QueryState
from app.schemas.collection import CollectionConfig
from app.schemas.query import ChunkOut, Citation, QueryRequest, QueryResponse
from app.services import metering, quotas
from app.services.collections import get_collection
from app.services.generation import cited_numbers
from app.services.metering import UsageRecord
from app.services.vector_store import Hit

logger = logging.getLogger(__name__)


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


async def _graph_input(
    session: AsyncSession, tenant_id: uuid.UUID, req: QueryRequest
) -> QueryState:
    collection = await get_collection(session, tenant_id, req.collection_id)  # 404 if not ours
    await quotas.check_queries(session, tenant_id)  # 402 if the month's queries are used up
    cfg = CollectionConfig.model_validate(collection.config)
    return {
        "tenant_id": tenant_id,  # from the API key, never from the request body
        "collection_id": collection.id,
        "query": req.query,
        "mode": req.mode,
        "top_k": req.top_k or cfg.top_k,
        "rerank": cfg.rerank if req.rerank is None else req.rerank,
        "rerank_candidates": cfg.rerank_candidates,
        "filters": req.filters,
    }


def _chunks(hits: list[Hit], names: dict[uuid.UUID, str]) -> list[ChunkOut]:
    return [
        ChunkOut(
            document_id=h.document_id,
            document_version=h.document_version,
            filename=names.get(h.document_id, "(deleted)"),
            page=h.page,
            chunk_index=h.chunk_index,
            text=h.text,
            score=h.score,
        )
        for h in hits
    ]


def _citations(answer: str, hits: list[Hit], names: dict[uuid.UUID, str]) -> list[Citation]:
    return [
        Citation(
            n=n,
            document_id=hits[n - 1].document_id,
            document_version=hits[n - 1].document_version,
            filename=names.get(hits[n - 1].document_id, "(deleted)"),
            page=hits[n - 1].page,
            chunk_index=hits[n - 1].chunk_index,
        )
        for n in cited_numbers(answer, len(hits))
    ]


async def _save_usage(
    session: AsyncSession, state: QueryState, records: list[UsageRecord], start: float
) -> None:
    records = metering.with_query_event(records, metering.ms_since(start))
    metering.add_events(session, state["tenant_id"], state["collection_id"], records)
    await session.commit()


async def run_query(
    session: AsyncSession, tenant_id: uuid.UUID, req: QueryRequest, graph: QueryGraph
) -> QueryResponse:
    start = time.perf_counter()
    graph_input = await _graph_input(session, tenant_id, req)
    state = await graph.ainvoke(graph_input)
    await _save_usage(session, graph_input, state.get("usage", []), start)
    hits: list[Hit] = state.get("hits", [])
    names = await _filenames(session, tenant_id, {h.document_id for h in hits})
    chunks = _chunks(hits, names)
    if req.mode == "retrieve":
        return QueryResponse(mode="retrieve", answer=None, citations=[], chunks=chunks)

    answer = state.get("answer", "")
    return QueryResponse(
        mode="answer", answer=answer, citations=_citations(answer, hits, names), chunks=chunks
    )


# --- Streaming (Server-Sent Events) ---------------------------------------------------------


def _sse(event: str, data: BaseModel | dict[str, Any]) -> bytes:
    payload = data.model_dump_json() if isinstance(data, BaseModel) else json.dumps(data)
    return format_sse_event(event=event, data_str=payload)


class _Sources(BaseModel):
    chunks: list[ChunkOut]


class _Done(BaseModel):
    answer: str
    citations: list[Citation]


async def stream_query(
    session: AsyncSession, tenant_id: uuid.UUID, req: QueryRequest, graph: QueryGraph
) -> AsyncIterator[bytes]:
    """Checks run NOW (a bad collection is a normal 404); the returned iterator streams.

    Events, in order: `sources` (chunks used), many `token` ({"text": ...}),
    then `done` ({"answer", "citations"}) or `error` ({"detail"}).
    """
    start = time.perf_counter()
    state = await _graph_input(session, tenant_id, req.model_copy(update={"mode": "answer"}))
    return _events(session, tenant_id, state, graph, start)


async def _events(
    session: AsyncSession,
    tenant_id: uuid.UUID,
    state: QueryState,
    graph: QueryGraph,
    start: float,
) -> AsyncIterator[bytes]:
    # The final list of chunks comes from rerank if it runs, otherwise from retrieve.
    sources_node = "rerank" if state["rerank"] else "retrieve"
    hits: list[Hit] = []
    names: dict[uuid.UUID, str] = {}
    usage: list[UsageRecord] = []
    answer = ""
    try:
        # "updates" = each node's output when it finishes; "custom" = the generate node's pieces.
        async for kind, data in graph.astream(state, stream_mode=["updates", "custom"]):
            if kind == "custom":
                yield _sse("token", {"text": data})
                continue
            update = cast(dict[str, dict[str, Any] | None], data)  # {node name: its output}
            for output in update.values():
                usage += (output or {}).get("usage", [])
            if sources_node in update:
                hits = (update[sources_node] or {}).get("hits", hits)
                names = await _filenames(session, tenant_id, {h.document_id for h in hits})
                yield _sse("sources", _Sources(chunks=_chunks(hits, names)))
            elif "generate" in update:
                answer = (update["generate"] or {}).get("answer", "")
        await _save_usage(session, state, usage, start)
        yield _sse("done", _Done(answer=answer, citations=_citations(answer, hits, names)))
    except Exception:
        # Headers (200) are already sent: the only way to report a failure is an event.
        logger.exception("Streaming query failed")
        yield _sse("error", {"detail": "Query failed"})
        await _record_failed_stream(session, state, usage, start)


async def _record_failed_stream(
    session: AsyncSession, state: QueryState, usage: list[UsageRecord], start: float
) -> None:
    """A failed query still counts and still cost what was spent before it failed."""
    try:
        await session.rollback()
        await _save_usage(session, state, usage, start)
    except Exception:
        logger.exception("Could not record usage for a failed query")
