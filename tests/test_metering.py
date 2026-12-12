"""Every embed / rerank / query is logged with tokens, cost and latency."""

from collections.abc import Iterator
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.pricing import cost_usd
from app.models import UsageEvent
from app.providers.usage import TokenUsage

pytestmark = pytest.mark.usefixtures("fake_graph")


async def _events(db_session, tenant_id) -> list[UsageEvent]:
    rows = await db_session.scalars(
        select(UsageEvent).where(UsageEvent.tenant_id == tenant_id).order_by(UsageEvent.kind)
    )
    return list(rows)


def _kinds(events: list[UsageEvent]) -> list[str]:
    return sorted(e.kind for e in events)


async def _query(client, world, **body):
    body = {"collection_id": str(world["col_a"]), "query": "How much vacation?", **body}
    return await client.post("/v1/query", json=body, headers=world["a_headers"])


def test_cost_math():
    # gpt-4o-mini: $0.15 in + $0.60 out per 1M tokens
    assert cost_usd("gpt-4o-mini", 1_000_000, 1_000_000) == Decimal("0.75")
    assert cost_usd("text-embedding-3-small", 500_000, 0) == Decimal("0.01")
    assert cost_usd("some-unknown-model", 1000, 1000) == 0
    assert cost_usd(None, 1000, 0) == 0


async def test_ingestion_logs_embed_cost(world, db_session):
    events = await _events(db_session, world["a"])
    assert _kinds(events) == ["embed", "embed"]  # cats.txt + policy.txt
    e = events[0]
    assert e.collection_id == world["col_a"]
    assert e.model == "text-embedding-3-small"
    assert e.input_tokens > 0
    assert e.cost_usd == cost_usd(e.model, e.input_tokens, 0)


async def test_answer_logs_embed_and_query_with_llm_tokens(client, world, db_session, llm):
    before = len(await _events(db_session, world["a"]))
    assert (await _query(client, world)).status_code == 200

    new = (await _events(db_session, world["a"]))[before:]
    by_kind = {e.kind: e for e in new}
    assert _kinds(new) == ["embed", "query"]
    assert by_kind["embed"].input_tokens == 3  # "How much vacation?" = 3 words
    q = by_kind["query"]
    assert q.model == "gpt-4o-mini"
    assert q.input_tokens > 0
    assert q.output_tokens == len(llm.reply.split())  # FakeLLM: 1 word = 1 token
    assert q.cost_usd > 0
    assert q.latency_ms >= 0


async def test_retrieve_logs_query_without_llm(client, world, db_session):
    before = len(await _events(db_session, world["a"]))
    assert (await _query(client, world, mode="retrieve")).status_code == 200
    q = next(e for e in (await _events(db_session, world["a"]))[before:] if e.kind == "query")
    assert q.model is None
    assert (q.input_tokens, q.output_tokens, q.cost_usd) == (0, 0, 0)


async def test_rerank_is_logged(client, world, db_session):
    before = len(await _events(db_session, world["a"]))
    await _query(client, world, mode="retrieve", rerank=True)
    new = (await _events(db_session, world["a"]))[before:]
    assert _kinds(new) == ["embed", "query", "rerank"]
    assert next(e for e in new if e.kind == "rerank").cost_usd == 0  # local model


async def test_stream_logs_usage(client, world, db_session, llm):
    before = len(await _events(db_session, world["a"]))
    body = {"collection_id": str(world["col_a"]), "query": "How much vacation?"}
    r = await client.post("/v1/query/stream", json=body, headers=world["a_headers"])
    assert r.status_code == 200
    new = (await _events(db_session, world["a"]))[before:]
    assert _kinds(new) == ["embed", "query"]
    assert next(e for e in new if e.kind == "query").output_tokens == len(llm.reply.split())


async def test_failed_stream_still_counts_as_a_query(client, world, db_session, fake_graph):
    class BrokenLLM:
        model = "gpt-4o-mini"

        def stream(self, system: str, user: str, usage: TokenUsage | None = None) -> Iterator[str]:
            yield "Employees "
            raise RuntimeError("model went away")

    fake_graph.llm = BrokenLLM
    before = len(await _events(db_session, world["a"]))
    body = {"collection_id": str(world["col_a"]), "query": "How much vacation?"}
    r = await client.post("/v1/query/stream", json=body, headers=world["a_headers"])
    assert "event: error" in r.text
    new = (await _events(db_session, world["a"]))[before:]
    assert _kinds(new) == ["embed", "query"]
