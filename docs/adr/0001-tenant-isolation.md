# ADR 0001: Tenant isolation strategy

- Status: Accepted
- Date: 2026-11-27

## Context
RAGBase is multi-tenant. Many tenants' data (API keys, collections, later documents
and vectors) lives in the same Postgres and Qdrant. A bug that leaks one tenant's
data to another is the worst failure this product can have.

## Options
1. **Shared schema, `tenant_id` column on every table**: one set of tables, every query filters by tenant.
2. **Schema per tenant**: same DB, separate Postgres schema each.
3. **Database per tenant**: strongest isolation.

| | Shared schema | Schema/tenant | DB/tenant |
|---|---|---|---|
| Isolation | App-enforced | Strong | Strongest |
| Migrations | One run | N runs | N runs |
| Cost / ops | Low | Medium | High |
| Scales to many small tenants | Yes | Poorly (catalog bloat) | No |

## Decision
Shared schema with a `tenant_id` column (option 1).

## Consequences
- Every query MUST filter by `tenant_id`. Enforced by:
  - service functions take `tenant_id` as a required argument;
  - tenant comes only from the authenticated API key (`get_current_tenant`), never from request input;
  - cross-tenant tests (other tenant's resources return 404, not 403, to avoid revealing existence).
- API key lookup by prefix is the single intentionally unscoped query (it's how we find the tenant).
- Future hardening: Postgres Row-Level Security as a second safety net; Qdrant
  payload filter on `tenant_id` for every search (Phase 3).
