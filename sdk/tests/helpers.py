from typing import Any

CID = "11111111-1111-1111-1111-111111111111"
DID = "22222222-2222-2222-2222-222222222222"
TS = "2026-01-01T00:00:00Z"


def doc_json(status: str = "queued", **over: Any) -> dict[str, Any]:
    return {
        "id": DID,
        "collection_id": CID,
        "filename": "a.txt",
        "mime_type": "text/plain",
        "content_hash": "abc",
        "version": 1,
        "status": status,
        "error": None,
        "chunk_count": 0,
        "created_at": TS,
        "updated_at": TS,
        **over,
    }


def collection_json(**over: Any) -> dict[str, Any]:
    return {
        "id": CID,
        "name": "docs",
        "description": None,
        "created_at": TS,
        "config": {"top_k": 5, "rerank": False, "rerank_candidates": 20},
        **over,
    }
