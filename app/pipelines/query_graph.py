"""LangGraph query pipeline: retrieve -> (rerank) -> (generate).

Providers are sync, so each call runs in a thread to keep the event loop free.
"""

import asyncio
import operator
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from qdrant_client import QdrantClient
from starlette.concurrency import iterate_in_threadpool

from app.models import UsageKind
from app.providers.embeddings import Embedder, get_embedder
from app.providers.llm import LLM, get_llm
from app.providers.reranker import Reranker, get_reranker
from app.providers.sparse import SparseEncoder, get_sparse_encoder
from app.providers.usage import TokenUsage
from app.services import generation, vector_store
from app.services.metering import UsageRecord, ms_since
from app.services.vector_store import Hit


class QueryState(TypedDict):
    # input
    tenant_id: uuid.UUID
    collection_id: uuid.UUID
    query: str
    mode: Literal["answer", "retrieve"]
    top_k: int
    rerank: bool
    rerank_candidates: int
    filters: dict[str, Any]
    # filled in by nodes
    hits: NotRequired[list[Hit]]
    answer: NotRequired[str]
    # operator.add: each node's records are appended, not overwritten.
    usage: NotRequired[Annotated[list[UsageRecord], operator.add]]


@dataclass
class QueryDeps:
    embedder: Embedder
    sparse: SparseEncoder
    qdrant: QdrantClient
    # Factories: heavy/keyed providers load only when a query actually needs them.
    reranker: Callable[[], Reranker]
    llm: Callable[[], LLM]


QueryGraph = CompiledStateGraph[QueryState, None, QueryState, QueryState]


def build_query_graph(deps: QueryDeps) -> QueryGraph:
    async def retrieve(state: QueryState) -> dict[str, Any]:
        q = state["query"]
        limit = state["rerank_candidates"] if state["rerank"] else state["top_k"]
        tokens, start = TokenUsage(), time.perf_counter()
        dense, sparse = await asyncio.gather(
            asyncio.to_thread(deps.embedder.embed, [q], tokens),
            asyncio.to_thread(deps.sparse.embed_query, q),
        )
        embed = UsageRecord(
            UsageKind.EMBED, deps.embedder.model, tokens.input_tokens, 0, ms_since(start)
        )
        hits = await asyncio.to_thread(
            vector_store.hybrid_search,
            deps.qdrant,
            tenant_id=state["tenant_id"],
            collection_id=state["collection_id"],
            dense=dense[0],
            sparse=sparse,
            limit=limit,
            metadata=state["filters"],
        )
        return {"hits": hits, "usage": [embed]}

    async def rerank(state: QueryState) -> dict[str, Any]:
        hits = state.get("hits", [])
        if not hits:
            return {}
        texts = [h.text for h in hits]
        start = time.perf_counter()
        reranker = await asyncio.to_thread(deps.reranker)  # first call loads the model
        scores = await asyncio.to_thread(reranker.score, state["query"], texts)
        ranked = sorted(zip(scores, hits, strict=True), key=lambda p: p[0], reverse=True)
        # Local model: no tokens or cost, but the time is worth tracking.
        record = UsageRecord(UsageKind.RERANK, reranker.model, latency_ms=ms_since(start))
        return {
            "hits": [replace(h, score=s) for s, h in ranked[: state["top_k"]]],
            "usage": [record],
        }

    async def generate(state: QueryState) -> dict[str, Any]:
        # Each piece goes to the stream writer as it arrives: graph.astream(stream_mode="custom")
        # hands it to the SSE endpoint. With ainvoke() the writer does nothing.
        write = get_stream_writer()
        hits = state.get("hits", [])
        if not hits:
            write(generation.NO_CONTEXT_ANSWER)
            return {"answer": generation.NO_CONTEXT_ANSWER}
        prompt = generation.build_user_prompt(state["query"], hits)
        llm, tokens = deps.llm(), TokenUsage()
        pieces: list[str] = []
        # The LLM client is sync: pull each piece in a worker thread, keep the event loop free.
        async for piece in iterate_in_threadpool(
            llm.stream(generation.SYSTEM_PROMPT, prompt, tokens)
        ):
            pieces.append(piece)
            write(piece)
        # The query's own event; the service sets its latency to the whole request's.
        record = UsageRecord(UsageKind.QUERY, llm.model, tokens.input_tokens, tokens.output_tokens)
        return {"answer": "".join(pieces), "usage": [record]}

    def after_retrieve(state: QueryState) -> str:
        if state["rerank"]:
            return "rerank"
        return "generate" if state["mode"] == "answer" else END

    def after_rerank(state: QueryState) -> str:
        return "generate" if state["mode"] == "answer" else END

    g = StateGraph(QueryState)
    g.add_node("retrieve", retrieve)
    g.add_node("rerank", rerank)
    g.add_node("generate", generate)
    g.add_edge(START, "retrieve")
    g.add_conditional_edges("retrieve", after_retrieve, ["rerank", "generate", END])
    g.add_conditional_edges("rerank", after_rerank, ["generate", END])
    g.add_edge("generate", END)
    return g.compile()


@lru_cache
def get_query_graph() -> QueryGraph:
    deps = QueryDeps(
        embedder=get_embedder(),
        sparse=get_sparse_encoder(),
        qdrant=vector_store.get_qdrant(),
        reranker=get_reranker,
        llm=get_llm,
    )
    return build_query_graph(deps)
