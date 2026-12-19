# ClientFlow — Testing Strategy

Goal: prove the full loop works and that tenant isolation and auth cannot regress. Tests run offline (fakes for storage, scanner, email, LLM, billing) except Postgres and Valkey, which are **real** (testcontainers) because RLS cannot be tested on SQLite.

## 1. Test pyramid

| Layer | Tool | Location | What | Runs |
|---|---|---|---|---|
| Unit | pytest | `apps/api/tests/unit/` | Pure logic: reminder schedule, quiet hours, recurrence periods, AI decision checks, plan limits, token hashing, status machines | every commit |
| Integration (API + DB) | pytest + FastAPI `TestClient` (httpx; endpoints are sync) + testcontainers PG18/Valkey/Mailpit + moto | `tests/integration/` | Endpoints end-to-end through services and RLS; Celery tasks run eagerly | every PR |
| Security | pytest | `tests/security/` | RLS forced on all tables, cross-tenant matrix, authz matrix, CSRF on all non-GET routes, token replay/expiry, rate limits, upload abuse | every PR |
| Migrations | pytest + Alembic | `tests/integration/test_migrations.py` | upgrade → downgrade -1 → upgrade on fresh DB | every PR |
| Frontend unit | Vitest + Testing Library | `apps/web/tests/unit/` | Status mapping, formatters, upload helper, form schemas, key components | every PR |
| E2E | Playwright (+ axe) | `apps/web/tests/e2e/` | Real stack via `compose.dev.yml` with fake LLM + fake scanner + Mailpit | every PR to `main` (≈ 5 min) |
| AI eval | `evals/run_eval.py` | `apps/api/evals/` | Accuracy/recall/cost on synthetic set | manual workflow |
| Security scans | gitleaks, pip-audit, pnpm audit, Trivy, ZAP baseline | CI | Secrets, CVEs, web vulns | PR + weekly |
| Performance smoke | k6 (optional) or `locust` | `infra/scripts/` | Dashboard p95 with 300 clients seeded | before launch |

Coverage target: ≥ 80 % lines on `app/modules/*/service.py` and `app/core/`; don't chase coverage on routers/integrations.

## 2. Fixtures and data

- `conftest.py`: session-scoped containers; migrate once; each test in a transaction rolled back, **connected as `clientflow_app`** (so RLS applies).
  - Since T1.2: `postgres` (session-scoped PG 18 initialised with the real `infra/scripts/create_db_roles.sql`; yields superuser/owner/app URLs), `owner_engine`, `app_database` (points `DATABASE_URL` at the app role and resets the engine caches), `tenant_table` (throwaway RLS table), `scratch_database` (fresh database cloned from a pristine template, dropped after the test; used by migration tests). Shared helpers, `PostgresUrls` and `alembic_config()` live in `tests/support.py`. The settings fixture also resets the DB engine caches for every test.
  - Since T1.5 (the default for DB tests): `migrated_database` (one scratch database at `alembic upgrade head` per test session), `app_engine` (clientflow_app on it), **`db`** — per-test rollback: every `tenant_session`/`system_session` in the test and in app code it calls joins one outer transaction as `clientflow_app` (session blocks become savepoints), rolled back afterwards. Inside it `now()` is fixed at the test's start, nothing is visible to other connections, and **DEFERRABLE INITIALLY DEFERRED constraints are never checked** (no real COMMIT — test position swaps etc. with `migrated_app` or `SET CONSTRAINTS ALL IMMEDIATE`); code calling `get_engine()` directly is not covered. The same mechanism is `tests.support.rolled_back_sessions(engine)`. `superuser_db` (bypasses RLS) checks committed state. `migrated_app` points `DATABASE_URL` at the same database for tests that must commit (e.g. checking cascades with a superuser engine): those commit real rows, so **always use fresh ids (uuid4) and never assume empty tables**. `valkey` (session-scoped `valkey/valkey:9` with a password; yields the URL) and `valkey_client` (flushed per test, sets `VALKEY_URL`).
  - `alembic/helpers` is importable in tests as `helpers` (pytest `pythonpath`).
- `factories.py` (T1.5): `make_firm(**overrides)`, `make_user()`, `make_membership(firm, user, role)`, `make_staff(firm, role)`, `make_staff_session(firm, user, **overrides)` (returns the token hash), `make_audit_event(firm)`, `new_token_hash()`; ids in, ids out, through the real session helpers (RLS applies). Later: `make_client(firm)`, `make_request(client, items=…)`, `make_upload(item, status=…)`.
- `tests/security/test_rls_enforced.py`: schema-wide guard on `alembic upgrade head` — every `firm_id` table (allow-list `sessions`, `auth_tokens`) plus `firms` has RLS enabled + forced and exactly the helper's `tenant_isolation` policy; only `clientflow_definer` bypasses RLS and it cannot log in, create objects or own relations; every SECURITY DEFINER function is definer-owned, pins `search_path` and has no PUBLIC EXECUTE; the app cannot CREATE/TEMP; `public` is the only user schema and every view is `security_invoker`. A negative test proves the guard catches a table without (forced) RLS.
- Helper clients: `staff_client(user)` (logged-in + MFA + CSRF), `portal_client(request)`.
- Time control: `freezegun` for reminders/recurrence/retention.
- EICAR string for scanner tests (fake scanner flags it; one CI job runs real clamd).

## 3. Must-have test cases by phase

| Phase | Tests |
|---|---|
| P1 Foundation | health/readiness; RFC 9457 error shape; request-id propagation; `tenant_session` sets setting; **schema test: every `firm_id` table has RLS enabled+forced** |
| P2 Auth | signup no-enumeration; verify token single-use/expiry; login lockout; MFA enrol/verify/recovery; MFA required on S routes; session idle/absolute expiry; logout revokes; reset revokes all; invite flow; CSRF required |
| P3 Core | client CRUD + uniqueness; template CRUD; request create from template copies items; status machine transitions (table-driven); plan limit 402; **cross-tenant 404 for every resource** |
| P4 Portal/uploads | link → POST exchange only; GET doesn't create session; portal scope (other request 404); presign validation (type/size/item state); complete with wrong size → deleted; scan clean → received; EICAR → infected + deleted; download only clean + audited; expire_pending |
| P5 Jobs | reminder due calc; quiet hours; max reminders; stop on complete; manual nudge 1/h; recurrence idempotent (run twice → 1 request); email idempotency key; rejections combined, retries identical, the live link reused; demo emails suppressed; notifications created |
| P6 AI | checks table-driven (type/period/name/legible combos → decision); invalid JSON → retry → needs_review; quota error → graceful; injection fixture with fake provider returning injected text still validated by enum; demo AI cap |
| P7 Reports/billing/demo | CSV columns; HTML report renders; audit entries for listed actions; Paddle webhook signature (valid/invalid), idempotent replay, plan update; demo start caps (per IP, global); demo cleanup deletes firm + objects |
| P8 Deploy | Smoke test script against staging/prod; ZAP baseline; backup + restore drill |

## 4. E2E scenarios (Playwright)

1. **staff-onboarding:** signup → open Mailpit → verify → login → MFA enrol (TOTP generated in test with the secret) → recovery codes → dashboard → settings → invite a colleague → the colleague accepts in a second browser context and signs in → the owner sees the member → sign out. Email links must point at the E2E base URL (`APP_BASE_URL`).
2. **request-loop:** create client → request from *UK MTD quarterly* → send → read portal link from Mailpit → portal upload PDF → "Looks good" → staff accepts all → request complete → the client is told → the series is stopped. The report CSV joins with T7.1.
3. **reject-loop:** staff rejects with note → client email in Mailpit → client re-uploads → accepted. Takes 6 to 8 minutes: rejections are collected for 5 minutes before the email goes out (D-43).
   **portal-upload** (the link is read from Mailpit): staff open the preview and send → the client opens the link on a 360 px screen, uploads a PDF and a PNG ("Looks good" after the real worker's scan) and says they don't have the other document → staff see the bell, preview, download and review → "All done" in the portal.
4. **mismatch-warning:** fake LLM returns wrong_type for filename `*-wrongtype.pdf` → portal warning visible → the client replaces the file → "Looks good"; a second wrong file → first in the review queue → "Check again" → rejected and accepted from the keyboard.
5. **demo:** landing → "Try the demo" → dashboard with seeded data → "Open as client" → portal preview banner → Outbox shows suppressed email.
6. **a11y:** axe on landing, login, dashboard, request detail, portal (no serious/critical violations).

## 5. Acceptance criteria (major features)

| Feature | Accepted when |
|---|---|
| Auth | E2E 1 passes; all P2 tests green; MFA cannot be bypassed on any S route (authz matrix) |
| Tenant isolation | Cross-tenant matrix covers every `S`/`O` route with a foreign id in the path → 404 like a missing id, and every id in a body or query (listed from OpenAPI); RLS schema test green |
| Request loop | E2E 2 and 3 pass; request status derived correctly in all table-driven cases |
| Uploads | Only clean files downloadable; oversize and wrong-type files deleted; EICAR blocked (real clamd job) |
| Reminders | Simulated 30-day timeline (freezegun) sends exactly the expected reminders, none in quiet hours, none after completion |
| Recurrence | Quarterly series over 1 year produces exactly 4 requests, each once |
| AI | Eval report meets targets in `ai-validation.md`; portal warning appears ≤ 10 s locally with fake provider |
| Demo | E2E 5 passes; caps enforced; expired demo firms removed within 30 min of expiry |
| Billing | Sandbox checkout completes; webhook updates plan; replayed webhook is a no-op |
| Ops | Fresh VM → deployed via workflow; restore drill restores yesterday's backup into a scratch DB and row counts match |

## 6. Commands

```bash
make test            # backend unit + integration + security
make test-web        # vitest
make e2e             # playwright against the running local stack (make dev first)
make check           # lint + typecheck + test + test-web (run before every PR)
uv run --env-file .env python -m evals.run_eval --provider gemini   # manual AI eval, from apps/api (ai-validation.md §6)
```

Local E2E needs `FIELD_ENCRYPTION_KEY` in `apps/api/.env` (`make dev-key`) and the browser's system libraries (`pnpm exec playwright install --with-deps chromium`, which needs sudo). Without sudo, run them in the `mcr.microsoft.com/playwright` image: on the `clientflow_default` network with `MAILPIT_URL=http://mailpit:8025` and `E2E_HOST_RULES="MAP localhost:3000 web:3000, MAP storage.localhost:9000 storage:9000"` (the app keeps its public names), or with `--network host`. Sign-up is limited to 5 an hour per address and every journey signs up once, so one stack takes five journeys an hour; the sixth stops at "Check your email".

Timing checks against seeded data carry `@pytest.mark.slow` (the dashboard p95 with 300 clients, NFR-04). They run with `make test`/`make check` and in CI; the limit has wide margin (78 ms measured against 300 ms). Skip them locally with `uv run pytest -m "not slow"`.
