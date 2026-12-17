import httpx
import pytest
from helpers import CID, DID
from ragbase import DoneEvent, QuotaExceededError, SourcesEvent, StreamError, TokenEvent
from ragbase._core import iter_events

CHUNK = {
    "document_id": DID,
    "filename": "a.txt",
    "page": None,
    "chunk_index": 0,
    "text": "t",
    "score": 0.9,
}
SSE = (
    'event: sources\ndata: {"chunks": [' + __import__("json").dumps(CHUNK) + "]}\n\n"
    'event: token\ndata: {"text": "Hel"}\n\n'
    ": ping\n\n"
    'event: token\ndata: {"text": "lo"}\n\n'
    'event: done\ndata: {"answer": "Hello", "citations": []}\n\n'
)


def sse_response(body: str) -> httpx.Response:
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def test_stream_events(make_client):
    rb = make_client(lambda r: sse_response(SSE))
    events = list(rb.query_stream(CID, "hi"))
    assert isinstance(events[0], SourcesEvent) and events[0].chunks[0].score == 0.9
    assert "".join(e.text for e in events if isinstance(e, TokenEvent)) == "Hello"
    assert isinstance(events[-1], DoneEvent) and events[-1].answer == "Hello"


def test_stream_error_event_raises(make_client):
    body = 'event: token\ndata: {"text": "a"}\n\nevent: error\ndata: {"detail": "Query failed"}\n\n'
    rb = make_client(lambda r: sse_response(body))
    it = rb.query_stream(CID, "hi")
    assert isinstance(next(it), TokenEvent)
    with pytest.raises(StreamError, match="Query failed"):
        next(it)


def test_stream_http_error_before_start(make_client):
    rb = make_client(lambda r: httpx.Response(402, json={"detail": "Monthly query quota used"}))
    with pytest.raises(QuotaExceededError):
        list(rb.query_stream(CID, "hi"))


def test_parser_handles_tiny_chunks_and_crlf():
    lines = iter(
        [
            "event: token",
            'data: {"text": "x"}',
            "",
            "",  # stray blank line
            "event: mystery",  # unknown events are skipped
            "data: {}",
            "",
            "event: done",
            'data: {"answer": "x",',  # multi-line data joins with \n (valid JSON whitespace)
            'data: "citations": []}',
            "",
        ]
    )
    out = list(iter_events(lines))
    assert [type(e) for e in out] == [TokenEvent, DoneEvent]
