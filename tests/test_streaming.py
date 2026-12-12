import json
from collections.abc import Iterator

import pytest

from app.providers.usage import TokenUsage

pytestmark = pytest.mark.usefixtures("fake_graph")


def _events(body: str) -> list[tuple[str, dict]]:
    """Parse an SSE body into (event name, data) pairs."""
    out = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "event" in fields:
            out.append((fields["event"], json.loads(fields["data"])))
    return out


async def _stream(client, world, **body):
    body = {"collection_id": str(world["col_a"]), **body}
    return await client.post("/v1/query/stream", json=body, headers=world["a_headers"])


async def test_stream_sends_sources_then_tokens_then_done(client, world, llm):
    r = await _stream(client, world, query="How much vacation?")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")

    events = _events(r.text)
    names = [name for name, _ in events]
    assert names[0] == "sources"
    assert names[-1] == "done"
    assert set(names[1:-1]) == {"token"}
    assert len(names) > 3  # really streamed in pieces, not one blob

    sources = events[0][1]["chunks"]
    assert sources[0]["filename"] == "policy.txt"
    tokens = "".join(data["text"] for name, data in events if name == "token")
    done = events[-1][1]
    assert tokens == done["answer"] == llm.reply
    assert done["citations"][0]["document_id"] == sources[0]["document_id"]


async def test_stream_with_rerank_sends_reranked_sources(client, world):
    r = await _stream(client, world, query="vacation policy", rerank=True, top_k=1)
    sources = _events(r.text)[0][1]["chunks"]
    assert [c["filename"] for c in sources] == ["cats.txt"]  # fake reranker prefers "purr"


async def test_stream_no_hits(client, world, llm):
    r = await _stream(client, world, query="anything", filters={"team": "nobody"})
    events = _events(r.text)
    assert events[0] == ("sources", {"chunks": []})
    assert events[-1][1]["citations"] == []
    assert llm.prompts == []


async def test_stream_other_tenants_collection_is_plain_404(client, world):
    r = await _stream(client, world, collection_id=str(world["col_b"]), query="policy")
    assert r.status_code == 404  # checked before streaming starts


async def test_stream_llm_failure_becomes_error_event(client, world, fake_graph):
    class BrokenLLM:
        model = "gpt-4o-mini"

        def stream(self, system: str, user: str, usage: TokenUsage | None = None) -> Iterator[str]:
            yield "Employees "
            raise RuntimeError("model went away")

    fake_graph.llm = BrokenLLM
    r = await _stream(client, world, query="How much vacation?")
    assert r.status_code == 200  # headers were already sent
    names = [name for name, _ in _events(r.text)]
    assert names[-1] == "error"
    assert "done" not in names
