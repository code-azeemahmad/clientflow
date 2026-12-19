# ClientFlow — Implementation Plan

Step-by-step instructions per task. Task IDs match `project-management/tasks.md`. **Do one task at a time, in order, unless a task says it can run in parallel.** Each task ends with: tests written and passing, `make check` green, docs updated, tracking files updated.

Legend: 📁 files · ✅ done when.

---

## P0 — Setup

**T0.1 Monorepo skeleton**
1. Create the tree in `folder-structure.md` (empty dirs with `.gitkeep` only where needed).
2. Add `.gitignore` (Python, Node, `.env*` except `.env.example`, `.next`, `coverage`, `evals/dataset/private`), `.editorconfig`, `Makefile` with targets: `dev, down, migrate, seed-dev, psql, test, test-web, e2e, lint, typecheck, check, openapi`.
3. Make the Claude Code hooks executable: `chmod +x .claude/hooks/*.sh` (they need `jq`).
📁 root files · ✅ `make help` lists targets.

**T0.2 Backend skeleton**
1. `apps/api`: `uv init`; deps per `tech-stack.md`; `app/main.py` with `create_app()` and `GET /api/v1/healthz`.
2. `pyproject.toml`: ruff (line 100, rules from `coding-standards.md`), mypy strict on `app/`, pytest config (`-q --strict-markers`).
3. `Dockerfile` (multi-stage, `python:3.14-slim`, uv sync --frozen, non-root user, `PYTHONDONTWRITEBYTECODE=1`).
✅ `uv run pytest` passes one health test; image builds.

**T0.3 Frontend skeleton**
1. `pnpm create next-app apps/web` (TypeScript, App Router, `src/`, Tailwind v4, ESLint). Strict TS.
2. Add Prettier (+ tailwind plugin), Vitest + Testing Library, Playwright (install browsers in CI only).
3. Confirm the Next 16 route-guard file name (`proxy.ts` vs `middleware.ts`) in the Next.js docs; record result in `decisions.md` "verify" table.
4. `next.config.ts`: `output: "standalone"`; security headers placeholder.
✅ `pnpm build` and `pnpm test` pass.

**T0.4 Local compose**
1. `infra/compose/compose.dev.yml`: `postgres:18`, `valkey/valkey:9`, `axllent/mailpit`, `api` (reload, mounted), `web` (dev), healthchecks.
2. `infra/scripts/create_db_roles.sql` run by Postgres init (`clientflow_owner`, `clientflow_app NOBYPASSRLS`); plus `create_db_roles.dev.sql` (dev compose only) for the read-only MCP role in `.claude/mcp/README.md`.
✅ `make dev` → web on 3000, api on 8000, mailpit on 8025.

**T0.5 pre-commit** — hooks: ruff, ruff-format, mypy (api), prettier, eslint, gitleaks, end-of-file-fixer. ✅ `pre-commit run -a` clean.

**T0.6 CI (`.github/workflows/ci.yml`)** — jobs `api` (uv, ruff, mypy, pytest with services via testcontainers), `web` (pnpm, eslint, tsc, vitest, build), `security` (gitleaks, pip-audit, pnpm audit). Cache uv/pnpm. ✅ green on `main`.

**T0.7 Cloud accounts (start now, in parallel)** — follow `deployment.md` §4 steps 1–3: domain → Cloudflare; Oracle account + A1 VM 2 OCPU/12 GB (retry if capacity error); SSH works. Create R2 + Resend + Gemini + Paddle sandbox + Sentry accounts (no config yet). ✅ `ssh deploy@VM` works; domain on Cloudflare.

---

## P1 — Backend foundation

**T1.1 Settings** — `app/core/config.py` (pydantic-settings, all vars from `deployment.md` §3, `APP_ENV` switch); `.env.example` documents every var. ✅ startup fails fast on missing required vars in production.

**T1.2 Database layer + Alembic**
1. `core/db.py`: engine (psycopg, pool_pre_ping), session factory (`get_sessionmaker()`), `tenant_session(firm_id)` context manager → `BEGIN; set_config('app.current_firm', firm_id, true)` (re-applied by an `after_begin` event); `system_session()` for definer functions only.
2. SQLAlchemy `MetaData(naming_convention=…)`; Alembic `env.py` uses `MIGRATIONS_DATABASE_URL`; `file_template` per coding standards.
3. `alembic/helpers/rls.py::enable_rls(table, column="firm_id")`; `helpers/functions.py` to create/drop definer functions.
✅ empty migration up/down works.

**T1.3 Errors + logging** — `core/errors.py` (domain exceptions, RFC 9457 handler, custom 422 formatter); `core/logging.py` (structlog JSON, request-id middleware honouring `X-Request-ID`, scrub processor). ✅ tests assert error shape and request_id in body + header.

**T1.4 Migration 0001** — tables `users, firms, memberships, sessions, auth_tokens, mfa_recovery_codes, webhook_events, audit_events` exactly as `database.md`; RLS on `firms`, `memberships`, `audit_events`; grants; functions `resolve_session`, `memberships_for_user`. ✅ upgrade/downgrade/upgrade passes.

**T1.5 Test harness** — `tests/conftest.py`: testcontainers PG18 + Valkey (session scope), run migrations as owner, connect tests as `clientflow_app`, per-test transaction rollback; `factories.py`; `tests/security/test_rls_enforced.py` (query `pg_class.relrowsecurity/relforcerowsecurity` for every table with `firm_id`, minus allow-list). ✅ green.

**T1.6 Ops endpoints** — `/readyz` (DB + Valkey), `/metrics` via `prometheus_client` (request latency histogram, error counter); Nginx will block `/metrics` publicly later. ✅ tests.

**T1.7 Rate limit + cache** — `core/ratelimit.py` (Valkey sorted-set sliding window; FastAPI dependency `rate_limit("login", "10/15m", key=…)`; returns 429 + Retry-After); `core/cache.py` (`get_or_set(key, ttl, fn)`, JSON). ✅ unit + integration tests.

**T1.8 Audit service** — `modules/audit/service.py::record(db, firm_id, actor, action, entity, metadata, request_meta)`; action names as constants. ✅ test inserts and app role cannot UPDATE/DELETE.

**T1.9 Contract pipeline** — `scripts/export_openapi.py` writes `contracts/openapi.json` (sorted keys); `apps/web/openapi-config.mjs` (D-29) for `@rtk-query/codegen-openapi` (output `src/lib/api/generated.ts`, `baseApi` import, hooks on, tag types); `make openapi` runs both; CI job fails if `git diff --exit-code contracts apps/web/src/lib/api/generated.ts`. `src/lib/api/baseApi.ts`: `fetchBaseQuery({ baseUrl: "" (contract paths include /api/v1, D-29), credentials: "same-origin", prepareHeaders: add X-CSRF-Token from cookie })`. `src/store/index.ts` with the API middleware. ✅ drift check proven by a deliberate failing commit.

---

## P2 — Auth & firm

**T2.1 Security primitives** — `core/security.py`: `hash_password/verify_password` (argon2id), `new_token() -> (raw, sha256)`, TOTP helpers (pyotp), QR as SVG data URI (`segno`), Fernet encrypt/decrypt; common-password list check. ✅ unit tests.

**T2.2 Celery + system emails** — `workers/celery_app.py` (queues `default, emails, ai`; JSON serializer; `task_acks_late` for ai; beat schedule dict, initially empty); `integrations/email/` base + `smtp.py` (Mailpit) + `resend.py` + Jinja templates `verify_email`, `reset_password`, `member_invite`; task `emails.send_auth_email(kind, to, context)` (auth emails are not stored in the outbox because they carry tokens). Add `worker` + `beat` to compose.dev. ✅ email arrives in Mailpit in a test using eager mode + a real compose check.

**T2.3 Signup + verify** — `POST /auth/signup` (creates user, firm (slug), owner membership, copies seed templates later in P3, trial plan, verify token), `POST /auth/verify-email`. No enumeration. Rate limits. Audit. ✅ tests.

**T2.4 Login/sessions/CSRF** — `POST /auth/login` (lockout, generic 401), session row + `cf_session`; `core/csrf.py` (`GET /auth/csrf`, double-submit check dependency on all non-GET); `core/deps.py::current_staff(require_mfa=True)`, `require_owner`; `POST /auth/logout`; `GET /auth/me`; idle/absolute expiry; `last_seen_at` update at most once per minute. ✅ tests incl. expiry with freezegun.

**T2.5 MFA** — enroll (secret encrypted, returns otpauth + QR SVG), verify (first time: generate 10 recovery codes; rotate session token; set `mfa_verified`), recover. Gate: every S route requires mfa_verified (demo users exempt later). ✅ tests + authz matrix scaffold (`tests/security/test_authz_matrix.py` iterates `app.routes` with expected auth class from a table).

**T2.6 Password reset + invites + firm settings** — forgot/reset (revoke all sessions); `GET/PATCH /firm`; members list; invites (seat limit via `plans.py`); accept invite; remove member (last owner 409). Audit everything. ✅ tests.

**T2.7 Web auth + shell** — pages in `(auth)`; react-hook-form + zod; MFA page shows QR + code input + recovery codes once (download/copy); `proxy.ts` guard; `(staff)/layout.tsx` shell (sidebar, top bar, user menu, notifications bell placeholder); `/settings` (firm tab, members tab). ✅ Playwright *staff-onboarding* (reads Mailpit API `http://localhost:8025/api/v1/messages`).

---

## P3 — Core domain

**T3.1 Migration 0005** — `clients, checklist_templates, template_items, request_series, document_requests, request_items, notifications` + RLS + indexes + composite tenant FKs (D-31); functions `due_recurrences`. ✅ migration tests + RLS schema test still green.

**T3.2 Seeds** — `seed/doc_types.json`, `seed/system_templates.json`; `firms/service.py::provision_firm()` copies templates (called from signup); `GET /doc-types`. ✅ new firm has 3 templates.

**T3.3 Clients** — service + router per `api.md` (search uses `ILIKE` + trigram index, cursor on `(display_name, id)`); archive with optional cancel. ✅ CRUD, uniqueness, pagination tests.

**T3.4 Templates** — CRUD with full-replace PUT of items in one transaction; validate doc types. ✅ tests.

**T3.5 Requests** — create (from template copies items; ad hoc items; reminder overrides; `send_now` arrives with send in P4, `recurrence` with T5.4: owner 2026-12-15), list with filters + `overdue` derived, detail, patch, cancel; `plans.py` active-client limit → 402 at create (re-checked at send); status machine in `requests/status.py` with `recompute_status()`. ✅ table-driven transition tests.

**T3.6 Items** — add, patch (review: accept/reject-note-required/not_applicable/missing/reorder with deferrable unique), delete (409 if accepted uploads — uploads arrive in P4, keep the check behind a function). Recompute request status after each change; audit. ✅ tests.

**T3.7 Dashboard** — `GET /dashboard/summary` single aggregate SQL; cache 30 s per firm in Valkey; invalidate on request/item writes. ✅ tests + p95 check with 300 seeded clients (simple timing test, marked `slow`).

**T3.8 Web** — `/dashboard`, `/clients`, `/clients/[id]`, `/templates`, `/templates/[id]`, `/requests/new` (stepper), `/requests/[id]` (items, review buttons; uploads area placeholder). RTK Query tags for invalidation (`Request`, `Client`, `Template`, `Dashboard`). ✅ Vitest for status mapping; manual walkthrough.

**T3.9 Cross-tenant matrix** — `tests/security/test_cross_tenant.py`: two firms; for every S route with an id param, firm B's session on firm A's id → 404. ✅ green (extend in every later phase).

---

## P4 — Portal & uploads

**T4.1 Migration 0003** — `portal_links, portal_sessions, uploads` + RLS + functions `resolve_portal_token`, `resolve_portal_session`, `stale_pending_uploads`. ✅

**T4.2 Storage adapter** — `integrations/storage/base.py` (`presign_put(key, content_type, size, expires)`, `head(key)`, `presign_get(key, filename, expires)`, `delete(key)`, `stream(key)`, `delete_prefix(prefix)`), `s3compat.py` (boto3, `region_name="auto"`, `endpoint_url`), `fake.py`. Create dev R2 bucket + CORS (`infra/r2/cors.json`). **Experiment:** does R2 reject a PUT whose body size differs from a signed `ContentLength`? Record in `decisions.md`. ✅ tests with moto + manual R2 check.

**T4.3 Links** — `POST /requests/{id}/send` (status → sent, create portal link, `sent_at`; email queued in P5 — for now log URL in dev and show "Copy link" in UI); `POST /requests/{id}/portal-link` (rotate); `POST /requests/{id}/preview-portal`. ✅ tests (token hashed; old link revoked).

**T4.4 Portal session** — `POST /portal/session` (rate limit, generic 404), `current_portal` dependency (sliding expiry), `GET /portal/request`, `POST /portal/logout`; landing page sends `Referrer-Policy: no-referrer`. ✅ tests incl. "GET /p/{token} never creates a session".

**T4.5 Upload API** — `POST /portal/uploads` (scope, item open, allow-list, size ≤ plan/demo limit, storage quota, presign 5 min), `POST /portal/uploads/{id}/complete` (HEAD verify size/type → else delete + `rejected_type`; status `scanning`; increment `firms.storage_bytes_used`; enqueue scan), `DELETE /portal/uploads/{id}`. ✅ tests incl. oversize via fake storage returning larger size.

**T4.6 Scanning** — `integrations/scanner/clamav.py` (TCP `zINSTREAM\0`, 8 KB chunks with 4-byte length prefix, terminator, parse `OK`/`FOUND`), `fake.py` (EICAR detection); `infra/clamav/clamd.conf` (`StreamMaxLength 30M`); task `uploads.scan` per `architecture.md` §7 (magic bytes via `filetype`, pypdf encryption/page count); `uploads.expire_pending` beat hourly; compose `clamav` service (profile `scan` locally). ✅ unit tests + CI job with real clamd scanning EICAR.

**T4.7 Staff file actions** — download-url (clean only, 60 s, attachment, audit), move, delete (object + row `deleted`, storage counter decrement). ✅ tests.

**T4.8 Notifications** — service `notify(firm_id, kind, title, link, user_id=None)`; API list/read with `X-Unread-Count`; create on upload received, infected, N/A proposed, request complete. ✅ tests.

**T4.9 Web** — portal `p/[token]` (button → POST → redirect `/p/request`), `/p/request` (cards, `lib/upload.ts` XHR PUT with progress, polling every 5 s while checking, N/A dialog, all-done state); staff request detail: uploads list with state, preview (PDF in its own tab from a presigned inline URL, images in an `<img>` dialog: D-39), accept/reject dialog; bell with unread polling 30 s. ✅ Playwright portal upload (fake scanner) locally.

---

## P5 — Email, reminders, recurrence

**T5.1 Outbox** — migration 0004 `email_messages`; `outbox/service.py::enqueue(kind, firm_id, to, template, context, idem_key)` (never store raw tokens: the portal URL is rebuilt at send time from a fresh link token **or** the send task creates the link — choose: send task mints link for request emails); `emails.send(message_id)` task (retry 5× exponential; demo firm → `suppressed`); Resend adapter sets `Reply-To`, From name per FR-EML-02, `List-Unsubscribe` on reminders. ✅ tests.

**T5.2 Request emails** — initial (on send), item_rejected (on reject), request_complete (on complete). Jinja templates HTML+text per `design.md` §9. ✅ Mailpit snapshot tests (assert subject + link present).

**T5.3 Reminder engine** — `reminders/service.py::next_reminder_at(request, now, firm_tz)` pure function (interval, due-date send, overdue interval, quiet hours Mon–Fri 09–17 firm tz, max count); set on send and after each reminder; `due_reminder_requests` function; tasks `scan_due` (beat 5 min) and `send_one` (`SELECT … FOR UPDATE`, re-check, idempotency key `reminder:{rid}:{n}`); manual nudge endpoint (1/h). ✅ 30-day freezegun timeline test; stop-on-complete test.

**T5.4 Recurrence** — on create with `recurrence`, create `request_series` + first request; `recurrence.generate_due` (hourly) creates next request `lead_days` before `next_period_start` (the day after the period it asks for: D-45), copies items from template (or previous request), sends it, advances `next_period_start`; unique `(series_id, period_start)` makes it idempotent. ✅ 1-year quarterly test → exactly 4.

**T5.5 Outbox UI** — `GET /outbox`, `GET /outbox/{id}/preview` (render template with context; portal link replaced by "Open as client" button); `/outbox` page with sandboxed iframe preview. ✅ tests.

**T5.6 Web reminders** — reminder settings step in wizard + edit panel on request detail; email timeline (from `emails` in request detail); "Send reminder now" button. ✅ Playwright *request-loop* + *reject-loop*.

---

## P6 — AI validation

**T6.1 Migration 0013** — `classifications` + RLS. ✅

**T6.2 Adapters** — `integrations/llm/base.py` (`validate(file_bytes, mime, expected, period, names) -> ValidatorResult(output, tokens, latency_ms, model)`), `fake.py` (deterministic by filename suffix: `-wrongtype`, `-wrongperiod`, `-blurry`, `-inject`), `gemini.py` (google-genai, inline bytes, `response_mime_type="application/json"` + `response_schema`, temperature 0; **verify current param names and model id**), optional `anthropic.py`. ✅ adapter contract tests (fake) + one manual live call script.

**T6.3 Pipeline** — `classification/prompt.py` (PROMPT_VERSION), `checks.py` (pure decision function, table-driven tests), `service.py::validate_upload()`, task `classification.validate` (queue `ai`, `rate_limit=AI_RATE_LIMIT`, retries on 429/5xx with backoff; demo cap). Enqueued after clean scan when `firm.ai_enabled`. ✅ tests incl. invalid JSON → retry → `needs_review`; quota error → `error` gracefully.

**T6.4 API** — include latest classification in request detail and portal (`warning` text per reason code); `GET /review-queue`; `POST /uploads/{id}/revalidate`; notifications on mismatch. ✅ tests.

**T6.5 Web** — AI chips (Verified / Check this / Unreadable / Needs review) with reasons tooltip; `/review` split view with keyboard shortcuts; portal warning + "Replace file". ✅ Playwright *mismatch-warning*.

**T6.6 Eval** — `scripts/make_synthetic_docs.py` (reportlab; fictitious names/banks; watermark "SAMPLE"; variants incl. blurry PNG, encrypted PDF, injection text); `evals/labels.jsonl`; `run_eval.py` (metrics in `ai-validation.md`, markdown report); run on Gemini; record results in README + `progress.md`. ✅ targets met or prompt iterated (bump version).

---

## P7 — Reports, audit, billing, retention, demo

**T7.1 Reports** — `GET /requests/{id}/report?format=csv|html` (columns per FR-REP-01; HTML print stylesheet). ✅ tests.

**T7.2 Audit page** — `GET /audit-events` (owner, filters, cursor); verify every action in `security.md` §1 is recorded (test lists expected actions per flow); `/audit` page. ✅

**T7.3 Billing (Paddle sandbox)** — migration `subscriptions` + `resolve_subscription`; `plans.py` enforcement points (clients, invites, storage); `integrations/billing/paddle.py` (verify signature — **confirm header and HMAC format in Paddle docs**); `POST /webhooks/paddle` → store in `webhook_events` (unique) → task processes → update subscription + `firms.plan_code`; `GET /billing/subscription`, `POST /billing/checkout` (custom_data.firm_id — confirm), `POST /billing/portal`; `/billing` page with Paddle.js overlay, usage meters, sandbox banner; CSP updated. ✅ signature valid/invalid, replay no-op, plan change tests; manual sandbox purchase.

**T7.4 Retention** — set `purge_after` on complete/cancel (`retention_months`); `retention.purge` daily: delete the request's folder (`delete_prefix`), mark uploads `deleted`, audit `document.purged`. ✅ freezegun test.

**T7.5 Demo mode** — `seed/demo_dataset.json` (8 clients, 4 requests: draft, sent with missing items, in progress with a mismatch, complete) + `seed_assets/demo/*` (synthetic); `demo/service.py::start_demo(ip)` (caps via Valkey + DB count; create firm `is_demo`, user `is_demo`, session with `mfa_verified=true`; copy seed assets into the firm prefix as `clean` uploads with stored classifications); `POST /demo/start`; demo restrictions (no email send → suppressed, no invites, no password/email change, 5 MB uploads, 20 uploads, 10 AI); `demo.cleanup_expired` (every 30 min: `delete_prefix`, delete firm cascade); banners (demo, synthetic data, preview). ✅ tests + Playwright *demo*.

**T7.6 Landing + security page** — `(marketing)/page.tsx` (hero, "Try the demo", how it works, architecture image, tech badges, eval numbers, GitHub link), `/security` (controls summary from `security.md`). ✅ Lighthouse ≥ 90 performance/accessibility on landing.

---

## P8 — Deploy & polish

**T8.1 Production images + compose** — finalise Dockerfiles (web: standalone, `node:24`/current LTS alpine, non-root; api: slim, non-root, healthcheck); `compose.prod.yml` per `deployment.md` §5 with `mem_limit`s; `infra/nginx/conf.d/clientflow.conf` (443 with origin cert, `/api/` → api, `/` → web, `/grafana/` → grafana with basic auth, deny `/api/v1/metrics`, `client_max_body_size 1m`, headers per `security.md` §5, `real_ip_header CF-Connecting-IP` with Cloudflare ranges). ✅ `docker compose -f compose.prod.yml config` valid; local prod-mode run works.

**T8.2 Provision + external services** — `provision_vm.sh`; Cloudflare DNS/SSL/WAF/rate rules; R2 prod buckets/tokens/CORS/lifecycle; Resend domain SPF/DKIM/DMARC; Paddle webhook URL; Sentry DSNs; `.env` on VM. ✅ checklist in `deployment.md` §4 complete.

**T8.3 Pipelines + first deploy** — images job on `ubuntu-24.04-arm` (verify availability) → GHCR; `deploy.yml` (manual, environment approval) per `deployment.md` §6 with smoke test; first deploy. ✅ public URL serves app; demo works in production.

**T8.4 Backups** — `backup_db.sh` + cron + heartbeat metric; `restore_db.sh`, `restore_drill.sh`; run a drill and record it in `progress.md`. ✅

**T8.5 Monitoring** — Prometheus config, exporters, Grafana provisioning (datasource + 5 dashboards + alert rules + email contact point), Sentry on web/api/workers, UptimeRobot monitors, beat heartbeat (Sentry cron). ✅ alert test fired once.

**T8.6 Security pass** — complete `security.md` §11; ZAP baseline (fix Highs); securityheaders check; Trivy clean; verify ufw + Cloudflare-only ingress. ✅ checklist ticked.

**T8.7 Runbooks** — `docs/runbooks/{deploy,rollback,restore,incident,key-rotation}.md` referencing scripts. ✅

**T8.8 Performance smoke** — seed 300 clients/1,000 requests in a scratch firm; measure dashboard/list p95 (< 300 ms); fix with indexes if needed. ✅ numbers in `progress.md`.

**T8.9 Portfolio polish** — README final (demo link, GIF/video, architecture diagram, key decisions, eval table, test/CI badges, "what I'd do for production"); tag `v1.0.0`; changelog. ✅ a friend can try the demo in < 2 min without help.

**T8.10 Live R2 check** — after T8.2 and before T8.3: run `apps/api/scripts/r2_content_length_check.py` against `clientflow-dev` with the owner's credentials. ✅ result recorded in `decisions.md` ("Items to verify") and `progress.md`.
