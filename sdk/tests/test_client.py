import io
import json

import httpx
import pytest
from helpers import CID, DID, collection_json, doc_json
from ragbase import DocumentFailedError, RagBase, WaitTimeoutError


def test_sends_bearer_key(make_client):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["auth"] = req.headers["authorization"]
        return httpx.Response(200, json=[])

    make_client(handler).collections.list()
    assert seen["auth"] == "Bearer rb_test"


def test_collections_crud(make_client):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path, req.content))
        if req.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(200, json=collection_json())

    rb: RagBase = make_client(handler)
    c = rb.collections.create("docs", config={"top_k": 3, "rerank": True})
    assert c.id == CID and c.config.top_k == 5
    rb.collections.update(CID, name="x")
    assert rb.collections.delete(CID) is None
    assert [m for m, _, _ in calls] == ["POST", "PATCH", "DELETE"]
    assert json.loads(calls[0][2])["config"] == {"top_k": 3, "rerank": True}
    assert json.loads(calls[1][2]) == {"name": "x"}  # only the passed fields are sent


def test_upload_sends_file_and_metadata(make_client):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["path"] = req.url.path
        seen["body"] = req.content
        seen["ctype"] = req.headers["content-type"]
        return httpx.Response(202, json=doc_json())

    rb = make_client(handler)
    doc = rb.documents.upload(CID, io.BytesIO(b"hello"), filename="a.txt", metadata={"team": "hr"})
    assert doc.id == DID
    assert seen["path"] == f"/v1/collections/{CID}/documents"
    assert seen["ctype"].startswith("multipart/form-data")
    assert b'filename="a.txt"' in seen["body"] and b"hello" in seen["body"]
    assert b'{"team": "hr"}' in seen["body"]


def test_upload_from_path(make_client, tmp_path):
    p = tmp_path / "notes.md"
    p.write_text("# hi")
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["body"] = req.content
        return httpx.Response(202, json=doc_json())

    make_client(handler).documents.upload(CID, p)
    assert b'filename="notes.md"' in seen["body"]


def test_upload_bytes_needs_filename(make_client):
    rb = make_client(lambda r: httpx.Response(202, json=doc_json()))
    with pytest.raises(ValueError, match="filename"):
        rb.documents.upload(CID, b"x")


def test_replace_without_metadata_omits_field(make_client):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["method"], seen["body"] = req.method, req.content
        return httpx.Response(202, json=doc_json(version=2))

    doc = make_client(handler).documents.replace(DID, b"v2", filename="a.txt")
    assert seen["method"] == "PUT" and doc.version == 2
    assert b'name="metadata"' not in seen["body"]


def test_wait_until_ready_polls(make_client):
    states = iter(["queued", "processing", "ready"])
    rb = make_client(lambda r: httpx.Response(200, json=doc_json(next(states))))
    doc = rb.documents.wait_until_ready(DID, poll_interval=0)
    assert doc.is_ready


def test_wait_until_ready_failed(make_client):
    rb = make_client(lambda r: httpx.Response(200, json=doc_json("failed", error="bad pdf")))
    with pytest.raises(DocumentFailedError, match="bad pdf"):
        rb.documents.wait_until_ready(DID, poll_interval=0)


def test_wait_until_ready_timeout(make_client):
    rb = make_client(lambda r: httpx.Response(200, json=doc_json("processing")))
    with pytest.raises(WaitTimeoutError):
        rb.documents.wait_until_ready(DID, timeout=0, poll_interval=0)


def test_query_body_and_result(make_client):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(req.content)
        return httpx.Response(
            200,
            json={
                "mode": "answer",
                "answer": "30 days [1]",
                "citations": [
                    {"n": 1, "document_id": DID, "filename": "a.txt", "page": 2, "chunk_index": 0}
                ],
                "chunks": [],
                "future_field": 1,  # unknown fields are ignored
            },
        )

    r = make_client(handler).query(CID, "pto?", top_k=3, filters={"team": "hr"})
    assert seen["body"] == {
        "collection_id": CID,
        "query": "pto?",
        "mode": "answer",
        "top_k": 3,
        "filters": {"team": "hr"},
    }
    assert r.answer == "30 days [1]" and r.citations[0].page == 2


def test_usage(make_client):
    rb = make_client(
        lambda r: httpx.Response(
            200,
            json={
                "plan": "free",
                "limits": {"documents": 10, "queries_per_month": 100, "requests_per_minute": 60},
                "used": {"documents": 1, "queries_this_month": 2},
                "period_start": "2026-01-01T00:00:00Z",
                "period_end": "2026-02-01T00:00:00Z",
                "by_kind": [
                    {
                        "kind": "query",
                        "events": 2,
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "cost_usd": 0.001,
                    }
                ],
                "total_cost_usd": 0.001,
            },
        )
    )
    u = rb.usage()
    assert u.used.queries_this_month == 2 and u.by_kind[0].kind == "query"
