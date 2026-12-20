# Changelog

All notable changes to ClientFlow. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer. Tag a version at the end of each phase (`v0.<phase>.0`) and `v1.0.0` at portfolio launch.

## [Unreleased]

## [0.6.0] - 2026-12-20  (P6 AI validation)

### Added
- Uploaded documents are checked automatically: staff are notified when a file looks like the wrong document, period or person, or cannot be read. Nothing is accepted without them.
- Clients see a friendly warning on their upload page when a file looks like the wrong document or cannot be read, so they can replace it at once.
- Staff see what the AI check found on each file and can ask for a new check. The new Review page lists everything waiting for a decision, problems first, with keyboard shortcuts.
- The AI checks are measured on 101 made-up documents; the results are in the README.

### Changed
- Every client upload page now asks for made-up documents only, not just those of demo practices, and the AI setting says that files are sent to Google Gemini.

## [0.5.0] - 2026-12-19  (P5 Email & jobs)

### Added
- Reminders and recurring requests in the app: set how often a request is chased and how often it repeats when creating it, change reminders or send one at once from its page, and see every email the client got. A Recurring page lists everything that repeats and can stop it, and owners set the practice's reminder defaults in Settings.
- New requests can be sent straight from the last step of the wizard, or saved as a draft.
- Outbox page: staff see every email to their clients, its status, why one was not sent, and what it said. The client's private link is never shown; "Open as client" opens the portal instead.
- Recurring requests: a monthly, quarterly or annual request is sent again by itself as each period ends, with the period in its title, until staff stop it.
- Automatic reminders: clients are emailed what is still missing every few days, on the due date and after it, on weekday mornings in the practice's time zone, until everything is in or the maximum is reached. Staff can also send one at once.
- Clients are emailed when a document needs replacing, with the reviewer's note, and when everything is in. Rejections made within five minutes go out as one email, and the link they already have keeps working.

### Changed
- Sending a request now emails the client their private link; staff no longer copy it. "Email a new link" replaces the old one. Emails are capped per day, and demo practices send none.

### Fixed
- When a client removes the file they sent to replace a rejected one, the item asks for a new document again, with the reviewer's note.
- Clients no longer see "Remove" on files sent from an earlier link, which only staff can remove.
- A file that has just arrived shows as "Checking…" instead of "Not finished".

### Security
- Replacing or revoking a portal link also stops an upload or other change already in progress.
- Signing in ends any "Open as client" preview left open.
- The audit log records cancelled requests, and the link, address and browser behind each client action.

## [0.4.0] - 2026-12-18  (P4 Portal & uploads)

### Fixed
- Staff can no longer accept a checklist item, or mark it not needed, while one of its files is still being scanned.
- A removed file (deleted, infected or rejected) whose removal from storage failed is now removed by the hourly cleanup.

### Added
- Client portal pages: the client opens their link, presses a button and sees what is still needed first, with the due date and progress. They choose, drop or photograph a file, watch it being sent and checked, remove it, or say "I don't have this". Works on a 360 px phone screen; when everything is in, the page says so.
- Staff review pages: each checklist item lists its files with their scan state; staff preview photos in the page and PDFs in a separate tab, download, move and delete files, send a request, get a new client link and open the portal as the client sees it.
- Notification bell with an unread count (refreshed every 30 seconds) and a notifications page.
- Sending requests (API): staff send a draft request and get its client portal link to pass on (shown once, never stored), replace the link when it may have leaked, and open the portal as the client would see it. Cancelling a request, archiving the client or changing the client's email address switches old links off at once.
- Client portal (API): a client opens their link and presses a button to see their checklist with the state of each document; opening the link alone never signs them in (email scanners), the session lasts 2 hours from the last use (12 hours at most), and expired sessions are deleted every hour. Staff previews end when they sign out or reset their password.
- Client uploads (API): clients upload PDFs and photos (up to 25 MB, 5 MB on demo accounts) straight to storage, remove their own files until a document is accepted, and say "I don't have this" with a short note. A file must match what the browser announced and cannot be swapped after it is checked, and only then is it counted against the practice's storage and queued for a malware scan. Staff previews cannot upload.
- Staff file actions (API): the request detail lists each request's files with their scan state; staff download a file that passed the malware scan through a link valid for 60 seconds (every download is in the audit log), move a file to the right checklist item, and delete a file. Files of an accepted item stay put until the item is reopened.
- Malware scanning: every uploaded file is scanned with ClamAV before staff can open it. Infected files, and files that are not really the PDF or photo they claim to be, are deleted and shown to the client as rejected; a clean file marks its checklist item as received. Uploads that never finished are cleaned up every hour.
- Staff notifications (API): the person assigned to a request (or everyone, when nobody is) is told when a document arrives, a file was infected, a client says they don't have a document, or a request is complete, with an unread count and mark-as-read.

## [0.3.0] - 2026-12-16  (P3 Core domain)

### Security
- Over https the session and CSRF cookies use the `__Host-` prefix, so no other subdomain can set or replace them; signing out also replaces the CSRF token.
- Staff pages are never cached: after signing out, Back no longer shows a firm's data.

### Added
- Staff pages: a dashboard with overdue, due-this-week and to-review counts and the requests that need chasing; clients (search, add, edit, archive, workspace); checklist templates (create, edit with keyboard reordering, archive); a step-by-step "New request" wizard; and a request page where staff accept or reject documents (with a note for the client), mark items not needed, reorder, add and remove items, edit or cancel the request.
- Dashboard summary (API): open, overdue and due-this-week requests, documents waiting for review and overall completion, refreshed as soon as staff change a request.
- Safety limits: request bodies over 256 KB are refused; each practice has caps on clients, templates and requests per day (much lower for demo accounts) and on how fast clients, templates and checklist items change; the audit log also records items marked not applicable, edited rejection notes, removed items, client email changes and archived clients.
- Reviewing documents (API): staff accept a received document, reject it with a note for the client, mark an item not applicable or back to missing, reorder, add and remove checklist items; the request completes on its own when everything required is in.
- Document requests (API): staff create a request for a client from a template or their own checklist, list and filter requests by status, client, due date and assignee, edit them and cancel them. Requests complete on their own once every required document is accepted or marked not applicable, and each plan limits how many clients can be chased at once.
- Checklist templates (API): staff list, create, edit (the whole checklist is replaced in one step) and archive their practice's templates; each item asks for a document type from the catalogue.
- Clients (API): staff add, search, page through, edit and archive clients, and open a client's workspace with each request's progress and whether it is overdue. Archiving a client with open requests needs explicit confirmation, which cancels them.
- Starter checklists (API): every new practice starts with its own editable copies of *UK MTD quarterly*, *UK year-end* and *General onboarding*, and `GET /doc-types` lists the document types a checklist item can ask for.

## [0.2.0] - 2026-12-15  (P2 Auth & firm)

### Added
- Staff workspace (web): a sidebar and header showing the practice, a user menu with sign-out, and a settings page where owners edit the practice's details, AI threshold and file retention, remove members, and invite or cancel invitations within their plan's seats.
- Sign-in pages (web): sign up, verify email, sign in, two-factor setup with a QR code and one-time recovery codes, password reset and accepting an invitation; staff pages send signed-out visitors to sign in.
- Firm settings, members and invitations (API): owners edit settings, invite staff within their plan's seats, and remove members; invited people create their account from the emailed link. Owners see pending invitations and can cancel one to free its seat; removing a member cancels the invitations they sent.
- Password reset (API): a 30-minute emailed link sets a new password, signs the user out everywhere and, once a day, lifts a lockout. Two-factor authentication stays on.
- Background jobs (Celery worker and beat) and the verify-email, password-reset and invitation emails, delivered to Mailpit locally and through Resend in production (T2.2).
- Firm sign-up and email verification (API). Verifying needs the emailed link and the password; signing up with an existing address changes nothing and emails its owner (T2.3).
- Sign-in, sign-out and `/auth/me` (API): server-side sessions, account lockout after repeated wrong passwords, and CSRF protection on every state-changing request (T2.4).
- Two-factor sign-in (API): authenticator-app setup with a QR code, ten single-use recovery codes, and lockout on repeated wrong codes (T2.5). Twenty wrong codes in a day lock the account for 24 hours and email the user; a sign-in that has not passed two-factor ends after 15 minutes.

## [0.1.0] - 2026-12-14  (P1 Foundation)

### Added
- Project documentation set (PRD, requirements, architecture, tech stack, design, database, API, security, AI validation, testing, deployment, roadmap, implementation plan, decisions) and Claude Code configuration (`CLAUDE.md`, `.claude/`, `.mcp.json`).
- Monorepo skeleton, root `Makefile` (`make help`), `.gitignore`, `.editorconfig`, and Claude Code guardrail hooks with tests (T0.1).
- Backend skeleton: FastAPI app factory with `GET /api/v1/healthz`, uv project, ruff/mypy/pytest config, hardened multi-stage API image (T0.2).
- Frontend skeleton: Next.js 16.5 app with design tokens, Inter font, baseline security headers, Vitest + Testing Library, Playwright config (T0.3).
- Local development stack (`make dev`): Postgres 18 with least-privilege roles, Valkey, Mailpit, hot-reloading API and web (T0.4).
- Git pre-commit hooks (`make hooks`): ruff, mypy, prettier, eslint, gitleaks secret scan, and blocks on committing `.env` files or keys (T0.5).
- Continuous integration on every PR and push to `main`: backend and frontend lint, type checks, tests and build, plus secret scanning and dependency audits (T0.6).
- Typed settings that refuse to start in production when a required secret is missing or weak (T1.1).
- Database layer: `tenant_session(firm_id)` with Postgres row-level security on every tenant table, Alembic migrations run by a dedicated owner role (T1.2).
- Consistent error responses (RFC 9457 `application/problem+json`) with a request id on every response, and structured JSON logs that redact secrets (T1.3).
- First schema migration: firms, users, memberships, sessions, auth tokens, MFA recovery codes, webhook events and an append-only audit log (T1.4).
- Test harness with per-test rollback as the application role and a schema-wide check that every tenant table enforces row-level security (T1.5).
- Readiness (`/api/v1/readyz`) and Prometheus metrics (`/api/v1/metrics`) endpoints for operations (T1.6).
- Rate limiting (sliding window in Valkey, `429` + `Retry-After`) and a short-lived JSON cache (T1.7).
- Audit service: security-relevant actions recorded in the same transaction, with action constants and secret redaction (T1.8).
- API contract pipeline: `make openapi` exports `contracts/openapi.json` and generates the typed frontend client; CI fails when they are stale (T1.9).

### Security
- The application database role cannot bypass row-level security, delete firms, or modify or delete audit history (D-27, D-28).

<!-- Template for each release:
## [0.1.0] - YYYY-MM-DD  (P1 Foundation)
### Added
### Changed
### Fixed
### Security
-->
