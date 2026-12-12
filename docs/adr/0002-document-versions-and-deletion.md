# ADR 0002: Document versions and deletion without orphaned vectors

- Status: Accepted
- Date: 2026-12-12

## Context
A document lives in three places: a Postgres row (source of truth), chunks in Qdrant,
and the raw file in S3. They can't be changed in one transaction. Ingestion also runs
in a worker that can be mid-way through a document when it's replaced or deleted.
Requirements: no orphaned vectors, no stale content in answers, no gap where a
replaced document can't be found.

## Decision
**Replace (PUT /v1/documents/{id})**
- Bump `version` under a row lock (`SELECT ... FOR UPDATE`), store the file at a new
  key (`.../{doc}/v{n}`), queue a job. Same file + same metadata = no-op.
- Point ids include the version, so v2 is written next to v1. Only after v2 is fully
  written does the worker delete versions `< 2`. Old content stays searchable until
  then (no gap). If v2 fails to ingest, v1 keeps serving.
- After writing, the worker re-reads the row. If the version moved on (or the doc is
  being deleted), it deletes its own points and stops. Because it checks *after*
  writing, either it cleans up or the newer writer does — never neither.

**Delete document**: `status = deleting` (commit) → delete vectors → delete files →
delete row. Each step is idempotent; if one fails the doc stays `deleting` and DELETE
can simply be called again. Workers seeing `deleting` throw their output away.

**Delete collection**: delete row first (documents and jobs cascade), then vectors and
files. Leftovers after a failure are unreachable: search needs the collection to exist.

## Alternatives
- Delete old chunks before writing new ones (Phase 2 approach): simple, but a
  replace leaves a window with no results, and a failed re-ingest loses the old content.
- Transactional outbox / cleanup queue: strongest guarantee, more moving parts.
  Revisit if failed deletes show up in practice.

## Consequences
- A failed DELETE needs a retry (visible as `status = deleting`).
- Between "v2 written" and "v1 deleted" a query may briefly see both versions.
- `document_version` gets an integer payload index (range filter on delete).
