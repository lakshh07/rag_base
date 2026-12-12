from typing import Annotated

from fastapi import APIRouter, Depends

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
