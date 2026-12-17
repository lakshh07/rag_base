import httpx
import pytest
from helpers import CID, DID, collection_json, doc_json
from ragbase import DocumentFailedError, NotFoundError, StreamError, TokenEvent
from test_stream import SSE, sse_response


async def test_async_collections_and_error(make_async_client):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET" and req.url.path.endswith("missing"):
            return httpx.Response(404, json={"detail": "Collection not found"})
        return httpx.Response(200, json=[collection_json()])

    async with make_async_client(handler) as rb:
        assert (await rb.collections.list())[0].id == CID
        with pytest.raises(NotFoundError):
            await rb.collections.get("missing")


async def test_async_upload_and_wait(make_async_client):
    states = iter(["processing", "ready"])

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            return httpx.Response(202, json=doc_json())
        return httpx.Response(200, json=doc_json(next(states)))

    async with make_async_client(handler) as rb:
        doc = await rb.documents.upload(CID, b"hi", filename="a.txt", metadata={"a": 1})
        ready = await rb.documents.wait_until_ready(doc.id, poll_interval=0)
        assert ready.is_ready


async def test_async_wait_failed(make_async_client):
    async with make_async_client(
        lambda r: httpx.Response(200, json=doc_json("failed", error="boom"))
    ) as rb:
        with pytest.raises(DocumentFailedError, match="boom"):
            await rb.documents.wait_until_ready(DID, poll_interval=0)


async def test_async_query_and_stream(make_async_client):
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/query/stream":
            return sse_response(SSE)
        return httpx.Response(200, json={"mode": "retrieve", "answer": None, "chunks": []})

    async with make_async_client(handler) as rb:
        assert (await rb.query(CID, "q", mode="retrieve")).answer is None
        tokens = [e.text async for e in rb.query_stream(CID, "q") if isinstance(e, TokenEvent)]
        assert "".join(tokens) == "Hello"


async def test_async_stream_error(make_async_client):
    body = 'event: error\ndata: {"detail": "Query failed"}\n\n'
    async with make_async_client(lambda r: sse_response(body)) as rb:
        with pytest.raises(StreamError):
            _ = [e async for e in rb.query_stream(CID, "q")]
