# ADR 0003: Usage metering, plan quotas and rate limiting

- Status: Accepted
- Date: 2026-12-12

## Context
Tenants share the same LLM/embedding budget and the same servers. We need to know
what each tenant costs, cap what each plan allows, and stop one tenant from
flooding the API (noisy neighbour).

## Decision
**Metering**: one `usage_events` row per provider call: `embed` (ingestion and the
query's own embedding), `rerank`, and exactly one `query` per query request (carries
the LLM tokens; 0 in retrieve mode). Token counts come from the provider's response
(OpenAI `usage`, `stream_options.include_usage` when streaming), not from guessing.
Cost = tokens × price table (`app/core/pricing.py`), stored per row so later price
changes don't rewrite history. `collection_id` has no foreign key: usage history
outlives deleted collections. Ingestion saves its event right after embedding, so
money spent is recorded even if a later step fails.

**Quotas** (`app/core/plans.py`): documents (total) checked on new uploads;
queries per calendar month (UTC) counted from `usage_events`. Over the limit = 402
("upgrade", retrying won't help). Soft limits: count-then-act, so two requests at
the same instant can go one over. Accepted: exact limits would need a lock or
counter per tenant on every request.

**Rate limit**: token bucket per tenant in Redis, done in one Lua script (atomic
across API servers, uses Redis' clock). Bucket size = requests per minute, so short
bursts are fine but the average is capped. Applied inside the auth dependency, so
every tenant route is covered. Over the limit = 429 + `Retry-After`.
**Fails open**: if Redis is down, requests are allowed (logged).

## Alternatives
- Fixed window counter (`INCR` per minute): simpler, but allows 2× the limit at a
  window edge.
- Fail closed when Redis is down: safer against abuse, but a Redis blip takes the
  whole API down. Revisit if abuse becomes a real problem.
- Monthly counters in Redis instead of counting rows: faster at high volume, but a
  second source of truth. The indexed COUNT is fine at this scale.

## Consequences
- Every authenticated request does one Redis round trip.
- A query costs one extra COUNT on `(tenant_id, kind, created_at)` (indexed).
- Prices must be kept up to date by hand; unknown models are logged and cost 0.
