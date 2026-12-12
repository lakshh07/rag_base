from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi.sse import EventSourceResponse

from app.api.deps import CurrentTenant, SessionDep
from app.pipelines.query_graph import QueryGraph, get_query_graph
from app.schemas.query import QueryRequest, QueryResponse
from app.services import query as query_service

router = APIRouter(tags=["Query"])

QueryGraphDep = Annotated[QueryGraph, Depends(get_query_graph)]


@router.post("/query", response_model=QueryResponse)
async def query(
    body: QueryRequest, tenant: CurrentTenant, session: SessionDep, graph: QueryGraphDep
) -> QueryResponse:
    return await query_service.run_query(session, tenant.id, body, graph)


# Not response_class=EventSourceResponse: FastAPI would then expect a generator endpoint,
# and we want the collection check (404) to happen before the stream starts.
@router.post(
    "/query/stream",
    response_class=Response,
    responses={200: {"content": {"text/event-stream": {}}, "description": "SSE stream"}},
)
async def query_stream(
    body: QueryRequest, tenant: CurrentTenant, session: SessionDep, graph: QueryGraphDep
) -> EventSourceResponse:
    """Answer mode only. Server-Sent Events: `sources`, `token`..., then `done` or `error`."""
    events = await query_service.stream_query(session, tenant.id, body, graph)
    return EventSourceResponse(events, headers={"X-Accel-Buffering": "no"})
