# Tasks

Status: `todo` · `doing` · `done` · `blocked`. Only **one** task is `doing` at a time. Steps for each ID are in `docs/implementation-plan.md`. When you finish a task: set `done`, add the date, and log it in `progress.md`.

| ID | Task | Phase | Status | Done on | Notes |
|---|---|---|---|---|---|
| T0.1 | Monorepo skeleton, Makefile | P0 | done | 2026-12-13 | Also wrote the 4 Claude hooks (+ tests) that settings.json referenced |
| T0.2 | Backend skeleton (uv, FastAPI, ruff, mypy, pytest, Dockerfile) | P0 | done | 2026-12-13 | |
| T0.3 | Frontend skeleton (Next 16, TS strict, Tailwind 4, Vitest, Playwright); verify `proxy.ts` | P0 | done | 2026-12-13 | Node 24 LTS installed; D-26 test deps |
| T0.4 | `compose.dev.yml` + DB roles init | P0 | done | 2026-12-13 | host ports overridable (`*_HOST_PORT`) |
| T0.5 | pre-commit hooks | P0 | done | 2026-12-14 | gitleaks scans staged only; full scan in T0.6 |
| T0.6 | CI workflow | P0 | done | 2026-12-14 | PR #1; green on main (run 49182031195) |
| T0.7 | Cloud accounts: domain → Cloudflare, Oracle A1 VM, R2/Resend/Gemini/Paddle/Sentry signups | P0 | todo | | Start in week 1 (capacity) |
| T1.1 | Settings (`config.py`, `.env.example`) | P1 | done | 2026-12-14 | PR #3; green on main (run 49184195990). `.env.example` files added by owner (Claude is blocked from `.env.*`) |
| T1.2 | DB layer, `tenant_session`, Alembic, RLS helper | P1 | done | 2026-12-14 | D-27 `clientflow_definer`; dev Postgres volume must be recreated once |
| T1.3 | RFC 9457 errors, structlog, request id | P1 | done | 2026-12-14 | exception classes renamed `*Error` (ruff N818); Nginx must set `X-Request-ID` (T8) |
| T1.4 | Migration 0001 (identity, firms, audit) + definer functions | P1 | done | 2026-12-14 | extra CHECKs/revokes from review; firm hard-delete vs audit decision pending (P7) |
| T1.5 | Test harness + RLS schema test | P1 | done | 2026-12-14 | `db` rollback fixture, Valkey, factories, schema-wide RLS guard |
| T1.6 | `/readyz`, `/metrics` | P1 | done | 2026-12-14 | route-name labels; multiprocess + Nginx deny planned for T8 |
| T1.7 | Rate limiting + cache (Valkey) | P1 | done | 2026-12-14 | HMAC keys, IPv6 /64, fail closed (opt-in open); cache firm-scoped, fails open |
| T1.8 | Audit service | P1 | done | 2026-12-14 | AuditAction constants; same-transaction record; metadata redaction + caps |
| T1.9 | OpenAPI export + RTK Query codegen + drift check | P1 | done | 2026-12-14 | D-29 (react-redux approved); drift check proven on PR #13 |
| T2.1 | Security primitives (argon2, tokens, TOTP, Fernet, QR) | P2 | done | 2026-12-15 | 56k password list; hash concurrency cap 2; TOTP replay needs a T2.5 column |
| T2.2 | Celery app + auth emails (Mailpit/Resend) | P2 | done | 2026-12-15 | `worker` + `beat` in compose.dev (`worker-ai` in P6); Resend over stdlib, not yet run against the real API |
| T2.3 | Signup + email verification | P2 | done | 2026-12-15 | verify takes token + password (stops account pre-hijacking); seed templates copy in T3.2 |
| T2.4 | Login, sessions, CSRF, logout, me | P2 | done | 2026-12-15 | logout also works before MFA; CSRF applies app-wide (webhooks need an exemption in P7) |
| T2.5 | TOTP MFA + recovery + authz matrix scaffold | P2 | done | 2026-12-15 | adds `users.mfa_last_totp_step` (migration 0003); MFA guess caps added (15 min and 24 h + email); pre-MFA sessions end after 15 min |
| T2.6 | Password reset, invites, members, firm settings | P2 | done | 2026-12-15 | D-30. Three PRs: reset; firm settings, members, invites; list/cancel invites with `auth_tokens.invited_by` (a removed member's invites are cancelled). Web (T2.7): `/reset` without a token must ask for an email (the MFA-failures email links there); `/reset` sends `Referrer-Policy: no-referrer` + `Cache-Control: no-store` and drops the token from the URL with `history.replaceState`; T8: Nginx logs `$uri`, not the query string |
| T2.7 | Web auth pages, route guard, staff shell, settings | P2 | done | 2026-12-15 | Owner 2026-12-15: two PRs (1: primitives, guard, auth pages; 2: shell, settings, E2E); proxy.ts cookie check + `/auth/me` in the shell; dev `/api` via Next rewrites |
| T3.1 | Migration 0005 (clients, templates, requests, items, notifications) | P3 | done | 2026-12-15 | D-31: composite `(firm_id, x_id)` tenant FKs; assignee + notification recipient FK onto `memberships`; notifications one row per recipient; `due_recurrences(p_today, p_limit)`. T3.5: `created_by`/`reviewed_by` membership checked by the service. T5.4: archived client/template series still returned (decide there) |
| T3.2 | Seeds (doc types, system templates) + provision firm | P3 | done | 2026-12-15 | D-32: seeds are JSON (no PyYAML runtime dep), validated by `app/seed/catalog.py` and loaded at app startup; `GET /doc-types` returns every type (no per-country filter). `make seed-dev` still has no `app.seed.dev` (TODO points at T7.5) |
| T3.3 | Clients API | P3 | done | 2026-12-15 | Owner 2026-12-15: archive with open requests → 409 unless `cancel_open_requests`; list/workspace counting rules (open = draft/sent/in progress; done items = accepted/N/A; overdue in the firm's time zone). `requests_service.cancel_requests` is the single cancel path (T3.5 endpoint must use it; T4.x adds portal-link revocation, T7.4 `purge_after`). Client cap and client audit: done (D-33). T3.5/T5.4 must check `clients.archived_at` under the client row lock |
| T3.4 | Templates API | P3 | done | 2026-12-15 | My defaults (not yet confirmed by the owner): names and item titles follow the client-name rule (one line, no links, so `P60.pdf` is refused); 200 templates per firm, archived included, checked under the firm-row lock; names unique including archived ones (DB constraint is not partial; there is no un-archive endpoint yet, T3.8 UI should say so); DELETE archives. Demo template cap, template write rate and the 256 KB body cap: done (D-33); T8 adds Nginx `client_max_body_size 256k`. Portal/email tasks: render `help_text` as plain text, never put it in emails (security L2) |
| T3.5 | Requests API + status machine + plan limits | P3 | done | 2026-12-15 | Owner 2026-12-15: `send_now` with send (P4); `recurrence` with T5.4; active-client limit at create, counted as of now (P7 brings billing periods); exactly one of `template_id`/`items`. My defaults: `complete`/`cancelled` final (T3.6 item changes on a closed request → `409 request_closed`; no undo of the last accept); a request with only optional items completes once all are done; due date ≤ 2 years ahead; 500 requests created / 24 h per firm, 50 for demo (security H1, Postgres count under the firm lock, 429). **P4 send / T5.4 auto-send must** re-check `check_active_client_limit` after locking the firm row (security L2) and go through `requests/status.py::apply_status`; cancelling only via `cancel_requests`. T5.3: recompute `next_reminder_at` on PATCH of a sent request (TODO in service). P5 emails: apply `clean_title` + plain-text escaping to item titles copied from templates (security L4). T3.9: add the `/requests/{id}` routes |
| T3.6 | Items API + review actions | P3 | done | 2026-12-15 | My defaults: staff review moves in `requests/status.py::STAFF_ITEM_MOVES` (accepted←received; rejected←received/accepted with a note; not_applicable←missing/na_proposed/rejected; missing←na_proposed/not_applicable); only accept/reject audited (FR-AUD-01); DELETE returns 204 (clients refetch); notes for clients refuse links (security M1). **T4.7:** `has_accepted_uploads` must query `uploads` (a reject must not un-accept an upload: security L1) under the item row lock; P4 upload / N/A-proposal paths lock `document_requests` before items. **T5.2:** queue `item_rejected` (TODO in `items.py`), note as escaped plain text. **T3.7:** invalidate the dashboard cache on these item writes. Audit of N/A, removal and note edits and the item write rate: done (D-33) |
| T3.7 | Dashboard summary + cache | P3 | done | 2026-12-15 | My defaults: open = draft/sent/in progress; overdue/due-7d only sent/in progress (7 days inclusive); awaiting review = received + `na_proposed` items; completion % rounded down, `null` without items. **P4/P5:** status writes (portal upload, N/A proposal, send) must use `dashboard.cache.invalidates_summary`. p95 78 ms with 300 clients |
| T3.8 | Web: dashboard, clients, templates, request wizard/detail | P3 | done | 2026-12-16 | My defaults: no `/requests` list page yet; send, recurrence, reminders-now and uploads are notes until P4/P5. `lib/status.ts` mirrors `STAFF_ITEM_MOVES` (contract test). **Manual walkthrough pending:** local sign-in needs `FIELD_ENCRYPTION_KEY` in `apps/api/.env` (owner). Not yet: editing reminders on an existing request, replacing a rejection note |
| T3.9 | Cross-tenant test matrix | P3 | done | 2026-12-16 | `tests/security/test_cross_tenant.py`. **Every later phase:** add staff/owner routes with a path id to `ID_ROUTES`, and body/query ids (from OpenAPI) to `BODY_AND_QUERY_IDS` with a test; both completeness tests fail until you do. Portal token routes are out of scope (their own tests in P4) |
| T3.10 | P2 security follow-ups (phase review Lows) | P3 | done | 2026-12-16 | Done: L2 as D-34 (`__Host-` names when `APP_BASE_URL` is https, plain on local http; new CSRF cookie on logout), L3 (best-effort rehash after commit, conditional UPDATE), L4, L5, L6 (verified in a `next build`). **P4:** the portal cookie (`cf_portal`) must use `cookie_name()` too. Open Low: an expired session's logout (401) does not replace the CSRF token. Original notes: From `/phase-review P2`, none blocking: L2 `__Host-` prefix on `cf_session`/`cf_csrf` and a fresh CSRF cookie on logout (**changes auth design: ask the owner first**); L3 login rehash after commit with `UPDATE … WHERE password_hash = :old` instead of under the user row lock; L4 correct the per-flow lock order in database.md §4 (reset: users→auth_tokens→sessions; removal: users→memberships→sessions→auth_tokens; accept: firms→auth_tokens, then inserts); L5 authz matrix fills every `{…}` path placeholder with a UUID (`DELETE /firm/invites/{invite_id}` hits 422 today); L6 `Cache-Control: no-store` on staff pages so Back after sign-out cannot restore them from bfcache |
| T3.11 | Exit-criterion flow test: client → request from template → dashboard | P3 | done | 2026-12-16 | API part done (`test_staff_flow.py`: sign-up → verify → MFA → client → request from *UK MTD quarterly* → dashboard and workspace). Browser walkthrough still waits for `FIELD_ENCRYPTION_KEY` in `apps/api/.env` (owner). Original notes: From `/phase-review P3` (2026-12-16): the pieces are tested one by one (clients API, template copy, dashboard API, wizard unit test) but nothing proves the whole path. Add one API integration test (create client, create request from a system template, `GET /dashboard/summary` counts it, `GET /clients/{id}` lists it), then walk it by hand in the browser once `FIELD_ENCRYPTION_KEY` is in `apps/api/.env` (owner: `make dev-key`) |
| T4.1 | Migration 0003 (portal links/sessions, uploads) | P4 | done | 2026-12-16 | Built as migration 0006 (`20261216_1016_portal_and_uploads.py`). Owner 2026-12-16 (D-35): 3-column FKs keep an upload's item/link and a session's link inside the row's request; no `portal_links.client_id`; `object_key` CHECK; one unrevoked link per request; `stale_pending_uploads(p_before, p_limit)`; after the security review: resolve functions refuse archived clients, session lifetime CHECK (12 h client / 2 h preview), `uploads.link_id`, previews read-only |
| T4.2 | Storage adapter (R2) + CORS + Content-Length experiment | P4 | todo | | Docs do not say whether R2 enforces a signed `Content-Length` (checked 2026-12-16): the experiment needs a real bucket (owner's R2 credentials); HeadObject stays the authoritative size check either way |
| T4.3 | Send/rotate/preview portal links | P4 | todo | | From T4.1: revoke every unrevoked link of the request (expired ones too, the partial unique counts them) in the same transaction before inserting, and map a concurrent `uq_portal_links_live_request` violation to a clean error; cancel and **client email change** (all the client's requests) revoke live links; previews: `created_by_staff` + audit, `expires_at` ≤ created + 2 h (no sliding) |
| T4.4 | Portal session + portal request API | P4 | todo | | From T4.1: slide with `least(now() + 2 h, created_at + 12 h)` (CHECK `ck_portal_sessions_max_lifetime`); every resolve failure gives the same response; staff logout and password reset delete that user's preview `portal_sessions`; add cleanup of expired portal sessions (index on `expires_at`, definer function, beat job: decisions entry). The portal cookie must be named with `app.core.cookies.cookie_name()` (D-34: `__Host-cf_portal` over https) and the web app must pick its name the same way |
| T4.5 | Presign/complete/delete uploads | P4 | todo | | From T4.1: set `uploads.link_id` to the session's link; delete only uploads with the session's `link_id`; previews (`created_by_staff`) may not upload, delete or propose N/A; build keys with `uploads.models.object_key()`; refuse writes on complete/cancelled requests |
| T4.6 | ClamAV scanner + scan task + expire_pending | P4 | todo | | Image: `clamav/clamav-debian:1.5` (arm64; `clamav/clamav` is amd64-only, verified 2026-12-16) |
| T4.7 | Staff download/move/delete | P4 | todo | | |
| T4.8 | Notifications | P4 | todo | | |
| T4.9 | Web: portal + upload widget + staff review UI + bell | P4 | todo | | |
| T5.1 | Email outbox + send task + Resend adapter | P5 | todo | | |
| T5.2 | Request initial / rejected / complete emails | P5 | todo | | |
| T5.3 | Reminder engine + manual nudge | P5 | todo | | |
| T5.4 | Recurrence | P5 | todo | | |
| T5.5 | Outbox API + page | P5 | todo | | |
| T5.6 | Web reminder settings + email timeline; E2E loops | P5 | todo | | |
| T6.1 | Migration 0005 (classifications) | P6 | todo | | |
| T6.2 | LLM adapters (fake, Gemini, optional Anthropic) | P6 | todo | | |
| T6.3 | Validation pipeline + checks + task | P6 | todo | | |
| T6.4 | Review queue + revalidate + portal warnings API | P6 | todo | | |
| T6.5 | Web: AI chips, review page, portal warnings | P6 | todo | | |
| T6.6 | Synthetic dataset + eval script + report | P6 | todo | | |
| T7.1 | Completion reports (CSV/HTML) | P7 | todo | | |
| T7.2 | Audit log API + page | P7 | todo | | |
| T7.3 | Billing: Paddle sandbox + webhooks + plan limits | P7 | todo | | Webhooks pass the 256 KB body cap (D-33) and need a CSRF exemption; log `body_too_large` refusals with the path so a dropped webhook is visible |
| T7.4 | Retention purge | P7 | todo | | |
| T7.5 | Demo mode | P7 | todo | | |
| T7.6 | Landing + security page | P7 | todo | | |
| T8.1 | Prod Dockerfiles, compose.prod, Nginx | P8 | todo | | Nginx: no second `Referrer-Policy` on `/verify-email`, `/reset`, `/invite/*` (browsers use the last; web sends `no-referrer`); do not log query strings, and mask `/invite/<token>` paths (the token is in the path); never set `API_INTERNAL_URL` in the web image (dev-only rewrite) |
| T8.2 | Provision VM + external services | P8 | todo | | |
| T8.3 | Image + deploy workflows; first deploy | P8 | todo | | |
| T8.4 | Backups + restore drill | P8 | todo | | |
| T8.5 | Monitoring + alerts | P8 | todo | | |
| T8.6 | Security pass | P8 | todo | | CSP must allow `img-src data:` for the MFA QR code (`/mfa`); re-run gitleaks, pip-audit, pnpm audit and Trivy for the P2 dependencies (celery, pyotp, segno, argon2-cffi, jinja2, zod, react-hook-form, lucide-react); uvicorn `--forwarded-allow-ips` so rate limits see the real client IP |
| T8.7 | Runbooks | P8 | todo | | |
| T8.8 | Performance smoke | P8 | todo | | |
| T8.9 | Portfolio polish + v1.0.0 | P8 | todo | | |

## Backlog (Version 1 — not before v1.0.0)

ZIP export · staff upload on behalf · email bounce webhooks · daily digest · CSV client import · firm branding · PDF report · item comments · HEIC conversion · billing reconcile · k3s variant
