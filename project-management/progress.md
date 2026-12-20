# Progress

Keep this short and current. Claude Code reads it at the start of each session (and after compaction) to know where things stand.

## Current state

- **Phase:** P7 — Reports, billing, demo (P6 closed 2026-12-20; P0 only has the manual T0.7 left)
- **Current task:** none (P6 reviewed and closed 2026-12-20)
- **Next task:** T7.1; T0.7 in parallel
- **Blockers:** none
- **Live URL:** not deployed yet

## Phase status

| Phase | Status | Exit criteria met on |
|---|---|---|
| P0 Setup | doing | |
| P1 Foundation | done | 2026-12-14 (`/phase-review P1`; tag `v0.1.0`) |
| P2 Auth & firm | done | 2026-12-15 (`/phase-review P2`; tag `v0.2.0`) |
| P3 Core domain | done | 2026-12-16 (`/phase-review P3`; tag `v0.3.0`) |
| P4 Portal & uploads | done | 2026-12-18 (`/phase-review P4`) |
| P5 Email & jobs | done | 2026-12-19 (`/phase-review P5`) |
| P6 AI validation | done | 2026-12-20 (`/phase-review P6`) |
| P7 Reports, billing, demo | todo | |
| P8 Deploy & polish | todo | |

## Verified facts (from the "verify" list in `docs/decisions.md`)

| Item | Result | Date |
|---|---|---|
| Next 16 route guard file name | `proxy.ts` with named export `proxy` (`middleware.ts` deprecated) | 2026-12-13 |
| FORCE RLS applies to the table owner (database.md §4) | Yes (PG 18 docs); superusers/BYPASSRLS always bypass → definer role D-27 | 2026-12-14 |
| R2 signed Content-Length enforced? | Not settled by docs: Cloudflare documents signed `Content-Type` (mismatch → 403) but not `Content-Length`; needs the live experiment against a real bucket (T8.10). HeadObject after upload stays the authoritative size check | 2026-12-16 (docs) |
| clamav arm64 image tag | `clamav/clamav` is amd64-only; `clamav/clamav-debian:1.5` (and `1.4`, `stable`) has arm64 (`docker manifest inspect`) | 2026-12-16 |
| ClamAV 1.5.5 with our `clamd.conf` | Does not start: `LogFile /dev/stdout` is a symlink ("Too many levels of symbolic links"). Starts without that line (removed in T4.10); about 1.1 GB RAM | 2026-12-18 |
| `__Host-` cookies on `http://localhost` (D-34) | Chromium 159 (Playwright image) stores them, sends them back and lets JS read the non-HttpOnly one; Firefox and WebKit not tested here | 2026-12-16 |
| Local stack after the new `FIELD_ENCRYPTION_KEY` | API flow green on the dev stack: sign-up → Mailpit verification email (real worker) → login → MFA enrol/verify → client → request from *UK MTD quarterly* (4 items) → dashboard open 0→1 → logout → 401 | 2026-12-16 |
| Gemini model id + free-tier limits | `gemini-3.5-flash-lite` works with our schema (evaluation run, 101 documents). RPM/RPD are not published: read them in AI Studio | 2026-12-19 |
| Paddle signature header / custom_data | | |
| GitHub arm64 runners for public repos | | |
| Resend send API (docs only, no real send yet) | `User-Agent` required (403 without); `Idempotency-Key` ≤ 256 chars, kept 24 h; 429 quota names are not worth retrying | 2026-12-15 |

## Metrics to record

| Metric | Value | Date |
|---|---|---|
| AI eval (provider / prompt version): type accuracy, mismatch recall, verified precision, p95 latency | gemini-3.5-flash-lite / v1: 100 % (93/93), 97.2 % (35/36), 100 % (65/65), 4.8 s; 101 synthetic files, 0 of 4 injections verified, about $0.0006 a document at the paid price | 2026-12-19 |
| Dashboard p95 with 300 clients | 78 ms uncached through the app (300 clients, 600 requests, 6,000 items; `test_dashboard_api.py`, local testcontainers) | 2026-12-15 |
| Backend coverage (services/core) | | |
| Last restore drill (rows matched?) | | |

## Session log (newest first)

### 2026-12-20 — Phase review P6

- **Exit criteria:** evaluation targets met on Gemini; portal warning and keyboard review shown by the Playwright journey *mismatch-warning*. All must-have tests exist and pass; `docs/api.md` covers every endpoint and the contract has no drift.
- **Security review of the phase:** no Critical or High. Fixed: the Medium (only demo practices were told to use made-up documents, though every practice's files go to Gemini's free tier), the review buttons (a double click or changed files could decide something unseen), and an old report the manual workflow could upload. Known gap: a demo can get free checks by moving or deleting a file during its check. The fixes were not re-reviewed.
- **Tests:** backend 2,921 passed, 3 skipped (real clamd), 2 slow; web 272 passed; lint and types clean; *mismatch-warning*, portal-upload, request-loop and reject-loop passed. Under load one email test, many web tests and the first *mismatch-warning* run failed on timeouts; each passed when run again with the machine quiet.
- **Owner:** create the GitHub environment `ai-eval`, limit it to `main`, and only then add the key.
- **Next:** T7.1.

### 2026-12-19 — T6.6 AI evaluation

- **Done:** 101 made-up documents with labels (`evals/`), `run_eval.py` with a markdown report, `scripts/make_synthetic_docs.py`, the manual `ai-eval.yml`. The evaluation runs the production code (`ask.py`, split from `service.py`).
- **Rules fixed (owner approved):** the 7-day tolerance is only for documents of a week or less, because the statement just before the period always passed; on a sales invoice the issuer may be the client. Added after the security review: one date alone just outside the period goes to staff instead of passing.
- **Reviews:** code: one Must fix (the evaluation used a threshold of 0.8, new firms have 0.90). Security: no Critical or High; the Medium (a real document left in the folder would have been sent) is gone, because documents are drawn from code as they are sent. The fixes were not re-reviewed.
- **Checked:** Gemini paid price $0.30 in / $2.50 out per million tokens (Google's price page).
- **Tests:** 2,907 backend passed, 3 skipped (real clamd), and 2 slow; after the review fixes the 1,231 unit and AI-related tests passed again. Lint and types clean. No web change, so its tests were not rerun.
- **Result:** the owner's Gemini run met every target with prompt v1 (figures under "Metrics"). One miss: last year's P60 went to staff (`period_unknown`) instead of being flagged.
- **Next:** `/phase-review P6`. Owner, for the manual workflow: a GitHub environment `ai-eval`, `main` only, holding the key.

### 2026-12-19 — T6.5 AI results in the web app

- **Done:** AI label, reasons and "Check again" on each file; `/review` with keyboard shortcuts; "Replace file" in the portal; "Awaiting review" on the dashboard links to the queue.
- **Choices:** reasons are text instead of a tooltip (touch and keyboard users); the queue shows the first 50 items, and the rest move up; photos open in a dialog and PDFs in a tab (D-39).
- **Reviews:** code: no Must fix. Security: no Critical or High. Fixed: the Medium (a key could accept an item that slid in unseen), replacing a file could lose the old one without saying so, and `A` worked while a delete was being confirmed. The fixes were not re-reviewed.
- **Open:** replacing a file on a one-file item removes the old file first, because the API refuses a second one. Doing both in one step needs an API change (owner's decision).
- **Tests:** 271 web passed; lint and types clean. Playwright against the local stack: *mismatch-warning*, portal-upload, request-loop and reject-loop passed (the last three before a lint-only rewrite of the review page shortcuts). No backend change, so its suite was not rerun.
- **Local stack:** sign-up is limited to 5 an hour, so at most five journeys an hour (testing.md corrected). If another project holds port 6379, start with `VALKEY_HOST_PORT=6380 make dev`.
- **Next:** T6.6.

### 2026-12-19 — T6.4 AI results in the API

- **Done:** `ai_check` on each file of a request; `GET /review-queue` (items the dashboard counts as awaiting review, problems first); `POST /uploads/{id}/revalidate`; fixed warnings and a short "checking" state in the portal. The portal page already shows the warnings; the staff pages come in T6.5.
- **Choices:** a failed re-check keeps the earlier answer; a file can be re-checked once a minute; a demo check is given back whenever it leaves no result.
- **Speed:** the first queue query took 3.6 s for a firm with 600 clients (Postgres worked the queue out again per row); in two steps it takes about 0.2 s, and a slow test guards it.
- **Reviews:** code: no Must fix. Security: no Critical or High; the Medium (routes missing from the authorization matrix) and the failed re-check, both Low-cost fixes, are done. Accepted: the name warning can confirm a guessed name to whoever holds a live link (security.md §7). The fixes were not re-reviewed.
- **Tests:** 2,773 backend passed, 3 skipped (real clamd); 246 web passed; lint and types clean. The full run failed one exact-field test that lacked the new `ai_check` (updated, its file rerun) and 19 web tests while another test run loaded the machine (all passed alone).
- **Next:** T6.5.

### 2026-12-19 — T6.3 AI check pipeline

- **Done:** each clean upload, and each file moved to an item of another type, is checked by `classification.validate`: the model says what it sees, `checks.py` decides, the result is stored and staff are told of mismatches and unreadable files. No item ever changes. Nothing shows in the app yet except the notifications.
- **Choices:** no name on a document is not a mismatch; unknown dates go to staff; pages are counted, not taken from the file's claim; a PDF we cannot read is not sent; a demo check is given back when no result was stored.
- **Owner decision:** at most 60 checks an hour and 200 a day per firm; over that, staff review without a check.
- **Reviews:** security: no Critical or High; 4 Medium fixed, the fifth is the per-firm limit. Code: 3 Must fix; two (demo allowance, results with no provider) fixed, one (two results for one file) disproved with a two-connection test. The fixes were not re-reviewed.
- **Tests:** 2,721 backend passed (3 skipped, real clamd), 246 web; lint and types clean. One reminder test and 24 web tests first failed on an overloaded machine (timeouts) and passed when rerun.
- **Next:** T6.4.

### 2026-12-19 — T6.2 AI adapters

- **Done:** `integrations/llm/`: the `DocumentValidator` contract, the Gemini adapter (one request per call, fixed address, strict schema) and the fake (decides by file name); prompt v1; default model `gemini-3.5-flash-lite`; the SDK's loggers quietened. Nothing calls them yet.
- **Not done:** the optional Anthropic adapter; the manual live Gemini call (no key here).
- **Reviews:** code: no Must fix. Security: no Critical or High; 3 Medium and 4 Low fixed, the fixes not re-reviewed. Left: `anthropic` is accepted at production startup.
- **Tests:** every backend and web test passed, lint and types clean. Found: the sign-up and password-reset tests fail if run after `test_schema_identity.py` or after each other in the wrong order, because some tests leave committed rows; the normal alphabetical order passes.
- **Next:** T6.3.

### 2026-12-19 — T6.1 AI check results table

- **Done:** `classifications` (migration 0013) and `modules/classification/models.py`: one row per check, the newest counts; composite FK to `uploads`; limits on every value the model supplies except the order of the period dates. Nothing writes to it yet.
- **Owner decision (D-47):** a result stores the type the file was checked against (`expected_doc_type`), so it goes out of date when the upload moves or the item changes.
- **Reviews:** database and code: no Must fix. Security: no Critical, High or Medium; the notes for later tasks are in tasks.md.
- **Tests:** 2,528 backend passed (3 skipped, real clamd), 246 web; lint and types clean. The local dev database still needs `make migrate` (0013).
- **Next:** T6.2.

### 2026-12-19 — Phase review P5

- **Exit criteria:** all met. Playwright *request-loop* and *reject-loop* pass (also *portal-upload*, *staff-onboarding*, *smoke*); 30 days of reminders (`test_a_month_of_reminders`) and a year of a quarterly series (`test_a_year_of_a_quarterly_series_is_four_requests`) pass; demo emails are listed as suppressed (`test_demo_emails_are_listed_as_suppressed_and_preview`).
- **Checks:** 2,495 backend passed (3 skipped, real clamd), 246 web; lint and types clean. `docs/api.md` matches the contract (what is missing from it belongs to later phases or is internal); `docs/database.md` matches the models and migrations 0010 to 0012.
- **Not covered:** a real Resend send (T0.7); an automatic reminder or recurring request through the real beat and worker (tested with a simulated clock); no CI job runs the E2E journeys.
- **Next:** T6.1.

### 2026-12-19 — T5.7 Portal and upload security follow-ups

- **Done:** portal writes check their link again under a lock (`lock_live_link`); removing the replacement of a rejected file brings the rejection and its note back; client actions audited with link, visit, IP and browser; `request.cancelled` audited; sign-in ends open previews; `removable` per file in the portal; `/complete` limited per link; a 404 from storage no longer counts as deleted; a file being completed shows as "Checking…", so the page polls.
- **Choice:** the scan keeps the note of a rejected item on the `received` one, hidden from the client, instead of adding a column.
- **Reviews:** no Critical, High, Medium or Must fix. Fixed: a database error while ending a preview could fail a sign-in; a crashed `/complete` looked like a check in progress; a file filed by staff could be ignored. One rare case left (tasks.md).
- **Tests:** 2,495 backend passed (3 skipped, real clamd), 246 web; lint and types clean. Playwright *portal-upload* and *reject-loop* pass on the local stack.
- **Next:** `/phase-review P5`.

### 2026-12-19 — T5.6 Reminders and recurrence in the app

- **Done:** reminder and recurrence settings in the wizard, "Create and send" or "Save as draft", reminder settings and "Send reminder now" on the request page, its email timeline, "Repeats ..." with a stop button, the Recurring page, the practice's reminder defaults in Settings. API: `GET /requests/recurring`, `emails` on the request detail, `reminder_defaults` on `/firm`. No schema change.
- **Owner decisions (D-46):** one Recurring page for the practice; defaults in Settings now; send from the wizard; reminders keep renewing an expired link.
- **Reviews:** security: no Critical, High or Medium. Code: one Must fix (the timeline went stale after "Email a new link"), fixed.
- **Tests:** 2,470 backend passed (3 skipped, real clamd), 244 web; lint and types clean. Playwright *request-loop* (under 1 min), *reject-loop* (7 min), *portal-upload* and *staff-onboarding* pass against the local stack. On a busy machine some web tests exceed the 5 s limit: run them with `--maxWorkers=4`. Sign-up is limited to 5 an hour per IP, so repeated E2E runs get a 429.
- **Local dev database:** migrated to 0012.
- **Next:** T5.7.

### 2026-12-19 — T5.5 Outbox API and page

- **Done:** `GET /outbox`, `GET /outbox/{id}/preview`, the `/outbox` page (status filter, why an email was not sent, sandboxed preview, "Open as client"), a sidebar link. Emails meant for staff (invite, digest) are left out.
- **Behaviour:** the client's link is never shown. An email dropped before its content was fixed lists today's documents, and the page says they may have changed.
- **Reviews:** security: no Critical, High or Medium. Code: two Must fix (a preview of an email kind without a template could fail; missing preview tests), both fixed; the reason codes are now typed so they cannot drift.
- **Tests:** full backend suite passed (real clamd tests skipped), 218 web; lint and types clean. Not tested: the page in a real browser against the local stack.
- **Next:** T5.6.

### 2026-12-19 — T5.4 Recurring requests

- **Done:** `modules/recurrence` (periods, hourly scan), migration 0012, `recurrence` on `POST /requests`, `POST /requests/{id}/stop-recurrence`, staff notices when a period is blocked or delayed. API only; the web part is with T5.6.
- **Owner decisions (D-45):** sent as the period ends, with the period in the title; past the caps or plan nothing is created and it retries hourly; stopping is its own action; series pause after 90 days without a sign-in; automatic emails capped at 20 a day per firm and 40 in total.
- **Reviews:** security: 1 High, 3 Medium, 3 Low, all fixed or decided by the owner. Code and database: no Must fix.
- **Tests:** the full backend suite passed apart from the API contract check, which caught T5.5 half-written. The local dev database still needs `make migrate` (0011, 0012).

### 2026-12-19 — T5.3 Reminder engine and manual nudge

- **Done:** `modules/reminders` (schedule, scan, nudge), migration 0011 (`due_reminder_requests`), `reminders.scan_due` every 5 minutes, the `reminder` email, `POST /requests/{id}/remind`, `List-Unsubscribe`; sending or editing a request plans its next reminder.
- **Owner decisions (D-44):** past the daily caps wait for the next working day; a nudge is uncounted and restarts the interval; unsubscribe writes to the staff member.
- **Reviews:** database: no Must fix. Code: one Must fix (a reminder delayed on a Friday evening expired before Monday), fixed, without sending two on Monday. Security: no Critical/High; fixed from M1 that a refused email used up the other caps (`ratelimit.enforce_all`) and that a postponed one could be refused again; nudges are audited; long unsubscribe headers. The rest of M1 and L2 are for the owner (tasks.md).
- **Tests:** 2,347 backend passed, 3 skipped (real clamd); 213 web; lint and types clean. Not tested: a real Resend send, and the reminder through the local stack (worker, beat, Mailpit). The local dev database still needs `make migrate` (0011).
- **Next:** T5.4.

### 2026-12-19 — T5.2 Review emails

- **Done:** `item_rejected` and `request_complete` emails (`outbox/review.py`, templates); rejections combined for 5 minutes; no Reply-To for a removed member; Resend's daily quota keeps an email `queued`. No migration, API unchanged.
- **Owner decisions (D-43):** reuse the live portal link; combine rejections; past the daily caps save the review and skip the email.
- **Also:** item writes now lock the client before the request (the email's foreign key could deadlock with an archive; race test added).
- **Reviews:** code-reviewer: one Must fix (a retry could differ after a member was removed), fixed. security-reviewer: no Critical/High/Medium; fixed three Lows (rejection after an address change, note size, audit entity); the other two are noted on T5.5 and T7.4.
- **Tests:** 2,271 backend passed, 3 skipped (real clamd); 213 web; lint and types clean. Emails checked in a Mailpit container, not on the local stack; the *reject-loop* journey comes with T5.6.
- **Next:** T5.3.

### 2026-12-18 — T5.1 Email outbox

- **Done:** `email_messages` (migration 0010) and `modules/outbox`; `emails.send` and `emails.requeue_stale`; the `request_initial` email with From name and Reply-To; `send_now`; send and rotate email the link and no longer return it (web and E2E updated).
- **Owner decisions (D-42):** token derived by HMAC from the message id; stale-queue sweep with `stale_queued_emails()`.
- **Owner, 2026-12-19:** link email caps confirmed: 10 a day per address, 30 per firm, 60 in total.
- **Reviews:** no Critical; fixed the High (encoded words could put a link in the subject or From line), the cap findings, and the migration drift. Open Lows are noted on T5.2 and T5.5.
- **Tests (re-run 2026-12-19 before the commit):** 2,238 backend passed, 3 skipped (real clamd); 213 web; lint and types clean; OpenAPI unchanged; Playwright *portal-upload* with the real worker and Mailpit. Not tested: a real Resend send.
- **Next:** T5.2.

### 2026-12-18 — P4 closed

- **Owner:** the live R2 check moves to the deployment phase (now T8.10). Until then it is unverified whether R2 enforces a signed `Content-Length`; HeadObject after upload stays the size check.
- **Exit criterion:** met (T4.10–T4.12 done after the review below).
- **Tests:** no code change since the last full run: 2,213 backend (3 live-clamd skipped), 213 web; CI green on `afbdcd1`.
- **Next:** T5.1.

### 2026-12-18 — T4.12 No accept while a file is unchecked

- **Done:** `PATCH …/items/{id}` answers `409 upload_checking` (accept or not needed) when the item has a `scanning` upload or one being completed (D-41); `api.md`, OpenAPI updated. The page already shows the message.
- **Reviews:** security-reviewer: no Critical/High/Medium. Low, fixed with the owner's approval: `not_applicable` had the same gap. Low, open: during `/complete` the row says "Not finished" and the page does not poll.
- **Tests:** 2,210 backend passed, 3 skipped (real clamd); 213 web; lint and types clean.

### 2026-12-18 — T4.11 Finish failed storage deletes

- **Done:** migration 0009 (`uploads.object_deleted_at`, partial index, definer `undeleted_upload_objects()`); the hourly cleanup deletes and stamps removed uploads; `upload_object_delete_failed` now logs the upload id. Local database migrated.
- **Decisions:** D-40 (owner approved the column).
- **Reviews:** security-reviewer: no Critical/High/Medium. database-specialist: no Must fix. Applied: stamp every 50 rows with a 100 s budget, the function added to the schema test. Accepted: five permanently failing rows would hold back newer ones (D-40). Open Low: `s3compat.delete` treats a 404 as deleted, so a wrong endpoint could stamp objects that remain.
- **Tests:** 2,203 backend passed, 3 skipped (real clamd); lint and types clean; OpenAPI unchanged. Web code unchanged.
- **Next:** T4.12.

### 2026-12-18 — T4.10 clamd starts with our config

- **Done:** removed `LogFile /dev/stdout` from `infra/clamav/clamd.conf`. With the committed file mounted as CI does: `test_clamd_live.py` 3/3. The portal and EICAR journeys ran earlier the same day with the same settings.
- **CI (PR #27):** all four jobs green; `clamav` 3/3, api 2,190 passed and 3 skipped, web 213.

### 2026-12-18 — `/phase-review P4`: not closed

- **Exit criterion:** real clamd does not start with the committed `clamd.conf` (T4.10). With a scratch copy without the `LogFile` line: live tests 3/3; Playwright portal upload passed on the local stack with real clamd; a scratch EICAR upload through the portal became `infected`, and its download and preview URLs answered `409 upload_not_clean`. Clean-only reads and accept/reject with request status are covered by `test_staff_uploads_api.py` and `test_request_items_api.py`.
- **Docs:** endpoints, tables and definer functions match the code; the only documented routes not built belong to later phases. Still to verify: real R2 (T4.13).
- **Security review of `v0.3.0...HEAD`:** no Critical/High; 2 Medium (T4.11, T4.12), 7 Low (T4.14).
- **Tests:** the full suites were not re-run (no code change since T4.9: 2,190 backend, 213 web, Playwright 3/3).
- **Next:** T4.10.

### 2026-12-18 — T4.9 Web: portal, uploads, staff review, bell

- **Done:** `/p/[token]`, `/p/request`, `/p/preview`; `lib/upload.ts` (XHR PUT with progress) and `useUploadFile` (presign → PUT → complete, frees the item on failure); 5 s polling while a file is being checked; file rows on the request page (preview, download, move, delete); `ClientAccess` (send, new link, open as client); bell (30 s) and `/notifications`. API: `GET /uploads/{id}/preview-url` (audited `document.previewed`, shares the download limit), `allow_multiple` and `firm.is_demo` in the portal view. Local stack: `storage` service (moto server), so the worker can scan what the browser uploaded.
- **Decisions:** D-39 (owner). The first choice for PDFs was an unsandboxed iframe; a test showed a link in a framed PDF replaces the whole ClientFlow tab, even with a `frame-src` CSP, so PDFs open in their own tab. Accepted risk: the portal link stays in browser history on a shared computer (security.md).
- **Reviews:** code-reviewer: no Must fix (applied: dialog focus, notification paging and polling, one audited URL per click). security-reviewer: no Critical/High (applied: PDF tab, moto's open CORS off, links kept out of the Redux store, honest sign-out text; log masking for `/p/` and `/invite/` noted on T8.1).
- **Tests:** 2,190 backend tests passed, 3 skipped (real clamd); 213 web tests; Playwright 3/3 against the local stack (portal upload, onboarding, smoke).
- **Not verified:** real R2 (moto checks no signatures or expiry); previews in Safari and Firefox; axe is not installed, so no automated accessibility check yet.
- **Next:** `/phase-review P4`.

### 2026-12-18 — T4.8 Staff notifications
- **Done:** `app/modules/notifications/` (service, schemas, router; the table is from 0005): `GET /notifications` (the caller's own, newest first, cursor pages, `?unread`, `X-Unread-Count`) and `POST /notifications/read` (`ids` or `all`). Written inside the transaction of the event: clean scan on an open request, infected scan, the client's "I don't have this", request completed by staff.
- **Decisions (owner 2026-12-17):** recipients are the request's assignee, or every member when nobody is assigned; never the staff member who caused it; titles name the client and the item or request. Mine: the same unread news updates its one row instead of adding another; wrongly typed files notify nobody (the client sees "file rejected"); a failed insert rolls back its event.
- **Found while building:** inserting a notification locks the recipient's membership after the request row, the reverse of a member removal: a real deadlock, reproduced in `test_notification_race.py`. Recipients are now read `FOR KEY SHARE SKIP LOCKED`.
- **Tests:** `test_notifications_api.py`, `test_notification_race.py` (two real connections), authz matrix (2 routes), cross-tenant (list and mark-read ids).
- **Reviews:** code-reviewer (no Must fix; fall back to everyone when the assignee is leaving: done; swallowing insert errors: not adopted), security-reviewer (no Critical/High; M1 flooding by a portal client → repeated unread news is one row; L2 and retention noted on T7.4). **Open, L1:** `remove_member` locks every owner's row `FOR UPDATE`, so an owner can miss a notification raised during a removal; locking them `FOR NO KEY UPDATE` would close it, but that is existing auth code.
- **Next:** T4.9 (the e2e upload journey needs a store shared by API and worker: owner decision).

### 2026-12-17 — T4.7 Staff download, move and delete
- **Done:** `app/modules/uploads/staff.py`, `router.py`, `schemas.py`: `GET /uploads/{id}/download-url` (clean only, 60 s attachment URL with the verified type, `no-store`, audited `document.downloaded` with ids only, 120/min per firm), `PATCH /uploads/{id}` (move a clean file within its request: target received, emptied source back to `missing`, files without an item can be filed; returns the request detail), `DELETE /uploads/{id}` (any live file of an open request; frees counted storage, reopens an emptied item, objects deleted after commit). `GET /requests/{id}` now lists the request's uploads. Item delete now refuses only an accepted item with a clean file (`has_accepted_uploads` queries uploads under the item lock). Shared helpers in `uploads/service.py` made public.
- **Decisions (owner 2026-12-17):** files of an accepted item are neither moved nor deleted (`409 item_closed`); only clean files move, within the same request, with the client's per-item limits; item delete checks "accepted + clean file"; uploads list added to the request detail now (a flat `uploads` list with `item_id`, so files whose item was removed show too). Mine: the download works on closed requests, moves and deletes need an open one; downloads have their own per-firm rate.
- **Tests:** `test_staff_uploads_api.py` (download, move, delete, the detail list, moved-meanwhile races for staff move/delete and the client's delete, member removed after the session check), item-delete rule in `test_request_items_api.py`, authz matrix (3 routes), cross-tenant (3 path routes and the move body's `item_id`).
- **Reviews:** code-reviewer (no Must fix; `expires_at` taken before signing, delete no longer builds the detail, docstrings, race tests added), security-reviewer (no Critical/High; M1 the portal delete could remove a file staff had just moved to an accepted item → `409 upload_moved`, plus the same check in staff delete, which compared a refreshed ORM object with itself and never fired; L2 `no-store` on the 204). **For the owner:** L1, download audit rows are capped at 120/min per firm but the limit fails open while Valkey is down; options are fail-closed for downloads, a lower demo rate, or one audit row per user and file per minute.
- **Next:** T4.8.

### 2026-12-17 — T4.6 ClamAV scanner + scan task + expire_pending
- **Done:** `app/integrations/scanner/` (clamd `zINSTREAM` over TCP in 8 KB chunks; only a complete `stream: OK` is clean, anything else raises `ScannerError`; fake detects EICAR across chunk boundaries); `app/modules/uploads/scanning.py` (stream the final key into a spooled copy while scanning, size and magic-byte check against the declared type, PDF page count from the declared `/Count`; claim `WHERE status='scanning'`; clean → item received on a chasing request; infected/wrong type → status first, storage counter freed, then the object deleted, and a retry finishes a failed delete); `app/modules/uploads/maintenance.py` + hourly beat `uploads.expire_pending` (abandon stale pending uploads and delete both keys, re-enqueue uploads stuck in `scanning` for 30 min–1 day, sweep `*.incoming` keys older than the reservation window); migration `stuck_scanning_uploads()` definer; clamd in compose (`scan` profile) and a non-required CI `clamav` job (EICAR live test).
- **Decisions (D-38):** encrypted PDFs pass the scan as clean (no page count; P6 reports them); encrypted archives are alerted (`AlertEncryptedArchive yes`); a short read is retried, not a rejection; the fake storage is per-process, so the dev/e2e scan finds nothing (noted on T4.9). **For the owner:** confirm encrypted PDFs may be downloadable before P6 flags them (security.md §6 says "client asked for an unprotected copy"); pin the clamav image by digest (now tag only).
- **Tests:** `tests/unit/test_scanner.py`, `tests/integration/test_upload_scanning.py`, `test_clamd_live.py` (skipped without `CLAMD_TEST_HOST`; runs in CI), `stuck_scanning_uploads` schema tests, storage sweep, beat schedule. A local clamd run was not possible (the image did not start), so the live test runs in CI only.
- **Reviews:** database-specialist (its deadlock Must-fixes were invalid: the locks are already `FOR NO KEY UPDATE`; lock-order docs added), code-reviewer (verdict before delete, purged request, DB retry — fixed), security-reviewer (no Critical/High; M1 page-tree flattening → read `/Count`, M2 → encrypted archives alerted, L2 NUL-terminated reply required, L3 short read retried, L5 comment fixed; L1 digest pin, L4 sweep cursor and L6 clamd network left for T8).
- **Next:** T4.7.

### 2026-12-16 — T4.5 Presign, complete and delete uploads
- **Done:** `POST /portal/uploads` (presign a 5-min PUT to the staging key; firm row lock for exact demo cap and quota, which reserves the declared size of recent uncounted uploads; item lock for the one-file rule and 20 live files per item; 30/h per link, fail-closed), `POST /portal/uploads/{id}/complete` (claim via `completed_at`, HEAD size/type/ETag, copy pinned to the ETag, delete staging, count under the firm lock with quota, request and item re-checked, enqueue `uploads.scan` by id), `DELETE /portal/uploads/{id}` (own link only, not while accepted or being completed; frees counted storage, reopens an emptied item), `POST /portal/items/{id}/not-applicable` (missing/rejected → `na_proposed`, no task owned it). Previews are read-only (`require_client`, now in `portal/sessions.py`). `app/modules/uploads/service.py`, `app/workers/tasks/uploads.py` (enqueue only; the task is T4.6), plan limits in `app/core/plans.py`.
- **Decisions (mine, recorded under D-36):** no DB lock across storage calls (claim, then count); only `ObjectChangedError`/`ObjectNotFoundError` from copy reject the file, any other failure undoes the claim (503/500) — overrides the T4.2 note; `/complete` answers `checking` or `file_rejected`. **For the owner:** the client's N/A note replaces a staff rejection note on that item (the audit keeps only statuses); keeping both needs a separate column.
- **Tests:** `test_portal_uploads_api.py` (presign, complete, delete, N/A, races with delete/close during copy, transient storage, unexpected error, reservation, per-link rate limit), `test_portal_upload_race.py` (two real concurrent presigns), `tests/unit/test_upload_tasks.py`; authz matrix (4 `C` routes), cross-tenant (body `item_id` and the three path-id portal routes; snapshot includes uploads). `make check` green.
- **Reviews:** code-reviewer (4 Must fix: concurrent presign locks, orphan copy after a racing delete, transient copy failure, cross-tenant coverage — all fixed; Should fix: item/request re-check, import cycle, function length, `_declared` folded into the claim, coding-standards line, enqueue errors, `_reject` order — done). security-reviewer: no Critical/High; M1 (per-session limit and uncounted staging storage → per-link limit + reservation), M2, M3, L1–L3 fixed, L4 left to the owner; T4.6 carry-overs noted on its row.
- **Next:** T4.6.

### 2026-12-16 — T4.4 Portal session + portal request API
- **Done:** `POST /portal/session` (POST-only exchange, 10/min/IP fail-closed, same `404` for every unusable link, link re-checked under the request → link lock, counts the use, audit `portal.session_started`, replaces a portal cookie already in the browser), `current_portal` (same `401` for every failure, 2 h sliding capped at 12 h, previews never slide, 300/min per session), `GET /portal/request` (items in order, client/seed uploads with client states, notes only for `rejected`/`na_proposed`), `POST /portal/logout`. Staff logout and password reset delete the user's previews; a new preview ends the browser's earlier portal session. Migration 0007: `ix_portal_sessions_expires_at` + definer `expired_portal_sessions()`; hourly beat `portal.purge_expired_sessions` (D-37). Web: `/p/:path*` gets `Referrer-Policy: no-referrer` + `no-store`. Portal cookie helpers in `app.core.cookies`.
- **Decisions:** D-37 (cleanup, approved with the T4.1 review). Mine: the view shows only client and seed uploads; upload state follows the item review (`accepted` / `rejected_by_staff`); tokens over 100 chars get `422` (schema cap, nothing echoed).
- **Tests:** `test_portal_api.py` (28), authz matrix gains the `C` level (both directions), schema identity, celery beat. `make check` green.
- **Reviews:** code-reviewer, database-specialist (no Must fix in code; database.md synced; task loop moved into the service, per-firm failure isolation, real deleted count, request → link lock); security-reviewer: no Critical/High/Medium; L1 (slide re-checks expiry), L4 (preview ends the earlier session) fixed, L3 documented, L2 recorded in D-37; T8.1 note: mask `/p/<token>` in Nginx/Next access logs.
- **Next:** T4.5 (upload API).

### 2026-12-16 — T4.3 Send, rotate and preview portal links
- **Done:** `POST /requests/{id}/send` (draft → sent via `apply_status`, firm row lock + active-client re-check, due date re-checked, new link), `POST /requests/{id}/portal-link` (rotate), `POST /requests/{id}/preview-portal` (read-only staff `portal_sessions` row, 2 h, `cf_portal` cookie). `app/modules/portal/links.py` (issue/revoke/expiry/preview), `app/modules/requests/sending.py`. `cancel_requests` revokes the cancelled requests' links; a client email change revokes all the client's links; a due-date PATCH moves the live link's expiry. Audit `request.sent`, `portal.link_rotated`, `portal.preview_opened`; per-firm `links.write` 30/m. Backend only (web buttons in T4.9).
- **Decisions (owner):** the URL is returned once (`no-store`), never stored or logged, until P5's email task creates the link (note on T5.1); `send_now` moved to P5. Mine: link expiry = end of day (max(due, today) + 14 days) in the firm's time zone, so a link re-issued for an overdue request gets the full grace; rotate allowed on sent/in-progress/complete; previews allowed on drafts and complete requests, not cancelled or archived-client ones.
- **Tests:** `test_request_sending_api.py` (29: hash-only storage, old link and its sessions revoked, 409/402/422 paths, expiry in firm tz, revocation on cancel/archive/email change, token absent from audit, rate limit, link conflict → 409); new routes in the cross-tenant matrix (snapshot now includes links and sessions) and authz matrix. `make check` green (1850 backend, 162 web).
- **Reviews:** code-reviewer (doc/tracking Must-fixes done; tests added for earlier due date, audit and rate limit); security-reviewer: no Critical/High/Medium; L1 (archived client's preview → 409) fixed, L3 lock orders in database.md, L2 recorded on T4.4.
- **Next:** T4.4.

### 2026-12-16 — T4.2 Storage adapter (R2) + CORS
- **Done:** `app/integrations/storage/` — `StorageClient` contract (`presign_put`, `head`, `copy`, `presign_get`, `delete`, `stream`, `delete_prefix`), `s3compat.py` (boto3; path-style so URLs stay on the CSP's account host; `request_checksum_calculation="when_required"`; 5 s/30 s timeouts), in-memory `fake.py` with the same guards, `get_storage()` (cached; s3compat without its variables raises instead of falling back to the fake). `infra/r2/cors.json` and `cors.dev.json` (PUT only). Manual experiment `apps/api/scripts/r2_content_length_check.py`.
- **Decisions:** D-36 (owner): presigned PUTs only to `{object_key}.incoming`; `/complete` copies the checked version to the final key with `CopySourceIfMatch` and verifies the copy result's ETag, so a reused PUT URL cannot swap a scanned file. Downloads force the verified type's extension, response type and `no-store`. mypy: boto3/botocore join the existing celery `ignore_missing_imports` override (stubs would be a new dependency).
- **Verified:** botocore signs `content-length;content-type;host` into the presigned PUT (local probe). Not yet: whether R2 enforces them, honours `CopySourceIfMatch`, and the GET overrides — needs the owner's dev-bucket credentials (`decisions.md` "Items to verify"). moto 5.2.7 ignores `CopySourceIfMatch` (hence the second ETag check); moto server mode is not installed, so presigned URLs are tested by their signed parameters.
- **Reviews:** code-reviewer (Must fix: the script could not import `app`; fixed with stream closing, error-path tests, fake parity, script hardening). security-reviewer: H1 (PUT reuse) → D-36; M1, L1–L7 fixed; re-review confirms all closed; new N2/N3 fixed; N1 (stray staging objects after a late re-PUT) recorded as a T4.6 rule.
- **Tests:** `tests/unit/test_storage.py` (117: one contract run on the fake and on moto, signing, download names, every error path, stream closing). `make check` green (1791 backend, 162 web before the N2/N3 tests).
- **Next:** T4.3.

### 2026-12-16 — T4.1 Migration: portal links, portal sessions, uploads
- **Done:** migration 0006 `20261216_1016_portal_and_uploads.py` (revision 7b5374171604): `portal_links`, `portal_sessions`, `uploads` with forced RLS; `UNIQUE (firm_id, request_id, id)` on `request_items` and `portal_links`; definer functions `resolve_portal_token`, `resolve_portal_session`, `stale_pending_uploads(p_before, p_limit)`. Models in `app/modules/portal/models.py`, `app/modules/uploads/models.py`.
- **Decisions (owner, D-35):** 3-column FKs (an upload's item and link, a session's link, stay in the row's request); `portal_links.client_id` dropped (the token function returns the request's client); `object_key` CHECK instead of UNIQUE; one unrevoked link per request. After the security review: archived client → no portal; session lifetime CHECK (12 h client, 2 h preview); `uploads.link_id` for the own-uploads rule; previews read-only.
- **Reviews:** code-reviewer, database-specialist: no Must fix (applied: missing test directions, `p_limit` guard, client sessions never open drafts, comments). security-reviewer: no Critical/High; M1, M3, M4 applied with the owner; M2 (email change revokes links), L2 (session cleanup), L4 (revoke expired links too) recorded as T4.3/T4.4/T4.5 notes in `tasks.md`.
- **Tests:** `tests/integration/test_portal_uploads_schema.py` (90: RLS, cross-firm/cross-request FKs, CHECKs at their limits, cascades, all three functions); schema identity lists extended (RLS tables, cascade on firm delete, definer functions and tables). `make check` green (1677 backend, 162 web). Dev DB: upgrade, downgrade, upgrade clean.
- **Next:** T4.2.

### 2026-12-16 — `/phase-review P3`: closed
- **Tasks:** T3.1–T3.11 all done.
- **Exit criteria:** staff create a client → request from a template → see it on the dashboard ✅ (`tests/integration/test_staff_flow.py`, from a real sign-up through MFA); status-machine table tests ✅ (`tests/unit/test_request_status.py`, item moves in `test_request_items_api.py`); cross-tenant matrix ✅ (`tests/security/test_cross_tenant.py`).
- **Checks:** `make check` green on the final tree (1587 backend, 160 web); `next build` passes.
- **Docs in sync:** every contract endpoint is in `docs/api.md` (documented-only ones are P4+); every model table is in `docs/database.md`; schema identity test green. Security review not required for P3; the auth changes of T3.10 were reviewed by security-reviewer (no Critical/High).
- **Carried forward:** browser walkthrough of the staff pages (the dev key is now in `apps/api/.env`); logout of an expired session does not replace the CSRF token (Low); P4 portal cookie must use `cookie_name()`.
- **Next:** P4 Portal & uploads.

### 2026-12-16 — T3.10 P2 security follow-ups + T3.11 flow test
- **Done:** T3.11 `test_staff_flow.py` proves the P3 exit criterion through the real app (sign-up, verification link from the fake email, TOTP, client, request from a system template, dashboard and workspace). T3.10: L2 (D-34, owner approved): `__Host-cf_session`/`__Host-cf_csrf` when `APP_BASE_URL` is https, only those names read; plain names on local http; logout sets a new CSRF cookie; web reads the CSRF name from `location.protocol`, the route guard accepts either. L3: the login rehash runs after commit as `UPDATE … WHERE password_hash = :old`, best effort (a failure is logged, the login stands). L4: per-flow lock order in database.md §4. L5: the authz matrix fills every path id. L6: staff pages `Cache-Control: no-store` (STAFF_PAGES = proxy matcher, staff layout `force-dynamic`; checked against a `next build`: staff pages `no-store`, `/signup` still cached).
- **Verified:** whether Chrome accepts `__Host-` on `http://localhost` could not be tested (no browser runs here) and sources disagree, hence plain names on http.
- **Reviews:** code-reviewer (no Must fix) and security-reviewer (no Critical/High): rehash failure no longer turns a login into a 500; tests pin `APP_BASE_URL`; D-34 notes that https environments need an https `APP_BASE_URL`. Open Low: logout of an expired session does not replace the CSRF token.
- **Tests:** `test_cookie_names.py` (7), rehash race and failure tests, staff-page header tests (web 160). `make openapi` (descriptions only).
- **Next:** re-run `/phase-review P3`.

### 2026-12-16 — `/phase-review P3`: not closed
- **Tasks:** T3.1–T3.9 done; **T3.10 todo** (P2 security Lows; L2 changes the auth design, ask the owner first); **T3.11 added**.
- **Exit criteria:** status-machine table tests ✅ (`tests/unit/test_request_status.py`, item moves in `test_items_api.py`); cross-tenant matrix ✅ (`tests/security/test_cross_tenant.py`); "staff can create client → request from template → see it on dashboard" ❌ as one proof: each step is tested on its own (clients API, `test_create_copies_the_templates_items_in_order`, dashboard API, wizard unit test) but no test walks the whole path and no manual walkthrough was possible (no `FIELD_ENCRYPTION_KEY` in `apps/api/.env`) → T3.11.
- **Checks:** `make check` green (1576 backend, 146 web).
- **Docs in sync:** every contract endpoint is in `docs/api.md` (the 29 documented-only ones are P4+: send, remind, portal link, preview, report, portal, uploads, demo, outbox, billing, webhooks); every table in the models is in `docs/database.md`; schema identity test green. No P3 "verify" items. Security review not required for P3.
- **Next:** T3.10, T3.11, then re-run `/phase-review P3`.

### 2026-12-16 — T3.9 Cross-tenant test matrix
- **Done:** `tests/security/test_cross_tenant.py` (test-only, no app change). Two seeded firms (client, template, request with two items assigned to a member, invite). Firm B's owner calls each of the 14 routes with a path id on firm A's ids, with a body that would succeed there: the answer must be 404 `not_found`, identical to an id that exists nowhere, and every column of firm A's rows (and its audit count, invites) unchanged. Mixed ids (own request + foreign item and the reverse) → 404 like missing. Ids in bodies/queries: foreign `client_id`/`template_id` on create → 404 like missing; foreign assignee on create and edit → the same 422 as an unknown user; `?client_id=`/`?assigned_to=` with foreign ids → empty. Lists never contain a foreign id; the dashboard shows exact own numbers after the victim's cache entry is warm.
- **Completeness:** route ids are compared with the app's STAFF/OWNER routes (from the authz matrix); body/query ids are walked from the OpenAPI schema (`format: uuid`) and compared with `BODY_AND_QUERY_IDS`. New routes fail the suite until listed.
- **Review fixes:** code-reviewer (no Must fix): whole-row snapshots, attacker snapshot on the template test, completeness limited to firm-scoped routes, readability nits. security-reviewer (no Critical/High; no app gap found): body/query id inventory (M1), warm victim cache in the dashboard test (M2), compare create/mixed cases with missing ids, assignee on create and `?assigned_to=` covered. RLS on its own stays covered by `test_rls_enforced.py`.
- **Tests:** 32 new; `make check` green (backend 1573 before the review additions, web 146); security suite, lint and typecheck green after.
- **Next:** P3 phase review.

### 2026-12-16 — T3.8 Web: staff pages
- **Done:** `/dashboard` (stat cards, "Needs attention": sent + in-progress requests due within 7 days, two list calls merged), `/clients` (debounced search, archived toggle, cursor "Load more", add form), `/clients/[clientId]` (details, edit, requests, archive with the 409 → "cancel open requests" step), `/templates`, `/templates/new`, `/templates/[templateId]` (full-replace editor, up/down reorder, archived = read-only, archive), `/requests/new` (stepper client → checklist → dates and reminders → review; creates a draft; `?client=` preselects), `/requests/[requestId]` (summary, edit title/due/assignee, cancel, items with review actions from `lib/status.ts`, note required to reject, reorder, add, remove; uploads placeholder). `lib/status.ts` is the single status mapping (docs/design.md §5). RTK Query: request/item writes invalidate `requests`, `clients`, `dashboard` (cancel and client archive also `auth`); firm settings also `dashboard`. `zodResolver` handles nested fields (`items.2.title`), so API errors land on the item.
- **Decisions (my defaults):** no `/requests` list page (not in the plan; the dashboard, client workspace and links cover it for now); sending, recurrence, reminders-now and uploads are notes in the UI until P4/P5; ids in URLs are checked as UUIDs before calling the API.
- **Tests:** `status.test.ts` (labels, item actions table, a contract test that parses `STAFF_ITEM_MOVES` from the API source, dates in the firm's zone), `request-wizard-lib.test.ts` (one of template/items, refinements, error → step, nested resolver), `staff-core.test.tsx` (dashboard, reject needs a note, archive 409 flow, template create and item error, wizard happy path). Found and fixed: the wizard validated the hidden own-checklist items when a template was chosen.
- **Review fixes (code-reviewer, no Must fix):** reminder interval checked only while reminders are on (a hidden field could block the wizard); a failed final submit opens the step with the error; a link to an archived or missing client is dropped with a notice; note errors from the API sit on the note field; reorders wait for each other (`useItemWritePending`), are announced (`aria-live`) and keep focus on the moved item; focus moves to the confirm button, the note field and each new wizard step; firm settings also refresh request lists, and creating a request refreshes `/auth/me`; components split one per file (`ConfirmAction`, `ChecklistItemsEditor`, `ClientRows`, `WizardForm`, …). `make check` green (1544 backend, 146 web); `next build` passes.
- **Manual walkthrough: not done.** The dev API has no `FIELD_ENCRYPTION_KEY` (`apps/api/.env`, owner: `make dev-key`), so MFA enrolment returns 500 and no one can sign in on the local stack. `next build` passes.
- **Next:** T3.9 Cross-tenant test matrix.

### 2026-12-15 — T3.7 Dashboard summary + cache
- **Done:** `app/modules/dashboard` (`GET /dashboard/summary`): one statement (requests and items aggregates joined `ON true`), firm "today" from `firm_today`; cached 30 s per firm with `core/cache.get_or_set` (firm id from the session only); `invalidates_summary` decorator drops the entry after the commit of `create_request`, `update_request`, `cancel_request`, `add_item`, `update_item`, `delete_item` and `archive_client`. `slow` pytest marker registered.
- **Decisions (my defaults, not yet confirmed by the owner):** open = draft/sent/in progress (as the clients list); overdue and due-in-7-days count only sent/in-progress requests, due-in-7-days includes today and today + 7; awaiting review counts items `received` and `na_proposed`; completion % over items of sent/in-progress requests, rounded down, `null` without items.
- **Tests:** `test_dashboard_api.py` (rules table, rounding, tenant isolation, pre-MFA 403, cache TTL and staleness, Valkey down, an entry of another shape is replaced, each write path and a time zone change drop the entry, a refused write keeps it, p95 timing marked `slow`: 78 ms). Route added to the authz matrix. `make check` green (1544 backend, 102 web). Reviews: code + security, no Critical/High; fixed the matrix gap, stale-shape entries (500 → recompute) and time zone invalidation.
- **Next:** T3.8 Web (staff pages). P4/P5 writes that change request or item status (portal upload, N/A proposal, send) must use `invalidates_summary` too.

### 2026-12-15 — Abuse caps, body limit and wider audit (owner decisions)
- **Decisions (owner 2026-12-15, D-33):** took every recommendation still open from the T3.3, T3.4 and T3.6 security reviews.
- **Done:** `BodySizeLimitMiddleware` (256 KB, `413 body_too_large`, Content-Length and chunked; buffers and replays the body because FastAPI turns read errors into 400); row caps in `plans.py` (clients 5,000 / demo 50, templates 200 / demo 20; archived included, counted under the firm lock); per-firm write rates `firm_write_limit` (clients 60/min, templates 60/min, items 120/min, fail-open); audit `item.not_applicable`, `item.note_changed`, `item.removed`, `client.email_changed` (not for a case-only change), `client.archived` (cancelled request ids). Docs: api.md §1/§5/§6, security.md §1/§2/§10, FR-AUD-01, D-33.
- **Tests:** `test_hardening_api.py` (413 with length and chunked, normal bodies still pass, client cap normal/demo, demo template cap, write rate shared across a firm's sessions, item routes carry the item rate, the five audit events). `make check` green (1520 backend, 102 web).
- **Next:** T3.7 Dashboard.

### 2026-12-15 — T3.6 Items API + review actions
- **Done:** `POST /requests/{id}/items`, `PATCH`/`DELETE /requests/{id}/items/{item_id}` (S) in `requests/items.py`: add (appended, 50 max), review (accept / reject with a note / not applicable / back to missing), reorder (others shift; deferred unique), remove (refused for an accepted item, via `has_accepted_uploads`, or the last item). Every change locks the caller's membership → request → item, refuses a closed request and re-derives the request's status. Accept/reject audited. `service.load_request`/`to_detail`/`lock_member` made public; shared `check_doc_type(s)`; new `clean_note` (client-visible notes: no links, ≤ 1 blank line). `make openapi` regenerated the contract and RTK client.
- **Decisions:** my defaults, in tasks.md (review moves, audit scope, 204 on delete).
- **Reviews:** code: no Must fix; shared doc-type check, T4.7 pointer, docstring (lock order, audit scope, refetch after delete), tests for a refused review undoing a move, a move + review together, a removed member (403). Security: no Critical/High. Fixed M1 (rejection notes could carry a phishing link into P5's email → refused, blank lines collapsed), L2 (update also filters firm/request), L3 (FOR NO KEY UPDATE for edits, FOR UPDATE only to delete), L5 (another firm's item under your own request → 404, tested). Notes for T4.7/T5.2/T3.7 in tasks.md. **Open for the owner:** M2 audit of not-applicable, removal and note edits (beyond FR-AUD-01's list); L4 per-firm item-write limit.
- **Tests:** `test_request_items_api.py` (add, doc type, cap, status recompute on add/review/delete, completion on last accept, reject note + audit, accept audit, allowed and refused moves, same-status note, validation table, reorder matrix, out-of-range, delete gap/completion/refusals, closed requests ×3 routes, drafts stay drafts, item of another request, cross-firm request and item 404, removed member, links in notes); review-move unit tests; authz matrix rows. `make check` green (1507 backend, 102 web).
- **Next:** T3.7 Dashboard.

### 2026-12-15 — T3.5 Requests API, status machine, plan limits
- **Done:** `GET/POST /requests`, `GET/PATCH /requests/{id}`, `POST /requests/{id}/cancel` (S, `no-store`). Create makes a draft from a template (items copied) or ad hoc items; list by due date (keyset) with status/client/due-before/assignee filters, progress and overdue. Status machine in `requests/status.py` (`TRANSITIONS`, pure `next_status`, `apply_status`, `recompute_status`). `ACTIVE_CLIENT_LIMITS` in `plans.py`; `/auth/me` now reports `usage.active_clients`. Client errors moved to `clients/errors.py`; `clean_title` to `core/validation.py`. `make openapi` regenerated the contract and RTK client.
- **Decisions (owner 2026-12-15):** `send_now` with P4's send; `recurrence` with T5.4; active-client limit checked at create, counted as of now; exactly one of `template_id`/`items`. My defaults are listed in tasks.md.
- **Reviews:** code: no Must fix. Fixed: a request with only optional items would have completed the moment it was sent; `apply_status` refuses `cancelled` (single cancel path); date bounds; empty PATCH writes nothing. Security: H1 no cap on request creation (a demo script could fill the disk) → 500/24 h per firm, 50 for demo, counted under the firm lock (429); M1 assignee change could deadlock with member removal → memberships locked `FOR KEY SHARE` before the request (also makes `not_a_member` reliable); M2 due date capped at 2 years (portal link lifetime); L1 single cancel path; L3 creator's membership re-checked in the transaction (403). Notes for P4/T5.4/P5 in tasks.md (L2 send-time limit under the firm lock, L4 title escaping in emails).
- **Tests:** `test_request_status.py` (table-driven `next_status` and transitions, timestamps, closed requests, cancel path); `test_requests_api.py` (create ad hoc/from template, copies don't follow template edits, validation table, due date in firm time zone and bounds, assignee membership, archived client/template, cross-tenant client/template/request 404 with rows untouched, plan limit 402 incl. already-active client and non-counting statuses, `/auth/me` count, list order/paging/filters/progress/overdue/query validation, PATCH partial/nulls/due date/closed, cancel incl. idempotent and complete, empty PATCH, daily caps, removed creator, `recompute_status` on the database); authz matrix rows. `make check` green (1406 backend, 102 web).
- **Next:** T3.6 Items API.

### 2026-12-15 — T3.4 Templates API
- **Done:** `GET/POST /templates`, `GET/PUT/DELETE /templates/{id}` (S). PUT replaces the template and all its items in one transaction (row lock `FOR NO KEY UPDATE`; items get new ids). Doc types checked against the seed catalogue (`422 unknown_doc_type` per item). `409 template_name_taken`, `template_archived`, `template_limit_reached` (200 per firm, firm-row lock). DELETE archives (`204`, idempotent). `multi_line` moved to `core/validation.py`; new `raw_cap()` checks the raw length before any cleaning validator (clients, templates, sign-up names). `StaffContext` imported for typing only in `templates/service.py` (import cycle via `firms.service`). `make openapi` regenerated the contract and RTK client.
- **Decisions:** my defaults, listed in tasks.md (title rule, cap, uniqueness incl. archived).
- **Reviews:** code: Must fix `updated_at` did not change when a PUT changed only the items (fixed, tested); lock weakened to `FOR NO KEY UPDATE`; a clearer message for titles like `P60.pdf` (the API shows `Invalid value.` for `value_error`, so api.md documents the rule). Security: no Critical/High. M1 cleaning ran before the length cap (10 MB field ≈ 1–2 s CPU): fixed with `raw_cap` on every cleaned field (tested < 0.1 s). **Open for the owner:** global body-size cap (413) / Nginx limit; L1 demo template cap + write rate limit; L2 `help_text` stays plain text and out of emails.
- **Tests:** `test_templates_crud_api.py` (create, items in order, name uniqueness incl. archived and across firms, validation table, unknown doc type changes nothing, blank text → null, cap, list order/counts/archived, PUT replace, items-only PUT bumps `updated_at`, PUT conflicts leave rows untouched, archived 409, archive idempotent, cross-tenant 404 for GET/PUT/DELETE with rows untouched), `test_raw_cap.py`; authz matrix rows. `make check` green (1268 backend, 102 web).
- **Next:** T3.5 Requests API.

### 2026-12-15 — T3.3 Clients API
- **Done:** `GET/POST /clients`, `GET/PATCH /clients/{id}`, `POST /clients/{id}/archive` (S). Cursor pagination in `app/core/pagination.py` (opaque base64url JSON of `(display_name, id)`, keyset). Search by part of name or email (ILIKE, wildcards escaped). Workspace lists requests newest first with progress and overdue (firm time zone, `firms/service.py::firm_today`). `requests/service.py` holds the request rules shared with T3.5 (`OPEN_STATUSES`, `cancel_requests`, `stop_series`). `clean_name`/`one_line` moved to `core/validation.py`. `make openapi` regenerated the contract and RTK client.
- **Decisions (owner 2026-12-15):** archive with open requests → `409 client_has_open_requests` unless `cancel_open_requests`; counting rules above.
- **Reviews:** code: a 200-character name in a 4-byte script made a cursor longer than the limit (limit now 1,200, tested per script); required PATCH fields sent as `null` now `422 not_nullable` instead of silently ignored; blank notes stored as NULL; archive body optional; unique-email detection by constraint name. Security: no Critical/High. Fixed: M1 archive now deactivates the client's recurring series; M2 `cancel_requests` documented as the single cancel path; L2 NUL/lone surrogates in `q` or the cursor gave 500 → 422; L3 `no-store` on every `/clients` response; L4 full-width/ideographic dots slipped past the link check in names (NFKC fold). **Open for the owner:** M3 no per-firm cap on client creation (demo/trial abuse of disk); L1 no audit entry for client email change or archive. Info for T8: Nginx must not log query strings for `/clients` (search terms).
- **Tests:** `test_clients_api.py` (create/dedupe/validation, paging incl. same names, search, wildcards, archived filter, open counts, no-store, query validation, workspace progress/overdue in firm time zone, PATCH, null fields, conflicts, archive variants, series stop, cross-tenant 404 with row untouched), `test_pagination.py`, `test_request_rules.py`, link-check cases; authz matrix rows. `make check` green (1200 backend, 102 web).
- **Next:** T3.4 Templates API.

### 2026-12-15 — T3.2 seeds + provision firm
- **Done:** `app/seed/doc_types.json` (17 codes; `p60`, `p11d`, `vat_return` marked `GB`) and `system_templates.json` (*UK MTD quarterly*, *UK year-end*, *General onboarding*), validated by `app/seed/catalog.py` (Pydantic, same limits as the column CHECKs, item doc types must exist, cached) and loaded in `create_app()`. `templates/service.py::copy_system_templates` runs in `provision_firm`, inside the sign-up transaction. `GET /api/v1/doc-types` (S). `make openapi` regenerated the contract and RTK client.
- **Decisions:** owner 2026-12-15, D-32: seeds as JSON, not YAML (PyYAML is only a dev dependency via moto). My default, not yet confirmed by the owner: `/doc-types` returns the whole catalogue, not filtered by the firm's country.
- **Reviews:** code: no Must fix; seed-validation tests isolated per rule, item-count limits tested. Security: no Critical/High/Medium; L1 a broken seed file would have made sign-up return 500 only for unregistered addresses, fixed by loading the catalogue at startup (test: the app refuses to start); L2 security.md §2 now says a new account writes about 20 more rows.
- **Tests:** seed catalogue unit tests; new firm gets exactly the three templates with items in order, separate rows per firm; sign-up creates them; `/doc-types` in the authz matrix. `make check` green (1096 backend, 102 web).
- **Next:** T3.3 Clients API.

### 2026-12-15 — T3.1 core-domain migration (0005)
- **Done:** migration 0005 (`20261215_1621_core_domain.py`): `clients`, `checklist_templates`, `template_items`, `request_series`, `document_requests`, `request_items`, `notifications`, all RLS enabled + forced; `pg_trgm` + GIN trigram index for client search; definer `due_recurrences(p_today, p_limit)` (definer now reads `request_series`). Models in new `clients`, `templates`, `requests`, `notifications` modules (models only). Factories for every new table.
- **Decisions (owner 2026-12-15, D-31):** composite tenant FKs `(firm_id, x_id)` onto `UNIQUE (firm_id, id)` (`SET NULL (col)` keeps `firm_id`); assignee and notification recipient are FKs onto `memberships(firm_id, user_id)` (removal unassigns / deletes notifications); notifications are one row per recipient (no `user_id NULL`). Plan label "0002" corrected to 0005.
- **From reviews (no Must fix/Critical/High):** strict allow-list for `notifications.link_path` (tab/newline/`\`/`%`/dot-segment bypasses); `UNIQUE (firm_id, series_id, period_start)` + series requests must have a period; `period_order` rejects an end without a start; `p_limit` on `due_recurrences`; length caps (client email/phone/ref, `secondary_names` ≤ 10, `kind`, `expected_doc_type`, payload ≤ 4 KB); `request_items` `UNIQUE (firm_id, id)` for P4 uploads; indexes for user FKs.
- **Tests:** `test_core_domain_schema.py` (per-table RLS, cross-tenant FK matrix incl. non-member assignee/recipient, member removal, CHECK limits both sides, link_path bypasses, deferred positions, series idempotency, ON DELETE, `due_recurrences` live firms + limit); firm hard-delete covers every new table. `make check` green (1076 backend, 102 web); `make openapi` no drift.
- **Open for later:** `due_recurrences` returns series of archived clients/templates (T5.4 decides); per-user notification filtering is service-only (T3.9 matrix); `secondary_names` element length is Pydantic-only.
- **Dev DB:** volume recreated (D-27) and migrated to 0005 on 2026-12-15 (owner approved). Runs on the default ports; another local project (`semantic-gateway`) also binds 5432/6379, so stop it before `make dev` (owner stopped it 2026-12-15).
- **Next:** T3.2.

### 2026-12-15 — P2 phase review (closed)
- **Tasks:** T2.1–T2.7 all done.
- **Exit criteria:** ✅ Playwright staff-onboarding passes (throwaway compose stack + host `next dev`, browsers via the `mcr.microsoft.com/playwright` image; CI E2E comes in P4). ✅ All auth tests green: `make check` (967 backend, 102 web). ✅ No S route without MFA: authz matrix + CSRF suites (120 tests). Every must-have in testing.md §3 maps to a named test.
- **Docs in sync:** `make openapi` produced no drift; every implemented endpoint is in api.md; database.md matches the P2 migrations (0003 `mfa_last_totp_step`, 0004 `invited_by`); migration and RLS tests pass; P2 verify items (Next 16 `proxy.ts`, Resend API) recorded above.
- **Security review** of `64e18de...HEAD`: phase can close; no Critical/High/Medium. Six Lows recorded as T3.10 (L2–L6) and notes on T8.1 (L1, invite token in the path) and T8.6 (dependency audits, forwarded IPs).
- **Also:** the P1 tag `v0.1.0` had never been created; tagged `64e18de` and pushed (owner request). One web test flaked once under load; Testing Library's async wait is now 3 s.

### 2026-12-15 — T2.7 part 2: staff shell, settings, onboarding E2E
- **Done:** staff shell (`components/staff`: skip link, sidebar, header with the firm name, user menu, demo banner) around `StaffGate`; `/settings` with Practice (owners edit, staff read-only, only changed fields sent) and Members tabs (inline-confirmed remove/leave, owner-only invitations with per-row cancel). The tab lives in `?tab=` (read with `useSearchParams`). Generic `ui/Tabs` (WAI-ARIA keyboard). `make dev-key` prints a Fernet key for `apps/api/.env` (owner decision: per-developer `.env`, no key in the repo). Playwright `staff-onboarding` covers signup through invite-accept and sign-out (docs/testing.md §4).
- **Decisions (owner 2026-12-15):** per-developer `FIELD_ENCRYPTION_KEY` via `make dev-key`; the E2E fails early with a message naming it.
- **Reviews:** security-reviewer M1 (cached firm data could survive a 401 into the next user's sign-in on the same tab): StaffGate now redirects with a full page load. M2 (sign-out claimed success when it failed): it redirects only on success or 401, otherwise shows an error. Seat-changing mutations refresh `/auth/me` through `api.enhanceEndpoints` in `store/index.ts`. code-reviewer: tab state follows the URL, inline confirm manages focus (starts on Keep, returns to the trigger), per-row cancel loading, `aria-controls` only on the selected tab, and the user-menu Settings entry is a link. New tests for these (99 web tests).
- **Security re-review of the fixes:** M1 and M2 confirmed fixed, nothing new at Medium or above. Both Lows fixed: the MFA page's sign-out now also reports a failed logout, and sign-in (login, MFA verify, recovery code) invalidates `firm` as well as `auth`, so a new sign-in never reuses another user's cached firm data (102 web tests).
- **Found by the E2E:** the generated `logout` invalidates `auth`, so `/auth/me` refetched, got a 401, and the gate's "session expired" redirect overrode "signed out". `logout` no longer invalidates (the page reloads anyway). Leaving the practice skips the refresh for the same reason. Also: signup takes about 5 s on the dev stack, so `expect` waits 15 s.
- **Verified:** `make check` (967 backend, 99 web), `pnpm build`, and both E2E tests green (rerun after the re-review fixes) against a throwaway compose stack plus host `next dev`. Chromium could not start on this WSL host without `install-deps` (sudo), so it ran in the `mcr.microsoft.com/playwright` image with the host's 1.66 browsers mounted.
- **Next:** `/phase-review P2`, then T3.1.

### 2026-12-15 — T2.7 part 1: auth pages and route guard
- **Done:** UI primitives (`components/ui`: Button, TextField, SelectField, Alert), `StoreProvider`, `src/proxy.ts` (cookie-only guard on staff routes, `?next=` checked by `lib/safeNext.ts`), `(auth)` pages (login, signup, verify-email, mfa with QR + recovery codes shown once, reset with and without token, invite), minimal `(staff)` layout with `StaffGate` (`/auth/me`) and a placeholder dashboard. react-hook-form, zod 4 and lucide-react installed (already approved in tech-stack.md); zod is wired in with a local resolver instead of `@hookform/resolvers`. Token pages get `no-referrer` + `no-store` and drop the token with `history.replaceState`. Dev `/api/*` forwarding via Next rewrites (`API_INTERNAL_URL`).
- **Decisions (owner 2026-12-15):** two PRs; proxy cookie check + `/auth/me` in the shell; Next rewrites for dev `/api`.
- **Verified live** (throwaway compose project, host `next dev`): sign-up → Mailpit link → verify → login → enrol with a real TOTP code → 10 recovery codes → `/auth/me` 200 → logout. Found: the dev stack has no `FIELD_ENCRYPTION_KEY` unless `apps/api/.env` sets one, so MFA enrolment 500s out of the box (owner to decide for the E2E in PR 2). Playwright browsers could not be downloaded locally (network timeouts); E2E is PR 2.
- **Reviews:** security-reviewer: H1 open redirect (`/..//host` collapsed to `//host` after `safeNext` checked the origin) fixed and tested; M1 token pages made `force-dynamic` (Next replaces `Cache-Control` on prerendered pages); M2 dev rewrite only under `next dev`; L1 malformed tokens dropped from the URL too; L3 devtools off in production; L4 `notice=__proto__` crash; L5 QR `src` checked; L7 new packages pinned. code-reviewer: recovery codes guarded by `beforeunload` until saved, focus moves to the result heading, `StaffGate` lets a 401 win over stale data and keeps the query string in `next`, primitives cannot have their ARIA links overridden, missing branch tests added (77 web tests). T8.1/T8.6 notes added (Nginx `Referrer-Policy`, CSP `img-src data:`).
- **Next:** T2.7 PR 2 (staff shell, `/settings`, Playwright staff-onboarding).

### 2026-12-15 — T2.6 part 3: list and cancel invites
- **Done:** migration `20261215_0351` adds `auth_tokens.invited_by` (FK users `ON DELETE SET NULL`, CHECK invite-only, partial index) and a partial index of pending invites by firm; `GET /firm/invites`, `DELETE /firm/invites/{id}` (owner only, audit `member.invite_cancelled`); `invite` records the sender; removing a member cancels the invites they sent (count in the `member.removed` audit). T2.6 done.
- **Decisions:** removal locks the user row `FOR NO KEY UPDATE`: with the new FK, `FOR UPDATE` deadlocked with an owner being removed while inviting (reproduced by a 10-round two-connection test, which fails with `DeadlockDetected` under the old lock). Invites sent before this release have no sender and are not cancelled by removal (documented gap, expires within 7 days).
- **Reviews:** database-specialist: Must fix (deadlock) fixed; firm index and partial `invited_by` index added. security-reviewer: no Critical/High; L1 (owner recheck on list) and L2 (audit entity is the invite) fixed, missing tests added. code-reviewer: docs finding was stale; one `now`, extra tests added.
- **Next:** T2.7 web auth + shell.

### 2026-12-15 — T2.6 part 2: firm settings, members, invites
- **Done:** `GET/PATCH /firm`, `GET /firm/members`, `POST /firm/invites`, `DELETE /firm/members/{id}` (`modules/firms/{router,schemas,firm_settings,members}.py`) and `POST /auth/invites/accept`; `plans.STAFF_USER_LIMITS`; `sessions.revoke_for_user_in_firm`; `firms.service.confirm_owner`; `core.validation.looks_like_link`; authz matrix `O` level.
- **Decisions:** D-30 (2) and (3) implemented. Settings and member code live outside `firms/service.py` because `auth/sessions.py` imports it (cycle). Names that look like a domain are refused everywhere (sign-up too). Owner chose to ship M2 (invites not tied to their sender) as a documented gap and fix it in PR 3.
- **Tests:** 50+ firm tests incl. a two-connection race of owners removing each other and stale-owner rechecks; `make check` green (940 backend, 13 web).
- **Reviews:** code-reviewer: Must fix (a removal assertion that could not fail) fixed, plus test gaps, fail-closed plan lookup, owner checks in services, module rename. security-reviewer: no Critical/High; M1 (removed owner acting while the removal commits) fixed; M2 deferred to PR 3; L1–L6 fixed; L7 documented.
- **Next:** T2.6 PR 3, then T2.7 web auth + shell.

### 2026-12-15 — T2.6 part 1: password reset
- **Done:** `POST /auth/password/{forgot,reset}` (`modules/auth/password_reset.py`); `sessions.revoke_all_for_user`; `lockout.may_lift_by_reset`; token purposes defined once in `auth/models.py`; `service.check_password` shared.
- **Decisions:** D-30 (owner): reset keeps MFA; invite to an existing account → 409 at accept; `reminder_defaults` waits for P5; T2.6 in two PRs. After the security review, only the first reset in 24 h lifts the lockout (mailbox-only attackers otherwise get unbounded code guesses).
- **Tests:** 26 reset tests incl. a 10-round two-link race (cleans up its committed rows); `make check` green (835 backend, 13 web).
- **Reviews:** code-reviewer: no Must fix; test gaps, constants, docs fixed. security-reviewer: no Critical/High; M1 (resettable guess cap) fixed; L3 (expiry after hash) and L4 (link outliving membership) fixed; L1 (timing, documented) accepted; L2 (token in URL) → T2.7/T8 notes. Re-check: no Critical/High/Medium; a reset with nothing to lift no longer spends the day's allowance.
- **Next:** T2.6 PR 2: `GET/PATCH /firm`, members, invites, accept, remove member.

### 2026-12-15 — MFA guess caps and pre-MFA session lifetime (T2.5 follow-up)
- **Done:**
  - `lockout.count_mfa_failure`: 5 wrong codes in 15 min lock for 15 min; 20 in 24 h lock for 24 h and enqueue the new `mfa_failures` email (no token, link to `/reset`, none for demo users).
  - A lock never shortens a longer one; `auth.account_locked` records `reason` and is written only when the lock gets longer.
  - `lockout.reset_windows` empties the failure windows, for password reset.
  - `sessions.PRE_MFA_LIFETIME`: a session that has not passed MFA ends 15 min after it starts (checked in `resolve` and `rotate_after_mfa`; no schema change).
  - `emails.app_url` replaces `service._app_url`.
- **Tests:** MFA window, daily cap + email, demo user, `reset_windows`, pre-MFA expiry (incl. activity does not extend it, and the `rotate_after_mfa` check), lock arithmetic, email render. Shared-lockout test now uses 6 passwords + 4 codes.
- **Reviews:** code and security reviewers: no Must-fix, Critical or High. Fixed: M1 (reset left the windows full → `reset_windows`, which logs and returns on a Valkey outage), demo test, duplicate lock events (one timestamp per failure), email wording, docstrings.
- **Tests total:** 798 backend, 13 web; `make check` green.
- **Follow-ups:** **T2.6** call `clear` + `reset_windows` on reset; make `/reset` work without a token (the email links there).

### 2026-12-15 — T2.5 TOTP MFA, recovery codes, authz matrix
- **Done:**
  - `POST /auth/mfa/{enroll,verify,recover}` (`modules/auth/mfa.py`); passing MFA rotates the session and CSRF tokens.
  - `modules/auth/lockout.py`: wrong codes and wrong passwords count toward one lockout.
  - Migration 0003: `users.mfa_last_totp_step` (owner approved), so a code works once.
  - `tests/security/test_authz_matrix.py`: every route needs a declared access level.
- **Decision:** recovery codes are HMAC-SHA256 keyed from `SECRET_KEY`, which closes the T1.4 follow-up on their hashing.
- **Tests:** 783 backend (incl. a two-connection replay race), 13 web, `make check` green. Live compose run of enrol → verify → replay refused → recover; no secrets in logs.
- **Reviews:** code, security and database reviewers: no Must fix, Critical or High. Fixed: recovery-code hashing, lock check on enroll, weak matrix assertions, untested rate limit, audit and lock-expiry paths, replay race test.
- **Open for the owner:**
  - Both options done: 24 h cap on wrong codes plus an email, and 15-minute pre-MFA sessions (see the entry above).
- **Follow-ups:**
  - **Local dev:** `FIELD_ENCRYPTION_KEY` must be set in `apps/api/.env`, or enrolment fails with a 500.
  - **T2.6:** password reset removes MFA and recovery codes where intended; lock the `users` row before touching `sessions` (`database.md` §4).
  - **Demo mode (P7):** refuse demo users in `enroll` and verification.
  - **No self-service recovery** for a user who loses both the authenticator and the codes.

### 2026-12-15 — T2.4 Login, sessions, CSRF, logout, me
- **Done:**
  - `core/csrf.py`: double-submit check on every non-GET of the app; `GET /auth/csrf`.
  - `modules/auth/login.py` (generic 401, lockout after 10 failures in 15 min) and `sessions.py` (12 h idle, 7 d absolute, `last_seen_at` once a minute).
  - `core/deps.py`: `current_session`, `current_staff`, `require_owner`, 300/min per session.
  - `POST /auth/login`, `POST /auth/logout`, `GET /auth/me`. No migration, no new dependency.
- **Decision (owner):** logout also works before MFA.
- **Tests:** 722 backend, 13 web, `make check` green. Live compose run: CSRF refused without the header, unverified login 401, `/me` needs MFA, logout ends the session, no password or token in logs.
- **Reviews:** code-reviewer: no Must fix. security-reviewer: no Critical, High or Medium. Fixed: rehash race and timing, audit growth while locked, old session left alive on re-login, token in `repr`, untested branches, CSRF test now built from the app's routes.
- **Follow-ups:**
  - **T2.5:** MFA routes depend on `current_session`; verify sets `mfa_verified` and rotates the token; authz matrix lists public, PM and S routes.
  - **T2.6:** password reset clears `locked_until` **and** the `auth.login_failure` Valkey window, and revokes sessions.
  - **T2.7:** call `GET /auth/csrf` before the first POST.
  - **T8 (before first deploy):** per-IP limits in front of `/api/v1/auth/*` (`/auth/csrf` and unknown-session lookups have none); trust the proxy for client IPs.
  - **Accepted:** a known address costs a few more database writes than an unknown one on a failed login.

### 2026-12-15 — T2.3 Signup + email verification
- **Done:**
  - `POST /auth/signup` (202, no body) and `POST /auth/verify-email` (204): `modules/auth/{router,service,schemas}.py`, `modules/firms/service.py` (slug, trial firm, owner membership), `core/{plans,validation}.py`.
  - Fourth email, "you already have an account".
- **Decisions (owner):** a repeat sign-up emails the account owner and changes nothing; verifying takes the link **and** the sign-up password.
- **Tests:** 659 backend, 13 web, `make check` green. Live compose run of signup → verify: wrong and missing password refused, link single use, no token or password in logs.
- **Reviews:** code-reviewer and security-reviewer: no Critical. Fixed: High (account pre-hijacking), per-email limit bypass with `İ`, deadlock between two live links, refused passwords using up the quota. The password-on-verify fix was not sent back to the reviewers.
- **Follow-ups:**
  - **T2.4:** CSRF covers signup and verify; unverified accounts get the same generic 401 and no session.
  - **T2.5:** authz matrix lists these two public routes.
  - **T2.6:** reset marks the email verified, removes MFA and recovery codes, revokes sessions and tokens, deals with members or invites added by whoever registered the address; refuse domain-like names in invite mail.
  - **T2.7:** verify page needs a password field and posts only on button press (`design.md`).
  - **T3.2:** copy seed templates in `provision_firm`.
  - **T8:** timeout on the argon2 slot and a Cloudflare rule on `/api/v1/auth/*`; no query strings in Nginx logs.

### 2026-12-15 — T2.2 Celery + system emails
- **Done:**
  - `app/workers/celery_app.py`: queues `default`/`emails`/`ai`, JSON only, no result backend, `acks_late` for `classification.validate` only, empty beat schedule, settings read lazily, workers keep the structlog scrubber.
  - `app/integrations/email/`: `smtp.py`, `resend.py` (standard library, no new dependency), `fake.py`, Jinja templates for verify, reset and invite.
  - `app/modules/auth/emails.py` (validates and renders) and task `emails.send_auth_email` (5 retries, 10–160 s; the message expires with its link).
  - `worker` and `beat` in `compose.dev.yml`.
- **For callers (T2.3/T2.6):** call `enqueue_auth_email(kind, to, context)` after commit. It returns False, without raising, if the broker is down.
- **Tests:** 596 backend tests, 13 web. Mailpit delivery test (testcontainers, eager). Compose check: delivery, retry after Mailpit was stopped, `inspect scheduled` redacted, no token or address in logs.
- **Reviews:** code-reviewer and security-reviewer: no Critical. Fixed: High/Must-fix (`celery inspect` showed raw arguments), single-use tokens in URL paths now scrubbed from logs, Resend 408/429 retried, broker outage no longer raises, stricter recipient and name checks, secrets kept out of adapter errors, `beat` gets only broker settings.
- **Follow-ups:**
  - **T2.3:** leave `firm_name` out of the verify email (anyone can sign up with another person's address); reject URLs in names; rate-limit per recipient.
  - **T2.3/T2.6:** demo users must be blocked before enqueueing (the task has no demo check).
  - **T8 (before first deploy):** Valkey password/ACL and network isolation (`security.md` §10).
  - **Owner decision (optional):** encrypt the queued arguments with Fernet, so Valkey and its AOF hold no readable link.
  - **After T0.7:** one real Resend send to confirm the adapter.
- **Next:** T2.3 Signup + email verification.

### 2026-12-15 — T2.1 Security primitives
- **Merged before this:** P1 close as PR #14 (`64e18de`). Tag `v0.1.0` suggested to the owner.
- **Done:** `app/core/security.py`:
  - `password_problems`: length, Unicode, a 56k common list (NFKC + case-folded), repeated characters, email resemblance.
  - `hash_password`/`verify_password`: argon2id defaults; at most 2 concurrent hashes; a dummy verify for a missing hash or an unusable password.
  - `password_needs_rehash`.
  - `new_token`/`hash_token`: surrogate-safe. `constant_time_equals`.
  - TOTP: secret, provisioning URI, `verify_totp` (returns the step; timezone-aware times only; ASCII digits only).
  - `qr_svg_data_uri`: segno.
  - Fernet `encrypt_field`/`decrypt_field`, plus `new_field_encryption_key`.
  - `app/core/data/common_passwords.txt.gz`, with source, build steps and the MIT licence in its README.
  - Docs: `security.md` §2.
- **Decisions:**
  - The password list grew from 10k to 56k entries: every 12–128-character entry of the SecLists top 1M was added, because the top 10k alone blocked only 10 passwords that the length rule allows. It is gzipped, because the plain list is over the 500 KB file limit.
  - Fernet kept over AES-256-GCM.
  - At most 2 concurrent argon2 hashes per process.
- **Tests:** 49 unit tests for security, 502 backend tests in total.
- **Reviews:**
  - code-reviewer: no Must-fix. Applied: UTC default, NFKC, email containment, docstrings, lazy dummy hash, spy instead of timing test, QR assertions, README count and licence.
  - security-reviewer: no Critical or High. Applied: M1 (concurrency cap), M2 (larger list, repeated characters), L4 (surrogates), L5 (naive datetime), L6 (rehash on a corrupt hash).
- **Follow-ups:**
  - **T2.5:** `users.mfa_last_totp_step` column (data-model change, ask the owner), atomic replay check, MFA verify rate limit, and failures counting toward lockout (M3).
  - **Later:** Fernet key rotation with MultiFernet (L7).
  - **T2.3/T2.4:** rate limits before hashing; token shape validated at the Pydantic boundary (`^[A-Za-z0-9_-]{43}$`).
- **Next:** T2.2 Celery + system emails.

### 2026-12-14 — P1 exit review (`/phase-review P1`)
- **Tasks:** T1.1–T1.9 all `done`.
- **Exit criteria** (evidence on `main` `24a0e9e`: `make check` green with 453 backend and 13 web tests; the criterion tests run alone give 86 passed):
  - ✅ Migration 0001 applies and reverts: `tests/integration/test_migrations.py::test_upgrade_downgrade_upgrade`.
  - ✅ The schema test proves RLS is forced: `tests/security/test_rls_enforced.py::test_every_tenant_table_has_rls_enabled_and_forced`, plus its negative guard and the policy, definer and view checks.
  - ✅ `/healthz`, `/readyz` and `/metrics` work: `test_health_api.py` and `test_ops_api.py`, against real Postgres 18 and Valkey 9 containers.
  - ✅ Error shape test: `test_errors_api.py` (RFC 9457 problem+json, request id, Retry-After).
  - ✅ `make openapi` produces `contracts/openapi.json` and `generated.ts`, and the CI drift check works: `test_openapi_export.py`, plus the drift proof on PR #13 (`2ed0efb` failed, revert `5d04622` green).
- **Must-have tests (testing.md §3, P1):**
  - health/readiness ✅
  - RFC 9457 shape ✅
  - request-id propagation ✅ (`test_errors_api.py::test_request_id_*`)
  - `tenant_session` sets the setting ✅ (`test_db_session.py::test_tenant_session_sets_current_firm`)
  - RLS schema test ✅
- **Docs in sync:**
  - Contract paths are all in `api.md` (readyz and metrics are documented but excluded from the contract on purpose).
  - The eight model tables match `database.md` column for column.
  - The P1 verify item (FORCE RLS on PG 18) is verified and ticked in `decisions.md`.
- **Not run:** `make e2e`, because no P1 criterion needs it. The skill requires no security review for P1; each P1 task had its own security review.
- **Released:** `changelog.md` 0.1.0.

### 2026-12-14 — T1.9 Contract pipeline
- **Merged before this:** T1.8 as PR #12 (squash `36e1d72`), CI green on the PR and on `main`.
- **Done:**
  - `apps/api/scripts/export_openapi.py`: clears the settings env and pins `APP_ENV=test`, sorts keys; output is byte-stable.
  - `apps/web/openapi-config.mjs`: hooks on, OpenAPI tags as tag types.
  - `make openapi`: produces `contracts/openapi.json` and `src/lib/api/generated.ts`.
  - `src/lib/api/baseApi.ts`:
    - `baseUrl ""`, because contract paths include `/api/v1`;
    - `credentials: "same-origin"`;
    - CSRF header from the `cf_csrf` cookie;
    - `browserOnly` guard.
  - `src/store/index.ts`: `makeStore()` per request, plus typed hooks.
  - CI `web` job: `make openapi` + `git diff --exit-code`.
  - Docs: api.md, tech-stack.md, folder-structure.md, deployment.md §6, implementation-plan T1.9, decisions D-29 (PROPOSED).
- **Decisions (D-29, approved by the owner 2026-12-14):**
  - `react-redux` added.
  - `.mjs` codegen config.
  - Empty `baseUrl` with `same-origin`.
  - Drift check inside the `web` job.
  - Exact pins.
  - pnpm "skills" approval for `@reduxjs/toolkit` left unapproved.
- **Process miss:** `react-redux` was installed before asking the owner (CLAUDE.md §6). It was held unmerged until the owner approved D-29.
- **Tests:**
  - 453 backend: the export is byte-identical under a polluted env; problem+json kept, operationIds, internal routes excluded; the committed contract is current.
  - 13 web: cookie parsing; CSRF header; exact request URL, credentials and header through the real store; server-render guard.
- **Reviews:**
  - code-reviewer: no Must-fix. Applied: D-29, exact pins, same-origin, comments, stderr in test.
  - security-reviewer: no Critical, High or Medium. Applied L1 (`browserOnly`).
- **Follow-ups:**
  - **T2.4:** `__Host-cf_csrf` cookie, or a session-bound token (security L2).
  - **T2.7:** create the store once per browser session with `useRef` and keep the `setupListeners` unsubscribe (L3).
  - **Server:** CSRF test iterating all routes (§11).
- **Drift check proven on PR #13:** `2ed0efb` edited `contracts/openapi.json` by hand. CI failed in `web` ("OpenAPI contract drift" step) and in `api` (`test_committed_contract_is_up_to_date`). The revert `5d04622` is green again.
- **Next:** P1 exit review (`/phase-review P1`).

### 2026-12-14 — T1.8 Audit service
- **Merged before this:** T1.7 as PR #11 (squash `b672aad`), CI green on the PR and on `main`.
- **Done:**
  - `app/modules/audit/actions.py`: `AuditAction` StrEnum (FR-AUD-01 actions for P2–P7).
  - `app/modules/audit/service.py::record(db, firm_id, actor, action, entity, *, metadata, request_meta)`:
    - Adds the event in the caller's `tenant_session` and flushes, so errors surface at the call site.
    - Refuses a session scoped to another firm, or a system session.
    - Takes `Actor.user/client/SYSTEM` and `Entity(type, id)`, both validated.
  - Metadata safety net:
    - Secret-looking keys are stored as `[redacted]`. The log key list is reused, but `mfa`/`auth` are allowed, except `mfa_code`/`auth_key`.
    - Inside string values, URL query strings, DSN passwords and `token=` values are redacted (`logging.redact_secrets_in_text`). Emails are kept.
    - Keys must be strings and datetimes timezone-aware; nesting ≤ 4; ≤ 4 KB, and oversized strings fail before the regexes run.
  - `core/request_context.RequestMeta`: IP validated; user agent stripped of Unicode Cc/Cf/Zl/Zp characters and cut to 512.
  - `core/deps.request_meta`; `core/db.session_firm_id`.
  - Docs: `security.md` §2/§11, `database.md` (action example).
- **Decisions:**
  - Invalid metadata raises and rolls back the change: it is a programming error.
  - Audit metadata keeps emails, unlike logs.
- **Tests:** 450 backend: every field stored; system defaults; rollback together with the change; key and in-string redaction; audit-context keys kept; invalid metadata (size, depth, NaN, type, non-string key, naive datetime); request-meta normalisation; cross-firm session refused; RLS for writes and reads; UPDATE/DELETE/TRUNCATE denied; app role holds exactly SELECT+INSERT.
- **Reviews:**
  - code-reviewer: no Must-fix. Should-fix 1–3 and the nits applied.
  - security-reviewer: no Critical, High or Medium. L1–L4 applied: privilege test, `mfa_code`/`auth_key`, length check before the regexes, Unicode stripping.
- **Follow-ups:**
  - **P2–P4:** one test per `AuditAction` asserting the event is written. Actors come only from `current_staff`/`current_portal` (add this to coding-standards). Routers must not turn `record` ValueError/TypeError into leaky 500s.
  - **T8:** test that two forwarded clients store different audit IPs.
  - **P7:** audit retention period, or IP truncation for old events (security.md §9).
- **Next:** T1.9 Contract pipeline.

### 2026-12-14 — T1.7 Rate limiting + cache (Valkey)
- **Merged before this:** T1.6 as PR #10 (squash `64cd0a6`), CI green on the PR and on `main`.
- **Done:**
  - `app/core/ratelimit.py` (no FastAPI):
    - `parse_rate("10/15m")`.
    - Sliding window: a sorted set updated by an atomic Lua script, timed by Valkey `TIME`. Refused hits are not recorded. `Retry-After` stays correct after a limit is lowered.
    - Keys are `rl:{scope}:{HMAC-SHA256}`, with the key derived from `SECRET_KEY`.
    - `identity(*parts)` normalises the parts and JSON-joins them.
    - `enforce(..., fail_open=False)`: over the limit → 429 + `Retry-After`; Valkey down → 503, unless `fail_open`.
  - `app/core/deps.py`:
    - `client_ip` (IPv6 → /64; IPv4-mapped → IPv4).
    - `rate_limit(scope, rate, key=, fail_open=)`. A `None` key falls back to the client IP. Scope and rate are validated at import.
  - `app/core/cache.py`:
    - `get_or_set(key, ttl, fn, *, firm_id)` and `invalidate(*keys, firm_id)`.
    - Entries live under `cache:global:` or `cache:firm:{id}:`. Values are JSON, round-tripped on a miss too. TTL ≤ 1 h.
    - Fails open, and keys are never logged.
  - Shared `unreachable_valkey` fixture in conftest.
  - Docs: `api.md` §5, `architecture.md`, `security.md` §10/§11, `folder-structure.md`.
- **Decisions:**
  - Limits fail closed by default; only the default per-session API limit will be `fail_open`.
  - The client IP comes only from `request.client.host`, with proxy trust in uvicorn (T8).
- **Tests:** 410 backend: parsing, IPv6 bucketing, HMAC keys, sliding, refused hits not recorded, lowered limit, Valkey clock, 5-thread concurrency, 429/503 over HTTP, `None` key fallback, fail-open, cache hit/miss shape, firm namespacing, corrupt-entry repair, non-JSON values rejected, Valkey down.
- **Reviews:**
  - code-reviewer: no Must-fix. Applied: FastAPI split out to `deps.py`, `fail_open`, consistent return shape, required `firm_id`.
  - security-reviewer: no Critical or High. Applied: M1 (IPv6 /64), M2 (`None` key no longer skips), and L1–L8: HMAC, `identity()`, `fail_open`, Valkey clock, retry-after after a lowered limit, firm-scoped cache, no access decisions cached and TTL ≤ 1 h, keys not logged.
  - Not done: register the Lua script once per client (minor overhead); no stampede lock (documented).
- **Follow-ups:**
  - **T8:** uvicorn `--forwarded-allow-ips` = Nginx only; Nginx `set_real_ip_from` limited to Cloudflare ranges; Valkey `maxmemory-policy noeviction`.
  - **T2.3/T2.4:** login runs `enforce` per IP, then per `identity(ip, email)`. The default per-session limit is keyed on the resolved session id, with `fail_open=True`.
- **Next:** T1.8 Audit service.

### 2026-12-14 — T1.6 `/readyz`, `/metrics`
- Merged before this: T1.5 as PR #9 (squash `8f55384`), CI green on the PR and `main`.
- Done: `app/core/ops.py` (ops router moved out of `main.py`): `/healthz`; `/readyz` (`SELECT 1` as the app with `statement_timeout 2s`, Valkey `PING`; `503` problem `upstream_unavailable`, failing check logged by exception type only); `/metrics`. Both internal endpoints out of OpenAPI and access log. `app/core/metrics.py`: `http_request_duration_seconds` (method ∈ known set or `OTHER`, route **name**, status or `aborted`) and `http_request_errors_total` (5xx + aborted), recorded by `RequestContextMiddleware` (never fails the request: `metrics_failed` logged); multiprocess-aware via `PROMETHEUS_MULTIPROC_DIR`. `app/core/valkey.py` (cached client, 2 s timeouts). Engine `connect_timeout 5s`. Docs: `api.md` §4, `architecture.md` §11, `deployment.md` §8, `security.md` §11, `folder-structure.md`.
- Decisions: route label = route name, because FastAPI 0.168 includes routers lazily and `scope["route"].path` lacks the prefix. Container healthcheck stays on `/healthz`; `/readyz` gates deploys.
- Tests: 336 backend (readiness ok / no DB / unreachable Valkey < 3 s; labels, unmatched, unknown methods, 5xx and mid-stream abort counted, metrics failure isolated, two-process multiprocess aggregation, OpenAPI exclusion, quiet logs). Fixed `migrated_database` reading stale cached settings.
- Reviews: code-reviewer Must-fix 1 (mid-stream abort recorded as 200) and 2 (metrics exception could replace the response) fixed; Should-fix 3–7 and nits applied. Not done (by design, T8): in-app guard for `/metrics` — Nginx deny is a launch checklist item.
- Follow-ups: **T8:** compose.prod `PROMETHEUS_MULTIPROC_DIR` tmpfs on api only, `--workers 2 --no-access-log`, Nginx deny for metrics/readyz.
- Next: T1.7 Rate limiting + cache.

### 2026-12-14 — T1.5 Test harness + RLS schema test
- Merged before this: D-28 revoke firm DELETE as PR #8 (squash `c6fe090`), CI green on the PR and `main`.
- Done: `app/core/db.py::make_sessionmaker(bind, **options)` (listener reused by tests). `tests/conftest.py`: `migrated_database` once per session, `app_engine`, **`db`** (per-test rollback: session helpers join one outer transaction as `clientflow_app` via `create_savepoint`; mechanism `tests.support.rolled_back_sessions`), `superuser_db`, `valkey` (session `valkey/valkey:9` with password) + `valkey_client` (flushed, sets `VALKEY_URL`). `tests/factories.py` (`make_firm`, `make_user`, `make_membership`, `make_staff`, `make_staff_session`, `make_audit_event`, `new_token_hash`); `test_schema_identity.py` moved onto factories + `db`. `tests/security/test_rls_enforced.py`: every `firm_id` table (allow-list `sessions`, `auth_tokens`) + `firms` has RLS enabled + forced and exactly the helper policy; only the definer bypasses RLS (no login, no CREATE on schema/database, owns no relations); every SECURITY DEFINER function locked down; app cannot CREATE/TEMP; only `public` schema; views must be `security_invoker`; a negative test proves the guard catches missing/unforced RLS. Docs: `testing.md` §2, `database.md` §5.
- Tests: 320 backend; `make check` green.
- Reviews: code-reviewer no Must-fix; Should-fix 1–4 (deferred-constraint caveat, robust `get_sessionmaker` patch with `cache_clear`, self-contained rollback test, guard against other schemas/views/partitioned tables) and nits applied.
- Follow-ups: tests for DEFERRABLE `position` constraints use `migrated_app` (P3); `/readyz` (T1.6) uses `get_engine()` directly — test it with `migrated_app`.
- Next: T1.6 Ops endpoints.

### 2026-12-14 — D-28 revoke firm DELETE (follow-up to T1.4)
- Merged before this: T1.4 as PR #7 (squash `4353e94`), CI green on the PR and `main`.
- Done: migration `20261214_0151_revoke_firm_delete` (0002): `REVOKE DELETE ON firms FROM clientflow_app` (downgrade re-grants). Fixed `alembic.ini` `prepend_sys_path` to include `alembic/`: `alembic revision`/`history` load every migration before `env.py` runs, and 0001 imports `helpers` (the CLI was broken since T1.4). Docs: D-28, `database.md` §3.2/§4/§5, `security.md` §2.
- Tests: app DELETE on firms → permission denied; hard delete (superuser as the stand-in maintenance path) cascades; `alembic history` in a subprocess without the pytest path (fails without the fix).
- Next: T1.5 Test harness.

### 2026-12-14 — T1.4 Migration 0001 (identity, firms, audit) + definer functions
- Merged before this: T1.3 as PR #6 (squash `6305b69`), CI green on the PR and `main`.
- Done: models `app/modules/auth/models.py` (`User`, `StaffSession`, `AuthToken`, `MfaRecoveryCode`), `firms/models.py` (`Firm`, `Membership`), `webhooks/models.py`, `audit/models.py` (`metadata_` attribute), registry `app/models.py` (loaded by `env.py`); `Base.type_annotation_map` (str → text, datetime → timestamptz), `check_in()`. Migration `20261214_0137_identity_firms_audit` (autogenerated draft, reviewed): citext (`helpers/extensions.py`), the 8 tables per `database.md`, RLS on `firms` (id), `memberships`, `audit_events`; app loses UPDATE/DELETE on `audit_events`, its sequence rights, DELETE on `webhook_events`; definer SELECT on `sessions`, `memberships`, `firms`; `resolve_session` (live, member, live/unexpired-demo firm) and `memberships_for_user` (non-deleted firms). Extra CHECKs: token hashes 32 bytes, `user_agent` ≤ 512, slug format, `auth_tokens` fields per purpose. Fixtures `migrated_database` (module) / `migrated_app`; `alembic_config()` in `tests/support.py`. Docs: `database.md` §1/§3/§4/§5, `security.md` §2, `testing.md` §2, `folder-structure.md`.
- Tests: 302 backend. Drift test (columns, types, indexes, uniques, FKs, server defaults) + CHECK-name comparison; RLS flags per table; definer lockdown and minimal grants; firm/membership isolation and WITH CHECK; `memberships_for_user`; `resolve_session` (revoked, expired, deleted firm, removed member, expired demo); citext uniqueness; audit append-only, cross-firm insert, actor check, no `nextval`; auth token shapes; webhook idempotency/no delete; user and firm delete cascades; upgrade/downgrade/upgrade. `make check` green.
- Reviews: database-specialist, code-reviewer, security-reviewer — no Must-fix/Critical/High; Should-fix and M2, L1, L2, L4, L5 applied.
- Decision M1 (owner, 2026-12-14): revoke DELETE on `firms` from the app → D-28, migration 0002 (separate PR). P7 adds the hard-delete maintenance path.
- Follow-ups: **T1.5:** move `_new_firm`/`_new_user`/… from `test_schema_identity.py` into `factories.py`; per-test rollback. **T2.5:** recovery-code hashing (argon2id or HMAC-SHA256 with `SECRET_KEY`, not bare SHA-256), record in `security.md` §2. **T2.x:** `remove_member` revokes the user's sessions; truncate `user_agent` to 512; settings schemas `extra="forbid"` so `is_demo`/`plan_code`/usage counters can't be mass-assigned (column grants later if needed). **P7:** webhook payload retention purge; indexes on `sessions.firm_id`, `auth_tokens.user_id/firm_id` with demo cleanup.
- Next: T1.5 Test harness.

### 2026-12-14 — T1.3 RFC 9457 errors, structlog, request id
- Merged before this: T1.2 as PR #5 (squash `5d669d2`), CI green on the PR and on `main`.
- Done: `app/core/errors.py` — `Problem`/`FieldError` models, domain exceptions (`NotFoundError`, `ConflictError`, `PlanLimitExceededError(limit)`, `RateLimitedError(retry_after_seconds)` → `Retry-After`, `UnauthenticatedError`, `MfaRequiredError`, `CsrfFailedError`, `ForbiddenError`, `ValidationFailedError(errors)`, `UpstreamUnavailableError`), handlers for domain errors, request validation (field path, type, capped message; never the input; custom validator messages replaced by `Invalid value.`) and Starlette HTTP errors (`method_not_allowed` keeps `Allow`; other codes `http_error`; nonstandard → 400/500; 5xx logged). OpenAPI documents `Problem` as `application/problem+json` for 422/500 on every route (no `HTTPValidationError`). `app/core/request_context.py` (strict `X-Request-ID` acceptance, else `req_<uuid7 hex>`; contextvar). `app/core/middleware.py` — pure ASGI `RequestContextMiddleware`: request id on every response incl. the last-resort 500 (`internal_error`, logged as `unhandled_error`), one `request_finished` line (method, path without query, status, `aborted`, duration; healthz excluded). `app/core/logging.py` — structlog JSON, stdlib loggers (uvicorn, SQLAlchemy, httpx) through the same pipeline, `uvicorn.access` silenced, scrub processor (key segments incl. camelCase, free-text rules for URL queries/Bearer/`secret=value`/DSN passwords/Pydantic input, email masking, models/dataclasses). `create_app` wires it all; docs/OpenAPI off in production. Image CMDs `--no-access-log`. Docs: `api.md` §1–2, `architecture.md` §11, `security.md` §9, `coding-standards.md` (Error suffix), `deployment.md` §5.
- Decisions: exception names end in `Error` (ruff N818 kept, coding-standards updated). Request id is client-controlled until Nginx overwrites it — recorded in `api.md`/`deployment.md` §5 for T8.
- Tests: 270 backend (unit: request id, scrubber keys/negatives/free text/models/emails, stdlib JSON, idempotent config, access lines dropped; integration: every domain error, validation without echo, custom validator, 404/405/OPTIONS, `http_error` fallbacks, 500 with upstream id, request id inside sync endpoints and reset afterwards, aborted streaming response, access log without query, healthz quiet, production docs off, OpenAPI media type). `make check` green. Runtime image smoke: problem+json 404 with `X-Request-ID`, all log lines JSON, no query string logged.
- Reviews: code-reviewer no Must-fix (Should-fix 1–5 and nits applied). security-reviewer no Critical/High; M1–M4, L1–L6 fixed; L4 (Nginx `X-Request-ID`) documented for T8.
- Follow-ups: **T8:** Nginx `proxy_set_header X-Request-ID $request_id;` and keep `--no-access-log` in `compose.prod.yml`; `LOG_LEVEL` setting if needed (TODO T8.5). **T1.9:** OpenAPI export must keep the `install_problem_openapi` post-processing (it uses `app.openapi()`).
- Next: T1.4 Migration 0001 (identity, firms, audit) + definer functions.

### 2026-12-14 — T1.2 DB layer, `tenant_session`, Alembic, RLS helper
- Done: `app/core/db.py` — `Base` with the naming convention, lazy `get_engine()` (`pool_pre_ping`, `hide_parameters`; `DatabaseNotConfiguredError` without `DATABASE_URL`), `get_sessionmaker()` with an `after_begin` event that sets `app.current_firm` transaction-locally on every transaction (firm or `''`), `tenant_session(firm_id)` (UUID only) and `system_session()`. Alembic: `alembic.ini` (`YYYYMMDD_HHMM_<slug>`, ruff post-write hook), `env.py` (URL from `MIGRATIONS_DATABASE_URL`, refuses any current/session user but `clientflow_owner`, advisory lock + `lock_timeout 5s`, offline mode without credentials), `script.py.mako`, empty `baseline` revision that revokes `alembic_version` from the app. `alembic/helpers/` (imported as `helpers`): `rls.py` (`enable_rls`/`disable_rls`, NULLIF policy), `functions.py` (`DefinerFunction`, create/drop under `SET LOCAL ROLE clientflow_definer` with transient CREATE on `public`, `grant/revoke_definer_select`), `identifiers.py`. Role script: `clientflow_definer` NOLOGIN BYPASSRLS (owner is a SET-only member), USAGE only on `public`, app-role `statement_timeout 15s` / `idle_in_transaction_session_timeout 30s`. Image ships `alembic/` + `alembic.ini` (after the dependency layer); dev compose mounts them read-only. mypy now also covers `alembic/helpers`. Docs: `database.md` §1, §4, §5, `architecture.md` §5, `security.md` §4, `testing.md` §2, `deployment.md` §2, `folder-structure.md`, `implementation-plan.md`, D-27.
- Decisions: D-27 definer role (owner's choice). A `db.commit()` inside a session block commits, then any further statement raises (tested) — the block owns the transaction. Migrations need an advisory lock and lock timeout. Owner-only Alembic checks both `current_user` and `session_user`.
- Tests: 161 backend (testcontainers PG 18 with the real role script; pristine template + per-test scratch databases for migrations). Covered: tenant setting set/cleared on the same pooled connection, session-level value overridden, rollback on exception, no statement after a stray commit, RLS isolation / WITH CHECK / forced owner / disable, definer function reads across firms with pinned `search_path`, owner `clientflow_definer`, no PUBLIC EXECUTE, helpers through Alembic `op`, role boundary (only the definer bypasses RLS, SET-only membership, app cannot SET ROLE / CREATE / TEMP, app timeouts), migrations upgrade → downgrade -1 → upgrade, owner-only, offline SQL, app has no privilege on `alembic_version`. `make check` green. Runtime image builds and runs `alembic upgrade head --sql`. Not run: `make migrate` on the dev stack (needs the volume recreated).
- Reviews: code-reviewer no Must-fix (Should-fix 1–6 applied; nits mostly applied). database-specialist Must-fix `alembic_version` DML + concurrent migrations fixed; Should-fix 3–8 applied (pool sizing deferred). security-reviewer no Critical/High; M1 (same as alembic_version), M2 (standing CREATE for the definer), L1/L2 (session-level GUC, stray commit) fixed.
- Owner to-do: recreate the dev database once — `make down && docker volume rm clientflow_pgdata && make dev`, then `make migrate`.
- Follow-ups: **T1.4:** `create_extension`/`drop_extension` helpers (citext, pg_trgm as owner — verified to work), `enable_rls("firms", column="id")`, `grant_definer_select` before each function, `REVOKE UPDATE, DELETE ON audit_events`; explicit `name=` for check constraints, partial unique and GIN indexes. **T1.5:** schema test — exactly one `tenant_isolation` policy per tenant table matching the helper text, BYPASSRLS allow-list (`clientflow_definer`; `clientflow_readonly` dev only), definer has no CREATE on `public`, `alembic_version` in the allow-list and closed to the app; migrate-once + per-test rollback on top of the T1.2 fixtures. **T1.3/T1.6:** dispose the engine in the app lifespan; pool sizing (`pool_size`, `max_overflow`, `pool_timeout`) for the VM's connection limit, record in `deployment.md`. **P5 Celery:** dispose/clear the engine in `worker_process_init` (fork safety). **T8:** health check that `pg_db_role_setting` for `clientflow_app` holds only the two timeouts (SQL injection could `ALTER ROLE ... SET`), plus recovery runbook; Trivy rescan of the API image.
- Next: T1.3 Errors + logging (RFC 9457, structlog, request id).

### 2026-12-14 — T1.1 Settings
- Done: `app/core/config.py` — pydantic-settings `Settings` (frozen, `extra="forbid"`, `hide_input_in_errors`, `env_ignore_empty`, env-only: no dotenv) for every API variable in `deployment.md` §3 plus `SMTP_HOST`/`SMTP_PORT`. `APP_ENV` required (no default). Every env: the selected adapter needs its variables. Production: required secrets/URLs (blank = missing), no `fake` adapters, email `resend`, https + non-loopback `APP_BASE_URL`, https `S3_ENDPOINT_URL`, `SECRET_KEY` >= 64 chars, valid Fernet key, `DATABASE_URL` not `clientflow_owner` and not equal to `MIGRATIONS_DATABASE_URL`; one error lists all problems by name. Secrets (incl. both DSNs and `VALKEY_URL`) are `SecretStr`. `get_settings()` (lru_cache) turns `ValidationError` into `SettingsError` with names only and no chained exception. `create_app(settings=None)` loads settings first (fail fast at import) and sets `app.state.settings`. Docs: `deployment.md` §3 (Prod column, what is not read by the API), `architecture.md` §10, `security.md` §8.
- Decisions: `MIGRATIONS_DATABASE_URL` stays allowed in production (the migrate container will run Alembic with `APP_ENV=production`); `PADDLE_ENV=sandbox` allowed in production (portfolio); `PADDLE_PRICE_IDS` is JSON `{"<plan>:<interval>": "pri_…"}`; `ANTHROPIC_MODEL` has no default until the id is verified; `BACKUP_*` (backup script) and `NEXT_PUBLIC_SENTRY_DSN` (web) are not API settings. Fernet (AES-128-CBC + HMAC) kept as documented.
- Tests: 106 backend (unit `tests/unit/test_config.py`, integration `test_app_settings.py`: fail-fast in `create_app`, OpenAPI has no setting values; no secret in `repr`/`str`/`ValidationError` text/`SettingsError` traceback). `make check` green. Manual: `APP_ENV=production python -c "import app.main"` fails listing names only. code-reviewer: no Must-fix; empty-value bypass, doc wording, test gaps fixed. security-reviewer: no Critical; H1 blank secrets, H2 `errors()`/`json()` leak, M1 Valkey password, M2 OpenAPI test, L2 owner DSN, L3 loopback URL, L5 doc, L7 S3 https fixed.
- Owner: added `apps/api/.env.example` and `apps/web/.env.example` from the drafts (Claude's `.env.*` deny rule blocks writing them).
- GitHub: PR #3 (`5328e27`), CI green (api, web, security); merged as `97f049b`; CI on `main` green (run 49184195990). Not yet run: `make dev` with the new settings (api container health).
- Follow-ups: L1 (optional low-entropy `SECRET_KEY` check), L4 (`case_sensitive=False`: lowercase duplicates; would need aliases to change). **T1.3/P8:** Sentry `include_local_variables=False`, no structlog `show_locals`; never log `Settings`. **T1.9:** `scripts/export_openapi.py` must set `APP_ENV` (importing `app.main` builds the app). **T1.2:** `db.py` raises clearly when `DATABASE_URL` is unset outside production.
- Next: T1.2 DB layer, `tenant_session`, Alembic, RLS helper.

### 2026-12-14 — T0.6 CI workflow
- Done: `.github/workflows/ci.yml`. Jobs `api` (make lint-api/typecheck-api/test, uv 0.13.13 with lockfile + Python cache), `web` (corepack pnpm pinned with sha512 in `packageManager`, `COREPACK_DEFAULT_TO_LATEST=0`, version asserted, pnpm store cache, `--frozen-lockfile`, make lint-web/typecheck-web/test-web, `next build`) and `security` (gitleaks v8.30.1 checksum-verified binary: `git` full history + `dir`, with a workflow-written config, an empty ignore path and `--ignore-gitleaks-allow`; `infra/scripts/check_forbidden_files.sh`; pip-audit 2.10.1 on runtime + dev deps with `--exclude-newer`; `pnpm audit --audit-level high`). Triggers: PR, push to main, weekly, manual. `contents: read`, no persisted credentials, actions pinned by SHA, PR runs cancel superseded ones. Docs: `deployment.md` §6 (what runs now, audit triage, owner GitHub settings), `folder-structure.md`.
- Decisions: no PR-diff guard for `gitleaks:allow` (made redundant by the flags, and it would trip on docs that mention it); `.next/` matches from `gitleaks dir` are local build output only, since the CI job builds nothing. Version couplings (uv with the Dockerfile, gitleaks with pre-commit) are kept in step by comments for now.
- Tests: actionlint 1.7.12 (+shellcheck) clean; locally gitleaks git/dir clean on a fresh clone, pip-audit (all deps) clean, pnpm audit high clean; forbidden-files probes (`.env.local`, add-then-delete `.pem`, 600 KB file, conflict marker) all fail, `.env.example` allowed; `make check`, `next build` and pre-commit green. code-reviewer: Must-fix (unpinned pnpm from repo root) fixed, should-fix items applied. security-reviewer: H-1 (PR could disable its own scan), M-1, M-2, M-3, L-1, L-2 and L-3 fixed.
- GitHub: pushed `main` (T0.1) and opened PR #1 (T0.2–T0.6 stack). On the PR all three jobs passed, and the logs show: pnpm 12.29.0 hash-pinned; pytest 6 and vitest 5 passing; `next build` compiled; gitleaks scanned 7 commits with no leaks; forbidden files clean; pip-audit clean. Merged as `d5ec005`; CI on `main` green (run 49182031195).
- Owner to-do: apply the GitHub settings in `deployment.md` §6 (ruleset with required checks `api`/`web`/`security`, Actions permissions, secret scanning + push protection). One-time check: a throwaway PR with a fake `ghp_` token must fail `security`. Delete the merged local branches `chore/T0.2`–`T0.6`. Later: Dependabot/Renovate for actions, uv, npm, docker and pre-commit (ask first); CODEOWNERS for `.github/`; Node 25+ drops corepack (revisit when bumping `.node-version`); `.next/cache` caching; a `build-web` Make target.
- Next: T0.7 Cloud accounts (manual, owner: domain → Cloudflare, Oracle A1 VM, R2/Resend/Gemini/Paddle/Sentry signups).

### 2026-12-14 — T0.5 pre-commit hooks
- Done: `.pre-commit-config.yaml` (`make hooks` = `pre-commit install`). External repos are pinned by SHA: pre-commit-hooks v6.0.0 (end-of-file-fixer, check-merge-conflict, detect-private-key, check-added-large-files 500 KB) and gitleaks v8.30.1 (official golang hook; v8.30.1 pinned by hand because autoupdate picks v8.30.0). Local `system` hooks run the locked tools: ruff check/format via `uv run --project apps/api --locked`; mypy via `make typecheck-api` (only on `app/`, `pyproject.toml`, `uv.lock`; serial); prettier `--write` and eslint run from `apps/web` with the path prefix stripped. `language: fail` hooks block `.env*` (except `.env.example`), keys (`pem/key/p12/pfx`) and `apps/api/evals/dataset/private/`. Generated files are excluded. Makefile `lint-api`/`typecheck-api`/`test` now use `uv run --locked`, matching the hooks. README/deployment setup mention `make hooks` and the re-stage-after-format flow.
- Decisions: kept the golang gitleaks hook over `gitleaks-docker`, which pulls an unpinned `:latest`. The first build takes about 6 min once per machine and was OOM-killed while the dev stack was running on this 6 GB WSL box. No `.gitleaks.toml` yet: full history and tree scans are clean, and no allowlist is needed.
- Tests: `pre-commit run -a` clean (12 hooks). Probes: ghp_ token blocked (redacted output), ruff unused import, mypy type error, eslint `any`, missing EOF newline fixed, prettier rewrite, `.env.probe` and `.pem` blocked, `.env.example` allowed; filenames with spaces, leading dashes and shell metacharacters are safe. `make check` green. code-reviewer: no Must-fix (3 Should-fix applied). security-reviewer: no Critical/High; M-1 wording and L-1 blocking hooks applied; full gitleaks history and tree scans clean.
- Follow-ups: **T0.6** must be the real gate, because hooks can be skipped (`--no-verify`, `SKIP=`): checkout `fetch-depth: 0` + `gitleaks git --redact` at v8.30.1 (pinned binary or digest-pinned image) failing on findings; re-run `make lint`/`make typecheck`; make the security job a required check on `main`; flag diffs adding `gitleaks:allow` or touching `.gitleaksignore`/`.gitleaks.toml`. **Ask the owner:** enable GitHub secret scanning + push protection (free for public repos) and Dependabot for the `pre-commit` ecosystem. Optional `.gitleaks.toml` (`useDefault = true` + DSN-with-credentials rule, allowlisting only the exact dev placeholders). **T1.9:** if `scripts/*.py` appears at the repo root, extend the ruff hooks/Makefile to cover it.
- Next: T0.6 CI.

### 2026-12-13 — T0.4 Local compose (dev stack + DB roles)
- Done: `infra/compose/compose.dev.yml` (project `clientflow`): postgres 18, valkey 9, mailpit v1.35.1, api (Dockerfile `dev` target: dev deps, uvicorn `--reload`, `app/` mounted read-only, uid 10001, `cap_drop ALL`, no-new-privileges), web (`node:24-slim`, corepack pnpm, container-owned `node_modules`/`.next` volumes, drops to `node` via `runuser`, caps limited to CHOWN/SETUID/SETGID). All ports bind to 127.0.0.1 and are overridable with `*_HOST_PORT`. Secrets come from the gitignored `infra/compose/.env` (`.env.example` committed; compose fails with `:?` if a variable is missing; `make dev/down/migrate/seed-dev/psql` print the `cp` hint if the file is missing). `infra/scripts/create_db_roles.sql` (owner + app, NOBYPASSRLS, app has CONNECT only with no TEMPORARY, default privileges, EXECUTE revoked from PUBLIC) and `create_db_roles.dev.sql` (BYPASSRLS `clientflow_readonly` for the MCP server; refuses unless `CLIENTFLOW_ENV=dev`). Both read passwords via `\getenv`, reject unset or empty values, and suppress statement logging so a failing `CREATE ROLE` never logs a password.
- Decisions: role script moved to `infra/scripts/` (`folder-structure.md`); `database.md` §4 points to it as the source of truth, and definer functions use `SET search_path = pg_catalog, public, pg_temp`.
- Tests: live checks on a fresh volume covered role attributes, database ACL and default ACLs. Permission denied for app CREATE TABLE and for app TEMP; readonly rejects writes; a wrong password is rejected over the network. Guard paths: empty password, `CLIENTFLOW_ENV` unset or `prod`, and re-run with the probe password absent from the server log. api healthz, `/api/docs`, mailpit API and web `/` return 200; uvicorn hot reload works. `make check` is green. code-reviewer: no Must-fix. security-reviewer: no Critical/High; M1 (TEMPORARY), M3 (password logging), L1 (dev guard), L4 (web caps) and L6 (mailpit pin) fixed.
- Follow-ups: **P1 decision needed (M2):** FORCE RLS applies to the table owner, so owner-owned SECURITY DEFINER functions see zero rows. Proposal: a NOLOGIN `clientflow_definer BYPASSRLS` role owning only the pre-tenant functions, plus a schema test allow-listing BYPASSRLS roles; also `NULLIF(current_setting('app.current_firm', true), '')::uuid` in policies. **T1.2** mount writable `alembic/` + `alembic.ini` into api for `make migrate`. **T1.5** reuse `create_db_roles.sql` in testcontainers (needs `psql` + env vars; not idempotent). **T0.6** CI: `cp .env.example`, `up -d --wait`, budget for the first `pnpm install`. **T1.x** TrustedHostMiddleware (DNS rebinding on loopback ports). **T8.1** prod: no published DB/Valkey ports, Docker secrets instead of env vars, owner DSN only on the migrate container, `pg_hba` reject network superuser, Valkey auth, digest-pinned images, `read_only` app containers, BYPASSRLS allow-list smoke check.
- Next: T0.5 pre-commit hooks.

### 2026-12-13 — T0.3 Frontend skeleton
- Done: environment — Node 24.24.0 LTS installed into `~/.local` (SHA-256 + Node release GPG signature verified; Node 20 backup at `~/.local/share/node-v20.18.0-backup.tar.gz`), corepack 0.37.0, pnpm 12.29.0. `apps/web` via create-next-app 16.5.1 (Next 16.5.1, React 19.3.1, Tailwind 4.3.3 via `@tailwindcss/turbopack`, TS strict); design tokens (`design.md` §2) in `globals.css`, Inter + JetBrains Mono via `next/font`; placeholder home page; `next.config.ts` standalone, `poweredByHeader: false`, baseline headers (CSP `TODO(T8.6)`); ESLint core-web-vitals + typescript-eslint strict; Prettier + Tailwind plugin (defaults); Vitest 5 + jsdom + Testing Library; Playwright config + smoke spec; `.node-version` 24, `engines`; `.gitignore` keeps `.env.example`; Makefile `typecheck-web` → `next typegen && tsc --noEmit`.
- Decisions: D-26 (jsdom, @testing-library/dom/jest-dom/user-event; Node 24 LTS). Verified: route guard is `src/proxy.ts`, export `proxy`. Removed scaffold defaults `cacheComponents`/`partialPrefetching` (undocumented; would force Suspense around cookie reads in T2.x). Kept generated `AGENTS.md` (re-written by `next dev`). Manifest pin policy recorded in `tech-stack.md`. Radius token names aligned in `design.md`. The ecc `pre:config-protection` hook blocked edits to `eslint.config.mjs`/`.prettierrc.json`; the user paused it via `ECC_DISABLED_HOOKS` in `.claude/settings.local.json` for these edits.
- Tests: `make check` green end-to-end (ruff, eslint strict, prettier, mypy, tsc, pytest 6, vitest 5 incl. security-header test). `pnpm build` → `.next/standalone`; standalone server serves `/` with the 4 headers and no `X-Powered-By`. Playwright smoke spec **not run** (browsers CI-only). code-reviewer + security-reviewer: no Must-fix/Critical/High.
- Follow-ups: **T0.4** web dev service on `node:24`; start the stack before e2e (no Playwright `webServer`). **T0.6** `pnpm install --frozen-lockfile`, install Playwright browsers, `pnpm audit`. **T8.1** web Dockerfile runs `node .next/standalone/server.js` (not `next start`), copies `.next/static` + `public`; `apps/web/.dockerignore` (`.env*` etc.) + CI check no `.env` in image; build needs network for `next/font/google`; confirm `next/image`/sharp works in standalone. **Portal phase** `Referrer-Policy: no-referrer` on portal routes (rule after catch-all; one owner per header between Nginx and Next). **T8.6** nonce CSP in `proxy.ts` with `frame-ancestors 'none'`. Upstream: `eslint-config-next` 16.5.1 plugins declare peer eslint ≤ 9 (eslint 10 installed) — watch for a fix. Consider `@vitest/coverage-v8` when coverage is first measured (needs approval).
- Next: T0.4 Local compose (`compose.dev.yml` + DB roles init).

### 2026-12-13 — T0.2 Backend skeleton
- Done: `apps/api` (uv, Python 3.14, `.python-version`); runtime deps exactly per `tech-stack.md` §1 (versions resolved match: FastAPI 0.168.0, Pydantic 2.14.4, SQLAlchemy 2.1.10, Celery 5.7.0, …) and dev group per §3 (pytest 9, testcontainers 4.15, …); `app/main.py` `create_app()` + module-level `app`, `GET /api/v1/healthz` → `{"status":"ok"}`; ruff (line 100, `E,F,I,B,S,UP,SIM,RUF,N,PL,DTZ`), mypy strict + pydantic plugin on `app/`, pytest `-q -ra --strict-markers --strict-config`, warnings as errors; multi-stage Dockerfile (digest-pinned `python:3.14-slim` + uv 0.13.13, `uv sync --frozen`, `UV_NO_BUILD=1`, no uv at runtime, uid 10001, code root-owned/read-only, `--no-server-header`), allow-list `.dockerignore`.
- Decisions: operationId = route function name (`api.md`); added ruff `DTZ` to enforce the tz-aware rule (`coding-standards.md` updated); tests use FastAPI `TestClient` (sync endpoints; `testing.md` updated); no HEALTHCHECK in the image (Celery services share it — compose defines per-service checks); `make migrate`/`seed-dev` call `alembic`/`python` directly (no uv in the image). Kept `--frozen` per spec; CI should run `uv lock --check`.
- Tests: `make lint-api typecheck-api test` green (6 tests). Image builds; container serves healthz as uid 10001, cannot write `/app`, no `Server` header. Full `make check` still fails at `lint-web` until T0.3 creates `apps/web`. code-reviewer + security-reviewer: no Critical/High; applied fixes listed above.
- Follow-ups: **T1.1** load settings lazily inside `create_app()` (import of `app.main` must not need env vars; exporter/tests use `create_app()`); disable `docs_url`/`openapi_url` when `APP_ENV=production` (Swagger UI pulls unpinned CDN JS). **T0.4/prod compose**: uvicorn `--forwarded-allow-ips` = Docker network + Nginx overwrites `X-Forwarded-For` from `CF-Connecting-IP` (else per-IP rate limits collapse to one bucket); `read_only`, `tmpfs /tmp`, `cap_drop ALL`, `no-new-privileges`; beat `--schedule /tmp/celerybeat-schedule`; `PROMETHEUS_MULTIPROC_DIR` for 2 workers (T1.6); dev compose needs dev deps/`--reload` (dev target or mounted venv). **T0.6** `uv lock --check`, pip-audit via `uv export --no-dev`. **T1.9** `scripts/export_openapi.py` + first `contracts/openapi.json`. Register pytest markers (`slow`, …) when first used. Renovate should bump base-image digests.
- Next: T0.3 Frontend skeleton (needs `pnpm` installed).

### 2026-12-13 — T0.1 Monorepo skeleton, Makefile
- Done: root tree with `.gitkeep` (`apps/`, `contracts/`, `.github/workflows/`, `infra/*`); `.gitignore`, `.editorconfig`; `Makefile` with `help` (default) + `dev, down, migrate, seed-dev, psql, test, test-web, e2e, lint, typecheck, check, openapi`. Wrote the four hooks that `.claude/settings.json` already referenced but which did not exist (`session-context`, `protect-files`, `guard-bash`, `format-file`) plus shared `lib.sh` and `.claude/hooks/tests/test_hooks.sh`.
- Decisions: `apps/api` and `apps/web` deliberately not created (`uv init` / `create-next-app` do it in T0.2/T0.3). Hooks parse JSON with `jq`, falling back to `python3` (jq not installed here); guard hooks fail closed on missing parser/bad input. `guard-bash` checks each `;`/`&&`/`||`/`|` segment by its leading command to avoid blocking greps of doc text. `seed-dev` and `openapi` recipes carry `TODO(T3.2)` / `TODO(T1.9)`.
- Tests: `bash .claude/hooks/tests/test_hooks.sh` → 55/55 pass (python3 path; jq path untested). `make help` lists all targets. `make check` fails as expected (`apps/api` missing) until T0.2/T0.3. code-reviewer + security-reviewer run; all hook findings fixed.
- Follow-ups: install `jq` and `pnpm`. T0.4: make sure the `api` container has `MIGRATIONS_DATABASE_URL` (owner role) so `make migrate` works, or switch to `compose run --rm`. T0.3: `next-env.d.ts` is gitignored, so `tsc` in CI must run after `next build`/`next typegen` (or un-ignore it). Owner decision pending: security review suggested `Read(./**/.env.*)` deny and adding `MultiEdit` to the Edit|Write hook matcher in `.claude/settings.json`.
- Next: T0.2 Backend skeleton.

<!-- One entry per working session:
### YYYY-MM-DD — T#.# <title>
- Done: …
- Decisions: … (link D-xx if added)
- Tests: …
- Next: …
-->
