# ClientFlow — Architecture

> Read this before adding any module, endpoint, task or service. **Do not introduce new services, layers or frameworks without an entry in `decisions.md`.**

## 1. Style: a modular monolith on one VM

- **One FastAPI app** (`apps/api`) = REST API + Celery workers from the same Python package.
- **One Next.js app** (`apps/web`) = staff dashboard, client portal, marketing pages.
- **Everything runs in Docker Compose** on one Oracle Cloud Always Free Arm VM, behind Nginx and Cloudflare.
- **Same origin:** Nginx serves `/` → Next.js and `/api/` → FastAPI on one domain, so cookies are first-party and no CORS is needed for the app.

## 2. System diagram

```text
                    ┌──────────────── Cloudflare Free (DNS, proxy, TLS, WAF) ────────────────┐
 Staff browser ───► │  https://app.clientflow.example                                         │
 Client phone  ───► │                                                                         │
                    └──────────────────────────────┬──────────────────────────────────────────┘
                                                   │ HTTPS, "Full (strict)", Cloudflare Origin CA cert
┌──────────── Oracle Cloud Always Free VM (Arm A1, 2 OCPU / 12 GB, Ubuntu, Docker Compose) ──────────────┐
│ nginx ──┬── /api/*  ───► api      (FastAPI + uvicorn, 2 workers)  ──┐                                  │
│         ├── /*      ───► web      (Next.js 16 standalone)           │                                  │
│         └── /grafana/ ─► grafana  (behind Cloudflare Access / basic auth)                             │
│                                                                     │ SQL as clientflow_app (RLS)      │
│ worker   (Celery: queues default, emails)  ─────────────────────────┼──► postgres 18 ◄── backup cron   │
│ worker-ai (Celery: queue ai, concurrency 2) ────────────────────────┤                     │            │
│ beat     (Celery beat, exactly one) ────────────────────────────────┼──► valkey 9 (broker, rate limit, │
│ clamav   (clamd, port 3310, internal only) ◄── worker scans         │                    cache)      │
│ prometheus ◄── scrapes api /metrics, node-exporter, postgres-exporter, celery metrics                   │
│ grafana   ── dashboards + alerts (email)                                                             │
└───────┬─────────────────────────────┬──────────────────────────┬─────────────────────┬───────────────┘
        │ presign/HEAD/GET/DELETE     │ send email               │ validate document   │ age-encrypted dump
        ▼                             ▼                          ▼                     ▼
 Cloudflare R2 bucket          Resend (free)             Google Gemini API      R2 bucket `clientflow-backups`
 `clientflow-docs` (private)   Mailpit locally           (free tier, synthetic  
        ▲                                                docs only)             Paddle Sandbox ──webhooks──► /api
        └── browser PUTs files directly (presigned URL)                          Sentry, UptimeRobot (external)
```

## 3. Components and responsibilities

| Component | Responsibility | Talks to |
|---|---|---|
| `nginx` | TLS termination (origin cert), routing, gzip, security headers, request size cap 1 MB on `/api` | web, api, grafana |
| `web` (Next.js) | UI. Server Components render shells; client components fetch via RTK Query against `/api/v1` | api (browser: same origin; server: `http://api:8000` on Docker network) |
| `api` (FastAPI) | Auth, business rules, presigning, webhooks, metrics | postgres, valkey, R2, Celery (enqueue) |
| `worker` | Emails, reminders, recurrence, scan, retention, demo cleanup, exports | postgres, valkey, R2, clamav, Resend |
| `worker-ai` | AI validation (separate queue so slow LLM calls never block emails) | postgres, R2, Gemini |
| `beat` | Periodic triggers only; **never** holds state | valkey |
| `postgres` | System of record; RLS tenancy | — |
| `valkey` | Celery broker (no result backend), rate-limit counters, short-TTL caches | — |
| `clamav` | Malware scanning via clamd `INSTREAM` | — |
| `prometheus` / `grafana` / exporters | Metrics, dashboards, alerting | — |

## 4. Backend architecture (`apps/api`)

Layering inside each domain module (`app/modules/<name>/`):

```text
router.py   HTTP only: parse, call service, map result → schema. No ORM, no business rules.
schemas.py  Pydantic v2 request/response models (extra="forbid", length caps, enums).
service.py  Business rules + transactions. Never imports FastAPI. Called by routers AND Celery tasks.
models.py   SQLAlchemy 2.x ORM models.
```

Cross-cutting (`app/core/`): `config.py` (pydantic-settings), `db.py` (engine + `tenant_session(firm_id)`), `security.py` (argon2id, token hashing, TOTP, field encryption), `deps.py` (`rate_limit`, `client_ip`; later `current_staff`, `require_owner`, `current_portal`), `errors.py` (RFC 9457), `csrf.py`, `ratelimit.py` (Valkey sliding window, no FastAPI; fails closed unless `fail_open`), `cache.py` (`get_or_set(..., firm_id=)` JSON cache ≤ 1 h, fails open; never caches access decisions), `valkey.py`, `logging.py` (structlog), `plans.py`, `metrics.py`.

External systems sit behind adapters in `app/integrations/` with a `base.py` Protocol, a real implementation and a `fake.py` used by tests:

| Adapter | Real | Fake / local |
|---|---|---|
| `StorageClient` | `s3compat.py` (boto3 → Cloudflare R2) | `fake.py` (in-memory, one process) / moto in tests and, as a server, in the local stack |
| `MalwareScanner` | `clamav.py` (clamd INSTREAM over TCP) | `fake.py` (EICAR-aware) |
| `EmailSender` | `resend.py` | `smtp.py` → Mailpit locally; demo firms send nothing (rows stored `suppressed`) |
| `DocumentValidator` (LLM) | `gemini.py` (default), `anthropic.py` (optional) | `fake.py` (deterministic by filename) |
| `BillingProvider` | `paddle.py` (sandbox) | `fake.py` |

**Data access:** synchronous SQLAlchemy 2.x on psycopg 3 for both API (`def` endpoints run in FastAPI's threadpool) and Celery. One data layer, no async/sync duplication.

### Request lifecycle

```text
nginx → RequestIdMiddleware (X-Request-ID) → CSRF check (non-GET) → rate limit
 → auth dependency (staff session | portal session) → tenant_session(firm_id)
     BEGIN; SELECT set_config('app.current_firm', :firm_id, true);   -- transaction-local
 → router → service → COMMIT → response (errors mapped to RFC 9457 by one handler)
```

## 5. Multi-tenancy

- Pool model: one schema, `firm_id` on every tenant table, **RLS enabled and forced** with policy `firm_id = NULLIF(current_setting('app.current_firm', true), '')::uuid`. A missing setting yields NULL → no rows (fails closed).
- App and workers connect as `clientflow_app` (not owner, `NOBYPASSRLS`). Alembic runs as `clientflow_owner`.
- Services also filter by `firm_id` explicitly (defence in depth).
- Pre-tenant lookups (portal token → firm, webhook → firm, reminder scan across firms, demo cleanup) use narrow `SECURITY DEFINER` functions that return ids only, owned by the NOLOGIN `clientflow_definer` role (BYPASSRLS, D-27) and called through `system_session()`. Full list in `database.md`.
- A schema test fails CI if any table with `firm_id` lacks forced RLS.

## 6. Authentication flows

```text
STAFF                                              CLIENT (no account)
POST /auth/login (argon2id)                        Email: https://app…/p/{token}  (256-bit; only SHA-256 stored)
 └► sessions row (token hashed), mfa_verified=false  └► landing page (Referrer-Policy: no-referrer) + button
POST /auth/mfa/verify (TOTP) → mfa_verified=true        └► POST /portal/session {token} → resolve_portal_token()
Cookie cf_session: HttpOnly, Secure, SameSite=Lax         └► portal_sessions row; cookie cf_portal (2 h sliding)
Roles: owner | staff; demo users skip MFA              Scope: one firm + client + request; upload / N/A only
CSRF: SameSite=Lax + X-CSRF-Token header must equal cf_csrf cookie on every non-GET
```

## 7. Upload → scan → validate → review flow

```text
1 Portal  POST /portal/uploads {item_id, filename, content_type, size_bytes}
          API checks: session scope, item open, type allowed, size ≤ limit, plan storage, demo quota
          INSERT uploads(status='pending_upload', key='firms/{fid}/req/{rid}/{uuid}')
          ◄ presigned PUT to the staging key {key}.incoming (expires 5 min; Content-Type and
            Content-Length signed) — never to the final key (D-36)
2 Browser PUT file directly to R2 (XHR progress bar)
3 Portal  POST /portal/uploads/{id}/complete (once: only from pending_upload)
          API: HeadObject(staging) → size/type must match declared; else delete + status='rejected_type'
          copy staging → final key pinned to the checked ETag (a re-PUT since the HEAD → refused),
          delete staging; status='scanning'; enqueue uploads.scan(id)
4 worker  uploads.scan: stream object → clamd INSTREAM
            the object is streamed once: to clamd and into a spooled copy for the checks below
            OK    → magic-byte check (bytes must be the declared type, else delete + 'rejected_type')
                    + pypdf page count (None if encrypted/unreadable: P6 reports it) → status='clean'
                    item.status='received'; notify staff (open requests only); enqueue classification.validate (queue ai) if firm.ai_enabled
            FOUND → status='infected', size off storage_bytes_used, then DeleteObject (retried);
                    notify staff, portal shows "file rejected"
5 worker-ai classification.validate → see ai-validation.md → classifications row → portal warning if mismatch
6 Portal polls GET /portal/request every 5 s while any upload is scanning/validating, then stops
7 Staff  GET /uploads/{id}/download-url → status must be 'clean' → presigned GET 60 s (attachment) → audit event
8 Staff  PATCH item accept|reject → reject queues item_rejected email (5 min, combined); all required done → request complete + request_complete email
```

## 8. Background jobs

| Task | Queue | Trigger | Rules |
|---|---|---|---|
| `emails.send_auth_email(kind, to, context)` | emails | enqueued by services after commit | Verify, reset, invite and account-exists emails. The first three carry tokens, so no outbox row; 5× exponential retry (10–160 s) on transient errors; the message expires with its link |
| `emails.send(firm_id, message_id)` | emails | enqueued by services after commit | Sends a `queued` outbox row; no lock held while sending, same idempotency key on every attempt; retry 5× exponential, then the row stays `queued`; a refusal, a dead link or an age over 24 h (4 days for an automatic reminder) → `failed`; a used-up daily quota leaves it `queued`; `item_rejected` is enqueued with a 5-minute countdown and is `suppressed` when nothing is left to replace (D-43); an automatic `reminder` waits for working hours; demo firms' rows are `suppressed` and never enqueued |
| `emails.requeue_stale` | emails | beat every 5 min | Re-queues rows `queued` for over 15 min (`stale_queued_emails`): lost or never-enqueued tasks |
| `reminders.scan_due` | default | beat every 5 min | `due_reminder_requests(now, 500)` → enqueue `send_one` each (expires at the next scan) |
| `reminders.send_one(firm_id, request_id)` | default | scan | Locked re-check; skips complete/cancelled/max reached; outside Mon–Fri 09–17 firm time → next working morning; past the email caps → the same, or later that day if the caps have no room yet at 09:00; the last reminder still queued or sent today → an interval later; stores the outbox row (key `reminder:{rid}:{n}`) and computes `next_reminder_at` (`reminders/schedule.py`). No retry: a failed one is still due at the next scan |
| `recurrence.generate_due` | default | beat hourly | `due_recurrences(today, 5000)` → enqueue `generate_one` each (expires at the next scan) |
| `recurrence.generate_one(firm_id, series_id)` | default | scan | In working hours (Mon–Fri 09–17 firm time), creates and sends the next period's request and moves the series on, in one transaction under the series lock; idempotent on `(series_id, period_start)`. Past the email caps or with the plan's active clients used up nothing is created and the next scan tries again; staff are notified once per period, at once for a full plan, from the second working day for the daily limits. Paused while nobody at the practice has signed in for 90 days (D-45). No retry |
| `uploads.scan(firm_id, upload_id)` | default | upload complete | See §7. Only a `scanning` row is scanned (safe twice); 5 retries with backoff on scanner/storage errors, then the hourly job re-queues it |
| `uploads.expire_pending` | default | beat hourly | `pending_upload` > 1 h (never completed, or a `/complete` that crashed after its claim) → `abandoned` + delete the final and staging objects; `scanning` 30 min–1 day after completion → scan queued again (`stuck_scanning_uploads`); every staging object (`*.incoming`) older than 15 min deleted by listing the bucket, whatever its row says; removed uploads older than 1 h without `object_deleted_at` have their objects deleted and are stamped (`undeleted_upload_objects`, D-36, D-38, D-40) |
| `classification.validate(firm_id, upload_id)` | ai | clean upload, or one moved to an item of another type | `acks_late`, 3 retries (1, 2, 4 min), rate limit `AI_RATE_LIMIT` (10/min) per worker, 150 s soft / 180 s hard limit, given up after 3 lost workers in a day. Queued at most 60/h and 200/d per firm. A run killed at the hard limit is recorded by `classification.give_up` |
| `retention.purge` | default | beat daily 02:00 UTC | Delete expired documents; audit |
| `demo.cleanup_expired` | default | beat every 30 min | Delete expired demo firms + storage prefix |
| `metrics.export_queue_depth` | default | beat every 1 min | Gauge per queue for Prometheus |

All tasks take ids (never ORM objects), open their own `tenant_session(firm_id)`, and are safe to run twice. The one exception to "ids only" is `emails.send_auth_email`, whose raw token exists nowhere else; a repeated run can send that email twice (Resend drops it through `Idempotency-Key` = task id).

The Celery app (`app/workers/celery_app.py`) reads settings on first use, accepts JSON only, stores no results, and keeps the structlog scrubbing pipeline in workers. `classification.validate` is the only `acks_late` task. The broker is Valkey (`VALKEY_URL`).

## 9. Frontend architecture (`apps/web`)

- **Route groups:** `(marketing)` static pages; `(auth)` login/signup/mfa/reset/invite; `(staff)` dashboard, clients, requests, recurring, templates, review, notifications, outbox, settings, billing, audit; `p/[token]` client portal.
- **Route guard:** `src/proxy.ts` (Next 16 naming, verified) is an optimistic check only, as the Next docs advise: a staff page without a `cf_session` cookie redirects to `/login?next=…`. Authority is `GET /api/v1/auth/me`, called by `components/staff/StaffGate.tsx` in `(staff)/layout.tsx`: `401 mfa_required` goes to `/mfa`, any other `401` to `/login`. Signed-in visitors are not redirected away from `/login`, because a stale cookie would loop. `next` is accepted only as a same-origin path (`lib/safeNext.ts`).
- **Auth pages:** forms use react-hook-form with zod schemas mirroring the API limits (`lib/auth/schemas.ts`, resolver in `lib/forms.ts`), and show the API's `errors[]` on their fields. A missing `cf_csrf` cookie is fetched just before the first POST (`useEnsureCsrf`), never on load. Email-link pages (`/verify-email`, `/reset`, `/invite/[token]`) send `Referrer-Policy: no-referrer` and `Cache-Control: no-store` (`next.config.ts`; the pages are `force-dynamic`, because Next replaces `Cache-Control` on prerendered pages), POST only on a button press, and drop the token from the address bar with `history.replaceState`, malformed tokens included (this rewrites the tab's history entry, not the browser's global history; tokens are single-use and short-lived). `next` after sign-in must be a same-origin path, checked after URL parsing so `/..//host` cannot become `//host`. The Redux devtools are off in production builds, because mutation arguments (passwords, tokens) sit in the store briefly. Recovery codes are shown once after enrolment, with copy and download.
- **Same-origin API:** the browser calls `/api/v1/...` on the web origin. Nginx forwards it in production; in dev `next.config.ts` rewrites it to `API_INTERNAL_URL` (set in `compose.dev.yml`), so the API's cookies stay host-only on the web origin. The rewrite exists only under `next dev`: in a build every visitor would reach the API from the web container's IP and share one rate-limit and lockout bucket.
- **Staff shell:** `components/staff/StaffShell.tsx` (sidebar from `nav.ts`, which lists only pages that exist; top bar with the firm name, a notifications placeholder and the user menu; demo banner). Signing out, leaving the firm, and `StaffGate` seeing a 401 all end in a full page load with `location.replace`. That wipes the previous user's cached data from memory, so the next sign-in on the tab starts clean, and Back cannot return to a signed-in page. Sign-out redirects only once the API confirms it (or answers 401).
- **Settings:** `/settings` tabs Practice, Members and Reminders (`?tab=`, kept in the URL with `replaceState`). The Practice form PATCHes only the changed fields; members and invitations are owner-only in the UI, the API deciding. Mutations that change what `/auth/me` shows (firm name, seat usage) also invalidate the `auth` tag, set once with `api.enhanceEndpoints` in `store/index.ts`, because the generated slice is not edited by hand. `logout` and leaving the firm do not refetch `/auth/me`: its 401 would race the "signed out" redirect.
- **State:** Redux Toolkit store with **RTK Query** API slice generated from `contracts/openapi.json` (`@rtk-query/codegen-openapi`). UI-only state stays in React state; RTK slices only for cross-page UI state (toasts, demo banner).
- **Portal bundle stays tiny:** no charts, no heavy libraries; upload uses `XMLHttpRequest` for progress.
- **Styling:** Tailwind CSS v4 + local shadcn-style primitives; see `design.md`.

## 10. Configuration and environments

| Env | Where | Notes |
|---|---|---|
| `local` | `docker compose -f infra/compose/compose.dev.yml up` | Mailpit for email, fake LLM by default, a moto S3 server shared by API, worker and browser (`storage` service, D-39) |
| `test` | CI + `make test` | testcontainers Postgres 18 + Valkey; moto for S3 API; all adapters fake |
| `production` | Oracle VM, `compose.prod.yml` | Images from GHCR (arm64); secrets in `/opt/clientflow/.env` (0600) |

All settings are typed in `app/core/config.py` (`get_settings()`, cached; `create_app()` loads them first so a bad config fails at boot); every variable is documented in `apps/api/.env.example`. `APP_ENV` is required, and `production` refuses fake adapters and missing secrets (`deployment.md` §3).

## 11. Observability

- Logs: JSON to stdout (structlog, `app/core/logging.py`) with `request_id` (bound by `RequestContextMiddleware`, `app/core/middleware.py`), later `firm_id`, `user_id`; one `request_finished` line per request (method, path without query, status, duration; health probe excluded; uvicorn runs with `--no-access-log`); tracebacks as plain text without locals; a scrub processor redacts secret-looking keys and text and masks emails; standard-library loggers (uvicorn, SQLAlchemy, httpx) are routed through the same JSON pipeline. Docker log rotation (10 MB × 5).
- Metrics: `prometheus_client` in API (`app/core/metrics.py`, `/api/v1/metrics`, internal only): request latency histogram and 5xx/aborted counter recorded by `RequestContextMiddleware`, labelled by route **name** (bounded cardinality). Multiprocess mode when `PROMETHEUS_MULTIPROC_DIR` is set (several uvicorn workers). Plus node-exporter, postgres-exporter; Celery queue depth gauge. Readiness: `/api/v1/readyz` (DB + Valkey, `app/core/ops.py`).
- Dashboards: API latency/error rate, queue depth, uploads by status, AI decisions + latency, emails by status, host CPU/RAM/disk.
- Alerts (Grafana → email): 5xx > 2 % for 5 min, queue depth > 200 for 10 min, disk > 80 %, backup not run in 26 h, beat heartbeat missing.
- Errors: Sentry (web + api + workers) with PII scrubbing.

## 12. Where new code goes (rules)

| You are adding… | Put it in… |
|---|---|
| A business rule | the domain's `service.py` |
| An HTTP endpoint | the domain's `router.py` + `schemas.py`, then regenerate OpenAPI and the RTK Query client |
| Slow or external work | a Celery task in `workers/tasks/` calling a service function |
| A new external system | `integrations/<name>/` with `base.py` + real + `fake.py` |
| A table/column | SQLAlchemy model + reviewed Alembic migration (+ RLS if it has `firm_id`) |
| A page | the right route group in `apps/web/src/app/` |
