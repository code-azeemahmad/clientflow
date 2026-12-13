---
name: add-endpoint
description: Checklist for adding or changing a FastAPI endpoint in ClientFlow (schema, auth, rate limit, audit, tests, OpenAPI, RTK Query client, docs). Use whenever a route is created or its contract changes.
argument-hint: "[METHOD /path]"
---

Add or change the endpoint **$ARGUMENTS** following ClientFlow conventions.

1. **Design check** — Find it in `docs/api.md`. If it is not there, propose the row (method, route, auth class, purpose, request → response) and confirm with me before coding.
2. **Schemas** (`modules/<domain>/schemas.py`) — Pydantic v2, `ConfigDict(extra="forbid")`, length caps, `Literal`/`StrEnum` for enums, UUID path params, cursor pagination model for lists.
3. **Service** (`service.py`) — business rules and the transaction live here; raise domain errors from `core/errors.py`; filter by `firm_id`; call `audit.record(...)` for security-relevant actions; enforce `plans.py` limits (402).
4. **Router** (`router.py`) — dependencies: `current_staff` / `require_owner` / `current_portal`; CSRF dependency on non-GET; `rate_limit(...)` class from `docs/api.md` §5; `response_model`; correct status code (201/202/204). No ORM access.
5. **Tests** — integration tests: happy path, validation (RFC 9457 shape), auth (unauthenticated, no MFA, wrong role, portal scope), **cross-tenant 404**, rate limit if public. Add the route to `tests/security/test_authz_matrix.py` and `test_cross_tenant.py`.
6. **Contract** — run `make openapi`; confirm `contracts/openapi.json` and `apps/web/src/lib/api/generated.ts` changed as expected; add RTK Query tag invalidation in `baseApi` enhancements if the endpoint mutates data.
7. **Docs** — update the row in `docs/api.md` (and `docs/requirements.md` if the requirement changed).
8. **Verify** — `make check` green.
