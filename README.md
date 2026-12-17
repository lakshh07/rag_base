# RAGBase

[![CI](https://github.com/lakshh07/rag_base/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/lakshh07/rag_base/actions/workflows/ci.yml)

**Multi-tenant RAG-as-a-Service.** Companies upload documents, and RAGBase ingests them
in the background, then answers questions over them with citations, through one API.
Each company (tenant) is isolated, metered, rate-limited and capped by plan.

Built to show the systems-design side of RAG, not just the retrieval demo: tenant
isolation, async pipelines, consistency across three data stores, and cost control.

## Features

- **Async ingestion**: upload PDF / DOCX / Markdown / TXT, then parse, chunk, embed and index
  in Celery workers. Retries with backoff, and dedupe by content hash. Re-running a job
  never duplicates vectors.
- **Hybrid search**: dense vectors (OpenAI `text-embedding-3-small`) and BM25 sparse
  vectors in Qdrant, merged with Reciprocal Rank Fusion. Optional cross-encoder
  reranking (`bge-reranker-base`, runs locally) per collection or per query.
- **Cited answers**: a LangGraph pipeline (`retrieve → rerank → generate`). Answers cite
  sources as `[1]`, mapped to document, page and chunk. `mode=retrieve` returns just the chunks.
- **Streaming**: `POST /v1/query/stream` sends sources first, then tokens as the model
  writes them, over Server-Sent Events.
- **Document versioning**: replacing a document keeps the old version searchable until
  the new one is indexed. Deletes never leave orphaned vectors behind.
- **Metadata filters**: tag documents on upload (`{"team": "hr"}`) and filter queries by tag.
- **Multi-tenancy**: every Postgres query and every vector search is scoped by the tenant
  taken from the API key. A dedicated test suite tries to read, change and search another
  tenant's data through every route.
- **Usage metering**: every embedding, rerank and query is logged with tokens, USD cost
  and latency. `GET /v1/usage` shows it per tenant.
- **Plans, quotas and rate limits**: free and pro plans cap documents and monthly queries
  (402), plus a per-tenant Redis token-bucket rate limit (429 + `Retry-After`).

## Architecture

```mermaid
flowchart LR
    C[Client] -->|API key| API[FastAPI<br/>auth · rate limit · quotas]
    API --> PG[(Postgres<br/>tenants · docs · jobs · usage)]
    API --> S3[(S3 / SeaweedFS<br/>raw files)]
    API -->|enqueue| R[(Redis<br/>queue · rate limits)]
    R --> W[Celery worker<br/>parse → chunk → embed]
    W --> S3
    W --> Q[(Qdrant<br/>dense + BM25 vectors)]
    API --> G[LangGraph query pipeline<br/>hybrid search → rerank → generate]
    G --> Q
    G --> LLM[OpenAI]
    W --> LLM
```

**Upload**: the API stores the file in S3, creates `documents` and `ingestion_jobs` rows,
and enqueues a job. The worker parses, chunks and embeds the file, then upserts the chunks
into Qdrant with a `tenant_id` payload.

**Query**: the API checks the tenant's quota. The LangGraph pipeline searches Qdrant
(tenant and collection filters on every sub-search), optionally reranks, and streams an
answer from the LLM. Usage events are written to Postgres.

## Quickstart

Needs Docker and an OpenAI API key.

```bash
git clone https://github.com/lakshh07/rag_base.git && cd rag_base
cp .env.example .env            # set OPENAI_API_KEY and ADMIN_API_KEY
docker compose --profile app up -d --build
curl localhost:8000/health
```

Interactive API docs: http://localhost:8000/docs

### Walkthrough

```bash
ADMIN=<your ADMIN_API_KEY>

# 1. Create a tenant (admin). The response includes its API key, shown once.
KEY=$(curl -s localhost:8000/v1/tenants -H "X-Admin-Key: $ADMIN" \
  -H "Content-Type: application/json" -d '{"name": "Acme"}' | jq -r .api_key.key)
AUTH="Authorization: Bearer $KEY"

# 2. Create a collection
COL=$(curl -s localhost:8000/v1/collections -H "$AUTH" \
  -H "Content-Type: application/json" -d '{"name": "handbook"}' | jq -r .id)

# 3. Upload a document (ingested in the background) and check its status
DOC=$(curl -s localhost:8000/v1/collections/$COL/documents -H "$AUTH" \
  -F file=@handbook.pdf -F 'metadata={"team": "hr"}' | jq -r .id)
curl -s localhost:8000/v1/documents/$DOC -H "$AUTH" | jq .status   # queued → processing → ready

# 4. Ask a question, with or without streaming
curl -s localhost:8000/v1/query -H "$AUTH" -H "Content-Type: application/json" \
  -d "{\"collection_id\": \"$COL\", \"query\": \"How many vacation days do I get?\"}" | jq
curl -N localhost:8000/v1/query/stream -H "$AUTH" -H "Content-Type: application/json" \
  -d "{\"collection_id\": \"$COL\", \"query\": \"How many vacation days do I get?\"}"

# 5. See usage and cost
curl -s localhost:8000/v1/usage -H "$AUTH" | jq
```

## API

All routes are under `/v1` and authenticated with `Authorization: Bearer <api key>`,
except the admin routes, which use `X-Admin-Key`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/tenants` | Create a tenant and its first API key (admin) |
| PATCH | `/tenants/{id}` | Change a tenant's plan (admin) |
| GET · POST | `/api-keys` | List / create API keys |
| DELETE | `/api-keys/{id}` | Revoke a key |
| GET · POST | `/collections` | List / create collections (with retrieval config) |
| GET · PATCH · DELETE | `/collections/{id}` | Read / update config / delete with all its data |
| POST | `/collections/{id}/documents` | Upload a file (+ optional metadata JSON) |
| GET · PUT · DELETE | `/documents/{id}` | Status / replace with a new version / delete |
| POST | `/query` | Answer with citations, or `mode: "retrieve"` for chunks only |
| POST | `/query/stream` | Streamed answer (SSE: `sources`, `token`…, `done` or `error`) |
| GET | `/usage` | Plan, limits, usage and cost for a period |

## Python SDK

A typed client (sync and async) lives in [`sdk/`](sdk/README.md):

```python
from ragbase import RagBase

rb = RagBase(api_key="rb_...", base_url="http://localhost:8000")
rb.documents.upload(collection_id, "handbook.pdf")
print(rb.query(collection_id, "What is the PTO policy?").answer)
```

It also covers collections, document replace/delete, `wait_until_ready`, SSE streaming
(`query_stream`), `usage()` and typed errors (`QuotaExceededError`, `RateLimitError`, …).

## Design decisions

Trade-offs are written up as ADRs:

- [ADR 0001: Tenant isolation](docs/adr/0001-tenant-isolation.md). One shared schema
  with `tenant_id` everywhere, and one Qdrant collection with a tenant-indexed payload
  filter. Other tenants' resources return 404, not 403, so their existence isn't revealed.
- [ADR 0002: Document versions and deletion](docs/adr/0002-document-versions-and-deletion.md).
  Versioned chunk ids: the new version is written before the old one is removed. Workers
  re-check the document *after* writing, so a replace or delete racing an ingestion job
  can't leave stale vectors behind.
- [ADR 0003: Metering, quotas and rate limits](docs/adr/0003-metering-quotas-rate-limits.md).
  Token counts come from provider responses, costs are stored per event, quotas are soft,
  and the token bucket runs as an atomic Lua script in Redis that fails open.

## Development

```bash
uv sync                                     # Python 3.12 deps
docker compose up -d                        # Postgres, Redis, Qdrant, SeaweedFS only
uv run alembic upgrade head
uv run uvicorn app.main:app --reload        # API
uv run celery -A app.workers.celery_app worker -l info   # worker
uv run pytest                               # tests (need the compose services running)
uv run ruff check . && uv run pyright       # lint + types
```

Tests run against real Postgres, Redis and Qdrant. S3 and all AI providers are replaced
by deterministic fakes, so tests need no network access and no API keys. Highlights:

- `tests/test_tenant_isolation.py`: tenant B against every route with tenant A's ids,
  plus checks below the API (vector payloads, forged collection ids at the search layer).
- `tests/test_document_lifecycle.py`: replace and delete, including a worker finishing
  *after* the document was replaced or deleted.
- `tests/test_streaming.py`, `test_metering.py`, `test_quotas.py`, `test_rate_limit.py`.

### Project layout

```
app/
  api/         thin FastAPI routers + auth / rate-limit dependencies
  services/    business logic (documents, ingestion, query, metering, quotas, ...)
  pipelines/   LangGraph query graph
  providers/   swappable embeddings / sparse / reranker / LLM / parsers
  models/      SQLAlchemy models        schemas/  Pydantic request/response models
  workers/     Celery app + tasks       core/     config, DB, plans, pricing
migrations/    Alembic
tests/
docs/          ADRs, deploy guide
```

## Deployment

One VM with Docker Compose and Caddy for HTTPS, or managed Postgres, Redis, Qdrant and S3
with just the API and worker containers. See [docs/deploy.md](docs/deploy.md).

## Roadmap

- [ ] Evals: hit rate, MRR, faithfulness, answer relevance per collection
- [ ] Tracing of every query (retrieval / rerank / generation spans) via LLMWatch
- [ ] Benchmarks: tenant-isolation strategies, chunking, reranker on/off, load test (p50/p95)
- [x] Python SDK
- [ ] Usage dashboard
