# ClientFlow — Requirements

IDs are stable: reference them in code comments, tests and commits (e.g. `test_fr_req_07_recurrence_idempotent`). Priority: **M** = MVP, **V1** = later. User stories are in `PRD.md`.

## 1. Functional requirements

### 1.1 Accounts, firms, members (FR-AUTH, FR-FIRM)

| ID | Requirement | Pri |
|---|---|---|
| FR-AUTH-01 | Sign-up creates a firm and its owner. The response is identical whether or not the email exists (no account enumeration). | M |
| FR-AUTH-02 | Email verification by single-use link (24 h expiry) plus the sign-up password, before first login. | M |
| FR-AUTH-03 | Login with email + password (argon2id). Generic error on failure. Lockout for 15 min after 10 failures. | M |
| FR-AUTH-04 | TOTP MFA is mandatory for every non-demo staff user; enrolment on first login; 10 single-use recovery codes. 5 wrong codes in 15 min lock for 15 min; 20 in a day lock for 24 h and email the user. | M |
| FR-AUTH-05 | Sessions are server-side, cookie `cf_session` (HttpOnly, Secure, SameSite=Lax), 12 h idle / 7 d absolute; 15 min until MFA is passed. Logout revokes. | M |
| FR-AUTH-06 | Password reset by email link (30 min, single use); reset revokes all sessions. | M |
| FR-FIRM-01 | Owner edits firm settings: name, timezone, AI on/off, AI confidence threshold, retention months (3–24), reminder defaults. | M |
| FR-FIRM-02 | Owner invites staff (role owner/staff) by email; invite link 7 days; owner removes members (cannot remove last owner). | M |

### 1.2 Clients and templates (FR-CLI, FR-TPL)

| ID | Requirement | Pri |
|---|---|---|
| FR-CLI-01 | Create/edit/archive clients: display name, email, secondary names (spouse/business, used for AI name match), phone, external ref, notes. | M |
| FR-CLI-02 | Client email unique per firm among non-archived clients. | M |
| FR-CLI-03 | Search by name (trigram) and email; cursor-paginated. | M |
| FR-CLI-04 | Client workspace page: details + all requests with progress. | M |
| FR-CLI-05 | CSV import of clients. | V1 |
| FR-TPL-01 | Firm-owned checklist templates with ordered items (title, help text, expected doc type, required, allow multiple). | M |
| FR-TPL-02 | Three system templates are copied into every new firm: *UK MTD quarterly*, *UK year-end*, *General onboarding*. | M |

### 1.3 Requests and items (FR-REQ)

| ID | Requirement | Pri |
|---|---|---|
| FR-REQ-01 | Create a request for a client from a template or ad hoc; title, optional period start/end, due date (must be today or later). | M |
| FR-REQ-02 | Request status machine: `draft → sent → in_progress → complete`, any non-complete → `cancelled`. `complete` is set automatically when every required item is `accepted` or `not_applicable`. | M |
| FR-REQ-03 | Item status machine: `missing → received → accepted | rejected`; `rejected → received` on new upload; back to `rejected` if that upload is removed; `missing → not_applicable` (client proposes with note; staff confirms). | M |
| FR-REQ-04 | Send: generates a portal link and queues the initial email. | M |
| FR-REQ-05 | Staff can add/remove/reorder items (cannot remove an item with accepted uploads). | M |
| FR-REQ-06 | Reject requires a note (≤ 1000 chars) and queues an `item_rejected` email to the client (rejections within 5 minutes share one email). A completed request queues `request_complete`. | M |
| FR-REQ-07 | Recurrence (monthly/quarterly/annual): each period's request is created and sent automatically as that period ends, `lead_days` before the next one starts, with the period in its title; staff can stop the series; idempotent per (series, period_start) (D-45). | M |
| FR-REQ-08 | Cancel stops reminders and revokes portal links. | M |
| FR-REQ-09 | Rotate portal link (old one revoked) and email the new one to the client. | M |
| FR-REQ-10 | Dashboard summary: open, overdue, due in 7 days, awaiting review, completion %. | M |
| FR-REQ-11 | "Open as client" (staff preview of the portal), audit-logged. | M |

### 1.4 Client portal and uploads (FR-PORT, FR-UPL)

| ID | Requirement | Pri |
|---|---|---|
| FR-PORT-01 | Link `/p/{token}` shows a landing page; **only a button POST** exchanges the token for a portal session (defeats email link-scanner prefetch). | M |
| FR-PORT-02 | Portal session cookie `cf_portal`, 2 h sliding; scope = one firm + one client + one request. | M |
| FR-PORT-03 | Portal shows firm name, request title, due date, outstanding items first, item help text, upload states, rejection notes. | M |
| FR-PORT-04 | Mobile-first: usable on a 360 px wide screen; works on slow 3G (direct-to-storage uploads with progress). | M |
| FR-PORT-05 | Client can delete own upload while item not accepted; can mark item "I don't have this" with a note. | M |
| FR-UPL-01 | Accepted types: `application/pdf`, `image/jpeg`, `image/png`; magic bytes must match declared type. | M |
| FR-UPL-02 | Max size 25 MB (demo firms: 5 MB). Enforced at presign, verified with HeadObject after upload; oversize objects are deleted. | M |
| FR-UPL-03 | Every upload is malware-scanned (ClamAV); only `clean` uploads can be downloaded or AI-checked. Infected files are deleted and staff + client are told. | M |
| FR-UPL-04 | Staff download via 60-second presigned GET with `Content-Disposition: attachment`; every download is audit-logged. Preview (photos in the page, PDFs in a new tab) through a separate 60-second `inline` URL with the same checks and its own audit event. | M |
| FR-UPL-05 | Abandoned `pending_upload` rows older than 1 h are marked `abandoned` and any stray object deleted. | M |
| FR-UPL-06 | Staff upload on client's behalf; ZIP export of a request. | V1 |

### 1.5 AI validation (FR-AI) — details in `ai-validation.md`

| ID | Requirement | Pri |
|---|---|---|
| FR-AI-01 | For each clean upload (if firm AI enabled) extract: doc type, period, year, names, legibility, confidence. | M |
| FR-AI-02 | Deterministic checks decide `verified` / `mismatch` / `needs_review` / `unreadable` / `error` with reason codes. | M |
| FR-AI-03 | AI never sets `accepted` (auto-accept is a firm setting, default off, hidden in MVP). | M |
| FR-AI-04 | Portal shows a soft warning on `mismatch`/`unreadable` within ~10 s. | M |
| FR-AI-05 | Review queue lists `mismatch`/`needs_review` and `received` items. | M |
| FR-AI-06 | Staff can re-run validation. | M |
| FR-AI-07 | An offline eval script reports accuracy, mismatch recall and cost on a labelled synthetic set. | M |

### 1.6 Email, reminders, notifications (FR-EML, FR-REM, FR-NOT)

| ID | Requirement | Pri |
|---|---|---|
| FR-EML-01 | All email goes through an outbox table (`email_messages`) with a unique idempotency key, sent by a Celery task with retry. Exception: verify-email, password-reset and invite emails carry tokens, so they are queued as task arguments and never stored; the account-exists notice sent on a repeat sign-up goes the same way. | M |
| FR-EML-02 | From name "{Staff name} at {Firm} via ClientFlow"; Reply-To = staff email. | M |
| FR-EML-03 | Demo firms never send real email: messages are stored `suppressed` and shown in the in-app Outbox. | M |
| FR-EML-04 | Bounce/complaint webhook pauses reminders for that client. | V1 |
| FR-REM-01 | Reminder policy per request: interval days (1–30, default 3), max reminders (≤ 20, default 6), send on due date (default on), overdue interval (default 2), quiet hours (send only 09:00–17:00 Mon–Fri firm time). | M |
| FR-REM-02 | Reminders list only `missing`/`rejected` items and stop automatically when the request completes or is cancelled. | M |
| FR-REM-03 | Manual nudge, max one per hour per request; any hour, not counted towards the maximum, restarts the interval (D-44). | M |
| FR-NOT-01 | In-app notifications: upload received, AI mismatch, item marked N/A, request complete, infected file. Unread count polled every 30 s. Sent to the request's assignee, or to every member when nobody is assigned, never to the staff member who caused it. | M |
| FR-NOT-02 | Daily digest email to staff at 08:00 firm time. | V1 |

### 1.7 Reports, audit, billing, retention, demo (FR-REP, FR-AUD, FR-BIL, FR-RET, FR-DEMO)

| ID | Requirement | Pri |
|---|---|---|
| FR-REP-01 | Completion report per request as CSV and print-friendly HTML (item, status, files, uploaded at, reviewed by/at, AI decision). | M |
| FR-AUD-01 | Append-only audit log of security-relevant actions (login, MFA, member changes, upload, download, accept/reject, item not applicable/note changed/removed, client email changed/archived, settings, billing, portal session). Owner can view and filter. | M |
| FR-BIL-01 | Plans (`trial`, `solo`, `practice`, `firm`) with limits on active clients, staff users and storage, defined in code. | M |
| FR-BIL-02 | Paddle **sandbox** checkout and customer portal; webhooks update `subscriptions`; limits enforced with HTTP 402 `plan_limit_exceeded`. | M |
| FR-RET-01 | Documents of completed/cancelled requests are hard-deleted after the firm's retention period (S3 object + row marked `deleted`), with audit entries. | M |
| FR-DEMO-01 | `POST /demo/start` creates an isolated demo firm with seeded clients, requests and pre-scanned synthetic uploads, logs the visitor in (no MFA) and expires it after 24 h. | M |
| FR-DEMO-02 | Demo limits: 5 demo firms per IP per day, 200 active demo firms globally, 20 uploads and 10 AI validations per demo firm, 5 MB per file. | M |
| FR-DEMO-03 | A nightly job deletes expired demo firms and their storage prefix. | M |

## 2. Non-functional requirements

| ID | Category | Requirement |
|---|---|---|
| NFR-01 | Security | Tenant isolation enforced by PostgreSQL RLS **and** explicit `firm_id` filters; cross-tenant access returns 404. |
| NFR-02 | Security | All traffic HTTPS (Cloudflare Full-strict); storage bucket private; secrets never in git. See `security.md`. |
| NFR-03 | Privacy | No real personal documents in the demo. Logs never contain document contents, tokens, passwords or full emails of clients. |
| NFR-04 | Performance | API p95 < 300 ms for dashboard reads with 300 clients/firm; portal first load < 2.5 s on 4G; list endpoints paginated (default 50). |
| NFR-05 | Scalability | Designed for ≤ 50 firms × 300 active clients on one VM; no design choice blocks moving Postgres/storage to managed services. |
| NFR-06 | Availability | Best-effort 99% (single free VM). Health checks + external uptime monitor. |
| NFR-07 | Recoverability | Nightly encrypted `pg_dump` to off-site object storage, 14-day retention; RPO 24 h, RTO 4 h; restore drill documented. |
| NFR-08 | Reliability | Background jobs are idempotent; schedule state lives in Postgres, so losing Valkey loses only in-flight work. |
| NFR-09 | Accessibility | WCAG 2.2 AA on portal and staff UI (keyboard, focus, contrast, labels). |
| NFR-10 | Observability | Structured JSON logs with `request_id`, `firm_id`; Prometheus metrics; Grafana dashboards; Sentry errors. |
| NFR-11 | Maintainability | Modular monolith; lint/type/test gates in CI; docs kept in sync (see `CLAUDE.md`). |
| NFR-12 | Cost | $0/month infrastructure; every free-tier limit documented in `tech-stack.md`. |
| NFR-13 | Portability | Runs entirely on `docker compose` locally with no cloud accounts except optional Gemini key (a fake LLM adapter exists). |
