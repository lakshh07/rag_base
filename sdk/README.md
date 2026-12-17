# ragbase-sdk

Python client for the RAGBase API (sync and async).

```bash
pip install ragbase-sdk        # from this repo: uv add ./sdk
```

```python
from ragbase import RagBase

rb = RagBase(api_key="rb_...", base_url="http://localhost:8000")
doc = rb.documents.upload(collection_id, "handbook.pdf")
rb.documents.wait_until_ready(doc.id)
print(rb.query(collection_id, "What is the PTO policy?").answer)
```

## Usage

```python
# Collections
c = rb.collections.create("hr", config={"top_k": 5, "rerank": True})
rb.collections.list()
rb.collections.update(c.id, name="people")
rb.collections.delete(c.id)

# Documents (ingestion is async: wait_until_ready blocks until it is searchable)
doc = rb.documents.upload(c.id, "policy.pdf", metadata={"team": "hr"})
rb.documents.replace(doc.id, "policy-v2.pdf")  # new version, old chunks removed
rb.documents.delete(doc.id)

# Query: answer with citations, or just retrieve chunks, with metadata filters
r = rb.query(c.id, "How many sick days?", filters={"team": "hr"})
r.answer, r.citations, r.chunks
rb.query(c.id, "sick days", mode="retrieve")

# Streaming
for event in rb.query_stream(c.id, "How many sick days?"):
    ...  # SourcesEvent, then TokenEvent(s), then DoneEvent

rb.usage()  # plan, limits, usage, cost
```

Async: `from ragbase import AsyncRagBase`, then `async with AsyncRagBase(...) as rb:` and
`await` the same calls (`async for` for `query_stream`).

## Errors

Everything raises a subclass of `RagBaseError`: `AuthError` (401), `QuotaExceededError` (402),
`NotFoundError` (404), `ConflictError` (409), `RateLimitError` (429, has `.retry_after`),
`ValidationError` (4xx), `ServerError` (5xx), plus `DocumentFailedError`, `WaitTimeoutError`
and `StreamError`.
