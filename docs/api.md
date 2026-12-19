# ClientFlow — API

The **generated** OpenAPI document (`contracts/openapi.json`) is the machine contract; this file is the human design. When they disagree, fix the code or this file in the same PR.

## 1. Conventions

- Base path: `/api/v1`. JSON only. Interactive docs at `/api/docs`, schema at `/api/openapi.json` — local/test only; disabled when `APP_ENV=production` (T1.3). The public contract is the committed `contracts/openapi.json`.
- OpenAPI `operationId` = the route function name (e.g. `healthz`), so generated RTK Query hooks get clean names; keep route function names unique and descriptive.
- `snake_case` fields. UUID ids. ISO 8601 UTC timestamps; dates `YYYY-MM-DD`.
- Lists: cursor pagination `?limit=50&cursor=…` (max 100) → `{ "items": [...], "next_cursor": "…" | null }`.
- Mutations require header `X-CSRF-Token` equal to cookie `cf_csrf` (set on login / portal session / first GET of `/auth/csrf`). Cookie names: when the site is served over https (always in production) the session and CSRF cookies are `__Host-cf_session` and `__Host-cf_csrf`, and only those names are accepted; on local http they are `cf_session` and `cf_csrf` (D-34). This page writes the plain names.
- Request bodies ≤ 256 KB (`BodySizeLimitMiddleware`, owner 2026-12-15; Nginx gets the same limit in T8) → `413 body_too_large`, checked on `Content-Length` and on chunked bodies. Files never go through the API (presigned PUT straight to storage).
- Rate limits (Valkey sliding window): see §5. Over limit → `429` + `Retry-After`.
- Idempotent creates accept optional `Idempotency-Key` header (V1; not required in MVP).
- After changing any route or schema, run `make openapi`.
  - `apps/api/scripts/export_openapi.py` writes `contracts/openapi.json`. Keys are sorted, and settings are pinned to `APP_ENV=test`, so the output is byte-stable.
  - `apps/web/openapi-config.mjs` regenerates `apps/web/src/lib/api/generated.ts`, with OpenAPI tags as RTK Query tag types.
  - The CI `web` job runs it and fails on any diff. `tests/integration/test_openapi_export.py` catches staleness earlier.
- Contract paths include `/api/v1`, so `baseApi` uses an empty `baseUrl` (same origin). It sends `credentials: "same-origin"` and `X-CSRF-Token` from the `cf_csrf` cookie.

## 2. Error format (RFC 9457 problem details)

Every non-2xx response is `Content-Type: application/problem+json` with this shape (model `Problem` in `app/core/errors.py`). OpenAPI documents it as `application/problem+json` for 422 and 500 on every route; routes add their other statuses via `responses=`. `request_id` equals the `X-Request-ID` response header, which every response carries: the incoming `X-Request-ID` if it matches `[A-Za-z0-9._:-]{8,128}`, otherwise a new `req_<uuid7 hex>`. The header is client-controlled until Nginx overwrites it (`proxy_set_header X-Request-ID $request_id;`, deployment.md §5), so treat it as a correlation hint, never as proof. `errors` appears only for `validation_failed`, `limit` only for `plan_limit_exceeded`; `rate_limited` also sets `Retry-After`. Request validation errors list `field` (dotted path without `body`/`query`), Pydantic's error `code` and message (≤ 200 chars), never the submitted value; custom validators (`value_error`, `assertion_error`) always show `Invalid value.`, because their messages may interpolate the input. Nonstandard framework status codes map to 400/500.

```json
{
  "type": "https://app.clientflow.example/errors/validation_failed",
  "title": "Validation failed",
  "status": 422,
  "code": "validation_failed",
  "detail": "One or more fields are invalid.",
  "errors": [{ "field": "due_date", "code": "must_not_be_past", "message": "Due date cannot be in the past." }],
  "request_id": "req_01J…"
}
```

| `code` | HTTP | When |
|---|---|---|
| `validation_failed` | 422 | Pydantic or domain validation |
| `unauthenticated` | 401 | No/expired session |
| `mfa_required` | 401 | Session exists but MFA not verified |
| `csrf_failed` | 403 | Missing/mismatched CSRF token |
| `forbidden` | 403 | Authenticated but role insufficient |
| `not_found` | 404 | Missing **or belongs to another tenant** |
| `conflict` | 409 | State conflict (e.g. last owner, accepted item delete) |
| `plan_limit_exceeded` | 402 | Plan or demo quota exceeded (`limit` field included) |
| `rate_limited` | 429 | Too many requests (+ `Retry-After`) |
| `method_not_allowed` | 405 | Route exists, method doesn't (+ `Allow`) |
| `http_error` | other 4xx/5xx | Any other framework-level HTTP error (5xx also logged as `http_error`) |
| `upstream_unavailable` | 503 | Storage/LLM/email provider down |
| `internal_error` | 500 | Unexpected (no details leaked; logged as `unhandled_error` with the request id) |

## 3. Auth legend

**P** public (rate-limited) · **PM** staff session, MFA not yet verified · **S** staff session with MFA verified (demo sessions count as verified) · **O** owner role · **C** client portal session · **W** webhook signature · **I** internal network only.

## 4. Endpoints

### Auth
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/auth/csrf` | P | Issue `cf_csrf` cookie | → `204` |
| POST | `/auth/signup` | P | Create firm + owner, send verification | `{firm_name, full_name, email, password, country, timezone}` → `202` with no body (same if the email exists, see below) |
| POST | `/auth/verify-email` | P | Confirm email | `{token, password}` → `204`; unknown, used or expired link → `422` on `token` (`invalid_or_expired`); wrong password → `422` on `password` (`incorrect`), link stays usable |
| POST | `/auth/login` | P | Password step; sets `cf_session` (mfa_verified=false) and a new `cf_csrf` | `{email, password}` → `200 {mfa_enrolled}`; every refusal is the same `401` |
| POST | `/auth/mfa/enroll` | PM | Start TOTP enrolment (new secret each call) | → `200 {otpauth_uri, qr_svg}` (`qr_svg` is a `data:` URI for an `<img src>`), `no-store`; `409` once MFA is enabled |
| POST | `/auth/mfa/verify` | PM | Verify TOTP; first time returns recovery codes | `{code}` → `200 {recovery_codes: string[10] \| null}`, `no-store`, new `cf_session` and `cf_csrf` |
| POST | `/auth/mfa/recover` | PM | Use recovery code (single use) | `{code}` → `204`, new `cf_session` and `cf_csrf` |
| POST | `/auth/logout` | PM | Revoke session (also before MFA) | → `204`; clears the session cookie and sets a new `cf_csrf` |
| GET | `/auth/me` | S | Current user, firm, role, plan, usage, `is_demo` | → `{user:{id, email, full_name}, firm:{id, name, slug, country, timezone}, role, plan, usage:{active_clients, staff_users, storage_bytes}, is_demo}`, `Cache-Control: no-store`; `active_clients` counts clients with a request `sent` or `in_progress` (§6) |
| POST | `/auth/password/forgot` | P | Send reset link (30 min) | `{email}` → `202` with no body for any address |
| POST | `/auth/password/reset` | P | Reset, verify the email, revoke all sessions and links, lift the lockout; MFA stays | `{token, new_password}` → `204`; unknown, used or expired link → `422` on `token` (`invalid_or_expired`; a token that is not 43 URL-safe characters gets the generic validation error instead); password problems → `422` on `new_password`, link stays usable |
| POST | `/auth/invites/accept` | P | Create the account and join the firm (verified; not signed in) | `{token, full_name, password}` → `204`; bad link → `422` on `token` (`invalid_or_expired`); password problems → `422` on `password`; `409` the address already has an account (one firm per account for now, D-30); `402` no free seat. The link stays usable after `409`/`402`/`422` |

**Sign-up fields.** `firm_name`, `full_name`: 1–120 characters, collapsed to one line, no control characters, nothing a mail client would show as a link (`://`, `www.`, a bare domain like `smith.co`). `email`: one plain ASCII address with a dotted domain and no trailing dot. `password`: the rules in security.md §2; problems come back as `errors[]` on `password` (`too_short`, `too_long`, `too_common`, `matches_email`, `invalid_characters`). `country`: two capital letters. `timezone`: an IANA name; old names browsers still report (`Asia/Calcutta`, `Europe/Kiev`, …) are stored under the current one.

**Existing address.** The response is the same and the account is not changed. An unverified account is sent a new verification link (this is how a lost or expired link is replaced); a verified one gets a "you already have an account" email; demo accounts get nothing.

**MFA errors.** A wrong, replayed or used code → `422` on `code` (`incorrect`). A locked account → `429` + `Retry-After`. `409` when the session has already passed MFA, when verifying before enrolling, or when recovering before MFA is enabled.

**CSRF.** Every non-`GET` request, the public ones above included, needs the header; call `GET /auth/csrf` before the first one. Without it: `403 csrf_failed`, checked before the body.

### Demo
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| POST | `/demo/start` | P (5/IP/day) | Create seeded demo firm, log in | → `201 {redirect: "/dashboard"}`; `429`/`402` when caps hit |
| GET | `/outbox` | S | Emails to this firm's clients, newest first (demo: all `suppressed`) | `?status=` one status, `limit`, `cursor` → page `{id, request_id, kind, to_email, subject, status, reason, created_at, sent_at}`; `reason` says why an email was not sent (`daily_email_limit`, `email_limits_unavailable`, `link_no_longer_works`, `expired`, `nothing_to_replace`, `nothing_to_remind`, or `refused` for anything the email service answered), else null |
| GET | `/outbox/{id}/preview` | S | The email as the client gets it, without their private link. A "please replace" or reminder that was never sent may list the documents as they are now | → `text/html` with a `sandbox` CSP, `no-store` |

### Firm and members
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/firm` | S | Firm settings | → `{id, name, slug, country, timezone, ai_enabled, ai_confidence_threshold, retention_months, plan_code, trial_ends_at, is_demo}` |
| PATCH | `/firm` | O | Update name, timezone, ai_enabled, ai_confidence_threshold (0.50–0.99, 2 decimals), retention_months (3–24), `reminder_defaults:{enabled, interval_days, overdue_interval_days, send_on_due_date, max_reminders}` (changed field by field; `null` inside it → `422 not_nullable`; only new requests use them) | partial; fields left out or `null` are kept → `200` with the settings |
| GET | `/firm/members` | S | Members, oldest first | → `{items:[{user_id, full_name, email, role}]}` |
| POST | `/firm/invites` | O | Invite staff (seat limit; pending invites take a seat; a new invite to the same address replaces the old one) | `{email, role}` → `201 {email, role, expires_at}`; `409` already a member; `402 plan_limit_exceeded` + `limit`; `403` demo firm |
| GET | `/firm/invites` | O | Pending invitations (not used, not expired), oldest first; `no-store` | → `{items:[{id, email, role, invited_by_name, created_at, expires_at}]}`; `invited_by_name` is `null` when the sender is unknown or deleted |
| DELETE | `/firm/invites/{invite_id}` | O | Cancel a pending invitation: the link stops working and the seat is freed | → `204`; `404` not a pending invitation of this firm |
| DELETE | `/firm/members/{user_id}` | O | Remove; revoke their sessions in this firm; cancel the pending invitations they sent | → `204`; `404` not a member of this firm; `409` last owner |

### Clients
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/clients` | S | Search/list, by name then id; `no-store` | `?q=&archived=false&limit=50&cursor=` → page `{id, display_name, email, open_requests, email_status}`; `q` (≤ 100, one line) matches part of the name or email, wildcards literal; a bad `cursor` → `422` field `cursor` code `invalid_cursor`; unknown query parameters → `422` |
| POST | `/clients` | S | Create (every `/clients` response is `no-store`); `409 client_limit_reached` past the firm's cap (§6) | `{display_name, email, secondary_names?, phone?, external_ref?, notes?}` → `201 {client}`; `409 client_email_taken` when a live client of this firm uses the email (any case) |
| GET | `/clients/{id}` | S | Workspace; `no-store` | → `{client, requests:[{id, title, due_date, status, progress:{done,total}, overdue}]}`, newest first; `404` missing or another firm's |
| PATCH | `/clients/{id}` | S | Edit | partial → `200 {client}`; `null` clears `phone`/`external_ref`/`notes` (blank notes are stored as `null`); `null` for `display_name`/`email`/`secondary_names` → `422 not_nullable`; `409 client_email_taken`; `409 client_archived`. A changed email (ignoring case) is audited and revokes the portal links of all the client's requests: links went to the old address, so staff issue new ones |
| POST | `/clients/{id}/archive` | S | Archive (frees the email address; archiving again changes nothing) | optional `{cancel_open_requests: bool}` (default false) → `200 {client}`; open requests (draft, sent, in progress) → `409 client_has_open_requests` unless `cancel_open_requests`, which cancels them and stops their reminders; the client's recurring series stop |

**Client fields.** `display_name` 1–200 and each of ≤ 10 `secondary_names`: one line, no control characters, nothing a mail client would show as a link (they appear in emails). `email`: as for sign-up. `phone`: digits, spaces, `+ ( ) . -`, 3–40. `external_ref` ≤ 100, one line. `notes` ≤ 2000, may span lines.

**Request rules (owner 2026-12-15).** Open = `draft`, `sent` or `in_progress`. Progress = items `accepted` or `not_applicable` out of all items. Overdue = past `due_date` in the firm's time zone while `sent` or `in_progress`.

### Templates and doc types
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/doc-types` | S | Allowed doc types (catalogue order, same for every firm) | → `{items:[{code, label, country}]}`; `country` is `GB` for UK-only types, `null` for any |
| GET | `/templates` | S | List by name | `?archived=false` → `{items:[{id, name, description, default_recurrence, item_count, is_archived, updated_at}]}` (not paged: at most 200 per firm); unknown query parameters → `422` |
| POST | `/templates` | S | Create with items | `{name, description?, default_recurrence?, items:[{title, help_text?, expected_doc_type?, required?, allow_multiple?}]}` (1–50 items, kept in the order sent) → `201 {template}`; `expected_doc_type` (default `other`) must be a code from `/doc-types`, else `422` field `items.N.expected_doc_type` code `unknown_doc_type`; `409 template_name_taken` (names are unique per firm, archived templates included); `409 template_limit_reached` (200 per firm, 20 for demo firms, archived included) |
| GET | `/templates/{id}` | S | Read | → `{id, name, description, default_recurrence, is_archived, created_at, updated_at, items:[{id, title, help_text, expected_doc_type, required, allow_multiple, position}]}` |
| PUT | `/templates/{id}` | S | Replace, items included | same body as `POST` (fields left out take their defaults) → `200 {template}`; items are replaced in one transaction and get new ids; requests already made from the template keep their own copies; `409 template_name_taken`, `409 template_archived` |
| DELETE | `/templates/{id}` | S | Archive (never deleted; archiving again changes nothing) | → `204` |

Template names and item titles reach clients (portal, emails): one line, no links (same rule as client names), so a title such as `P60.pdf` is refused (write `P60`). The list is ordered by name, then id; `?archived=true` lists only archived templates. Descriptions and help text may span lines; blank ones are stored as `null`. Another firm's template is `404`.

### Requests and items
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/dashboard/summary` | S | Counts for the firm, cached 30 s in Valkey per firm and dropped after every request/item write (create, edit, cancel, item add/review/remove, client archive) and firm settings change (time zone); `no-store` | → `{open, overdue, due_7d, awaiting_review, completion_pct}`: `open` = draft, sent or in progress; `overdue` = sent or in progress and due before today; `due_7d` = sent or in progress and due today to today + 7 (today in the firm's time zone); `awaiting_review` = items received or proposed not applicable, of sent or in-progress requests; `completion_pct` = accepted or not-applicable items of sent or in-progress requests, whole percent rounded down (100 only when all are done), `null` when they have no items |
| GET | `/requests` | S | List by due date (soonest first), then id; `no-store` | `?status=&client_id=&due_before=&assigned_to=&limit=50&cursor=` (filters combine; `due_before` is inclusive) → page `{items:[{id, client:{id, display_name}, title, due_date, status, progress:{done,total}, overdue, assigned_user_id}], next_cursor}`; unknown query parameters → `422` |
| POST | `/requests` | S | Create a draft from a template or ad hoc items | `{client_id, template_id? \| items?, title, period_start?, period_end?, due_date, assigned_user_id?, reminders?:{enabled, interval_days, overdue_interval_days, send_on_due_date, max_reminders}, recurrence?:{every: monthly\|quarterly\|annual, lead_days?}, send_now?}` → `201 {request, items}`. Exactly one of `template_id` (its items are copied; later template edits never change the request) or `items` (1–50, as in templates), else `422 template_or_items`; `title` is one line with no links (as template item titles); `period_end` needs a `period_start` on or before it (`422 period_order`), and periods fall in 2000–2100 (`422 period_out_of_range`); `due_date` today or later in the firm's time zone and at most 2 years ahead (`422 due_date_in_past`, `due_date_too_far`: portal links live until the due date + 14 days); assignee must be a member (`422 not_a_member`); `404` for a missing or another firm's client/template; `409 client_archived`, `409 template_archived`; `402 plan_limit_exceeded` when the client is not already active and the plan's active clients are used; `429 rate_limited` (`Retry-After: 3600`) past 500 requests created in 24 h per firm (50 for demo firms). `recurrence` repeats the request every period (D-45): it needs a `period_start` (`422 recurrence_needs_period`); `period_end` follows from it (`422 period_mismatch` for another one); `due_date` must fall 1–90 days after the period ends (`422 due_date_outside_period`) and every later request is due as many days after its own; the period is added to the title ("VAT return: Jan-Mar 2027"; `422 title_too_long` past 200 characters); each later request is created and sent `lead_days` (0–30, default 3) before the next period starts; `422 period_too_old` when the following period has already ended (start there instead); `409 recurrence_limit_reached` past 10 running series per client, or per firm 30 (trial), 75 (solo), 300 (practice), 900 (firm), 20 (demo); starting a series is audited (`request.recurrence_started`); `reminders` fields left out take the practice's `reminder_defaults`; `send_now: true` also sends it in the same transaction, with the checks, email and `429` of `/send` (nothing is created when refused) |
| GET | `/requests/recurring` | S | Running series, the next to go out first; `no-store` | → `{items:[{request_id, title, client:{id, display_name}, every, next_send_on}]}` (not paged: the plan caps running series). `request_id` is the latest request; `next_send_on` is in the past while a request waits for working hours, the daily limits or a free place in the plan |
| GET | `/requests/{id}` | S | Full detail; `no-store` | → `{request:{id, client, title, period_start, period_end, due_date, status, overdue, progress, assigned_user_id, created_by, reminders, reminder_count, next_reminder_at, recurrence:{every, lead_days, active, next_send_on}\|null, sent_at, completed_at, cancelled_at, created_at, updated_at}, items:[{id, title, help_text, expected_doc_type, required, allow_multiple, position, status, status_note, reviewed_by, reviewed_at}], uploads:[{id, item_id, filename, status, content_type, size_bytes, page_count, uploaded_by_kind, created_at, scanned_at, ai_check}]}`; `ai_check` is the newest AI result, `{decision, reason_codes, doc_type, period_start, period_end, document_year, is_legible, confidence, name_match_score, checked_at}`, or `null` when the file was not checked (not yet, AI checks off, over the limit) or was moved to an item of another type since; `uploads` are the request's files oldest first, without deleted or abandoned ones (`status`: `pending_upload`, `scanning`, `clean`, `infected`, `rejected_type`; a file `/complete` is checking right now shows as `scanning`; `item_id` is null once its item was removed; `content_type` is the verified type once scanned; `filename` is display only); `emails` are the request's newest 50, newest first, as in `/outbox` |
| PATCH | `/requests/{id}` | S | Edit title, due date, reminders, assignee | partial → `200 {request, items}`; `reminders` fields change one by one; `null` unassigns and is `422 not_nullable` elsewhere; a changed due date must be today or later and moves the live portal link's expiry with it; on a sent request, a changed due date or reminder setting recomputes `next_reminder_at` (the next working morning at the earliest); `409 request_closed` once complete or cancelled |
| POST | `/requests/{id}/send` | S | Send a draft: status `sent`, new portal link, emailed to the client | → `200 {sent_at, email_status, expires_at}`; the link is only ever in the email, never in a response. `email_status` is `queued`, or `suppressed` for demo firms (stored, never sent); `expires_at` is the end of the day 14 days after the due date (or after today, if the due date has passed) in the firm's time zone. `409 request_already_sent`, `409 request_closed`, `409 client_archived`, `422 due_date_in_past` (a draft that sat past its due date: change it first), `402 plan_limit_exceeded` when the client is not already active and the plan's active clients are used, `429 rate_limited` past the email caps (§5). Audited (`request.sent`); 30 link writes (send, rotate, preview) a minute per firm |
| POST | `/requests/{id}/remind` | S | Manual nudge: email the client what is missing or rejected, at any hour (D-44) | → `202 {email_status, next_reminder_at}`; not counted in `reminder_count`, and the next automatic reminder is a full interval later (`null` if none); `429` within an hour of the last nudge or past the daily email caps; `409 request_not_sent` for a draft, `409 request_closed`, `409 nothing_to_remind` when everything waits for review, `409 client_archived`. Audited (`request.reminder_requested`) |
| POST | `/requests/{id}/stop-recurrence` | S | Create no more requests in this request's series | → `200 {request, items}`; the request itself is unchanged (cancelling a request skips only its own period); stopping again changes nothing; `409 request_not_recurring` for a one-off request. Audited (`request.recurrence_stopped`) |
| POST | `/requests/{id}/cancel` | S | Cancel (reminders stop, portal link revoked; cancelling again changes nothing) | → `200 {request, items}`; `409 request_closed` when complete. Audited (`request.cancelled`, with the previous status) |
| POST | `/requests/{id}/portal-link` | S | Email a new link: the old link and every portal session made from it stop working at once | → `200 {email_status, expires_at}` (as for send, `429` included); for sent, in-progress and complete requests; `409 request_not_sent` for a draft, `409 request_closed` once cancelled, `409 client_archived`, `409 link_conflict` if another rotate raced it. Audited (`portal.link_rotated`) |
| POST | `/requests/{id}/preview-portal` | S | "Open as client": creates staff-flagged portal session cookie (a portal session already in the browser is ended) | → `200 {redirect: "/p/preview"}` and `cf_portal` cookie (`__Host-cf_portal` over https; HttpOnly, Secure, SameSite=Lax, 2 h, no sliding; read-only portal); drafts included, `409 request_closed` once cancelled, `409 client_archived`; creates no link. Audited (`portal.preview_opened`) |
| GET | `/requests/{id}/report` | S | Completion report | `?format=csv|html` |
| POST | `/requests/{id}/items` | S | Add item (appended, `missing`) | `{title, help_text?, expected_doc_type?, required?, allow_multiple?}` (as template items) → `201 {request, items}`; `422 unknown_doc_type` on `expected_doc_type`; `409 item_limit_reached` (50) |
| PATCH | `/requests/{id}/items/{item_id}` | S | accept / reject (note required) / not_applicable / missing / reorder | `{status?, status_note?, position?}` → `200 {request, items}`; staff moves: `accepted` ← `received` (`409 upload_checking`, here and for `not_applicable`, while a file of the item is being completed or scanned); `rejected` ← `received`, `accepted` (`status_note` required, `422 note_required`; shown to the client and in the `item_rejected` email, so it is ≤ 1000 characters, at most one blank line in a row and no web addresses); `not_applicable` ← `missing`, `na_proposed`, `rejected` (note optional); `missing` ← `na_proposed`, `not_applicable`. Any other move → `409 invalid_item_transition`; the same status again only replaces the note. `status_note` with another status → `422 note_not_allowed`; `{}` → `422 empty_update`; `position` (0-based) moves the item and shifts the others (`422 position_out_of_range` past the end). `received` and `na_proposed` are set by the client (P4), never by staff (`422`). A review sets `reviewed_by`/`reviewed_at`; status and position in one call apply together or not at all. Accept and reject are audited; the request's status follows the items (§6): leaving `missing` moves a `sent` request to `in_progress`, and all done completes it. The client is emailed (D-43): a rejection within about 5 minutes, together with any others on the request; completion at once. Past the daily email caps the change is saved and the email is not sent |
| DELETE | `/requests/{id}/items/{item_id}` | S | Remove (the others close the gap) | → `204` (no body: deleting can complete the request, so clients refetch it); `409 item_has_accepted_uploads` (an accepted item with a clean file; its other files stay, without an item), `409 last_item` |

Item changes need an open request (`409 request_closed` once complete or cancelled); a draft's checklist can be edited freely and stays a draft. An item of another request or firm is `404`; a member removed mid-session gets `403`. The doc-type error field is `expected_doc_type` here (`items.N.expected_doc_type` on templates and request create).

### Uploads and review
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/uploads/{id}/download-url` | S | 60 s presigned GET, clean only, audited | → `{url, expires_at}` (`no-store`). The URL downloads the file as an attachment named after the client's file with the extension of its verified type, never cached; it is never logged or audited (the audit event `document.downloaded` has ids only). Works on closed requests too. `409 upload_not_clean` unless `clean`; `404` for a deleted, abandoned or unknown file or another firm's |
| GET | `/uploads/{id}/preview-url` | S | 60 s presigned GET that shows the file in the browser, clean only, audited | As `download-url`, but the file is served `inline` (D-39), always with its verified type (PDF, JPEG or PNG). Audited as `document.previewed`; same errors |
| PATCH | `/uploads/{id}` | S | Move to another item | `{item_id}` → `200 {request, items, uploads}` (the request detail). Only a `clean` file (`409 upload_not_clean`), only to an item of the same request (`404` otherwise). The target item becomes `received` (from `missing`, `rejected` (note cleared) or `na_proposed`), and a file filed this way settles an earlier rejection: the item does not go back to `rejected` later; the old item goes back to `missing` if it has no clean file left (`rejected`, with its note, if it had been rejected and no newer clean file is left); a file whose item was removed can be filed this way. `409 item_closed` when either item is accepted or the target is not applicable; `409 item_has_upload` / `item_upload_limit` as for client uploads; `409 request_closed` once complete or cancelled. The same item again changes nothing; `409 upload_moved` when someone moved it meanwhile (reload). Audited (`upload.moved`, from/to item ids) |
| DELETE | `/uploads/{id}` | S | Delete object + mark deleted | → `204`. Any live file of an open request (`409 request_closed` otherwise), whatever its scan state; marks it `deleted`, frees its counted size, puts an item left with no clean file back to `missing` (`rejected`, with its note, if it had been rejected and no newer clean file is left), then deletes the object. `409 item_closed` for a file of an accepted item (reject or reopen the item first), `409 upload_completing` while the client's `/complete` copies it, `409 upload_moved` when someone moved it meanwhile. Audited (`upload.deleted`) |
| POST | `/uploads/{id}/revalidate` | S | Re-run the AI check | → `202 {status: "queued", upload_id}`; the new result replaces the newest one when it is ready; if the check fails, an earlier answer stays. Only a `clean` file (`409 upload_not_clean`) of an open request (`409 request_closed`), with AI checks on (`409 ai_checks_off`). Counts towards the firm's 60 checks an hour and 200 a day (`429`, also within a minute of asking for the same file), and a demo's 10 (`409 demo_ai_limit`); shares the per-firm item write rate; `503` when it could not be queued |
| GET | `/review-queue` | S | Items waiting for review; `no-store` | `?limit=50&cursor=` → page `{item, request:{id, title, period_start, period_end, due_date}, client, uploads, has_problem, waiting_since}`. `received` and `na_proposed` items of sent and in-progress requests (what the dashboard counts as awaiting review). Items with a file whose current AI result is `mismatch` or `unreadable` come first (`has_problem`), then by `waiting_since` (the first clean file's scan), oldest first. `item` and `uploads` are as in the request detail. A bad `cursor` → `422 invalid_cursor` |

### Notifications, audit, billing
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| GET | `/notifications` | S | The caller's own notifications, newest first; `no-store` | `?unread=false&limit=50&cursor=` → page `{id, kind, title, link_path, payload, read_at, created_at}`; header `X-Unread-Count` counts all the caller's unread ones, whatever the filter or page. `kind`: `upload_received`, `upload_infected`, `upload_mismatch` and `upload_unreadable` (the AI check of a file), `item_na_proposed`, `request_complete`, `recurrence_blocked` (the next request of a series waits because the plan's active clients are used up) and `recurrence_delayed` (it waits for the daily limits, from the second working day), each once per period; `payload` holds ids only, and the `period` of the `recurrence_*` kinds (`request_id`, and `upload_id` or `item_id`). The same unread news again (e.g. a second file for an item) moves its one row to the top with a new `created_at`. A bad `cursor` → `422 invalid_cursor`; unknown query parameters → `422` |
| POST | `/notifications/read` | S | Mark read | `{ids:[…]}` (1-100) or `{all:true}`, not both → `204`; ids that are not the caller's are ignored |
| GET | `/audit-events` | O | Audit log | `?action=&entity_type=&entity_id=&cursor=` → page |
| GET | `/billing/subscription` | O | Plan, status, usage vs limits | → `{…}` |
| POST | `/billing/checkout` | O | Paddle sandbox checkout params | `{plan_code, interval}` → `{price_id, customer_email, custom_data:{firm_id}, client_token}` |
| POST | `/billing/portal` | O | Paddle customer portal URL | → `{url}` |

### Client portal
| Method | Route | Auth | Purpose | Request → Response |
|---|---|---|---|---|
| POST | `/portal/session` | P (10/min/IP) | Exchange link token for `cf_portal` (only this POST does; opening `/p/{token}` never starts a session) | `{token}` (≤ 100 chars, else `422`; nothing is echoed) → `200 {firm_name, request_title}` and the `cf_portal` cookie (`__Host-cf_portal` over https; HttpOnly, Secure, SameSite=Lax, Max-Age 12 h); the same `404 not_found` for an unknown, malformed, revoked or expired link and for a draft or cancelled request or an archived client. A portal cookie already in the browser (another link, a preview) is ended and replaced. Counts the link's use; audited (`portal.session_started`, actor the client) |
| GET | `/portal/request` | C | Client view; `no-store` | → `{firm:{name, is_demo}, request:{title, due_date, status}, items:[{id, title, help_text, required, allow_multiple, status, status_note, uploads:[{id, filename, state, removable, warning}]}], is_preview}`; `removable` is false for a file sent through an earlier link (only staff remove it), in a preview, and once the item or request is done; items in checklist order; `status_note` only for `rejected` (the reviewer's note) and `na_proposed` (the client's own note); uploads are the client's own (and demo seed files), oldest first, without deleted or abandoned ones; `warning` is a fixed sentence when `state` is `warning`, else `null` |
| POST | `/portal/uploads` | C | Presign a PUT (D-36: to a staging key, never the final one) | `{item_id, filename (≤ 255; only the last path part is kept, display only), content_type (pdf, jpeg, png), size_bytes (1…25 MB; 5 MB on a demo, `422 file_too_large`)}` → `201 {upload_id, url, headers:{Content-Type}, expires_at}` (`no-store`; the URL lasts 5 min, signs the declared type and size, and is never logged). `403 preview_read_only` in a preview; `404` for an item of another request or firm; `409 request_closed` unless the request is sent or in progress; `409 item_closed` for an accepted or not-applicable item; `409 item_has_upload` when a single-file item already has a live file (a rejected item takes a new one); `409 item_upload_limit` at 20 live files per item; `402 plan_limit_exceeded` when the firm's storage would pass its plan limit (counting the declared size of uploads presigned in the last 15 minutes and not yet counted, whose staged file may still land) or a demo has started 20 uploads |
| POST | `/portal/uploads/{id}/complete` | C | Confirm the PUT: checks the staged object (HEAD: size, type), copies it to the final key only if unchanged (ETag), deletes the staged one, counts it in the firm's storage and queues the malware scan | → `202 {state:"checking"}`, or `202 {state:"file_rejected"}` when the object is not what was declared or changed while being checked (both objects deleted). `409 upload_not_received` before the PUT has landed and `503 upstream_unavailable` when storage is down (both can be retried); `409 upload_not_pending` once completed (or deleted meanwhile); `402 plan_limit_exceeded` when the storage filled up since the presign, and `409 item_closed` / `409 request_closed` when the item or request closed meanwhile (checked before the copy and again when counting; the upload is then abandoned and its copy deleted); `404` for another link's upload; `403 preview_read_only`; `429 rate_limited` (§5). Audited (`upload.completed`) |
| DELETE | `/portal/uploads/{id}` | C | Remove own upload (one made through this session's link) while its item is not accepted | → `204`; storage freed once counted; an item left with no clean file goes back to `missing`; removing the replacement of a rejected file makes the item `rejected` again, with the note. `409 item_closed` for an accepted item, `409 upload_completing` while a `/complete` is copying it, `409 upload_moved` when staff moved it meanwhile (reload), `409 request_closed`, `404`, `403 preview_read_only`. Audited (`upload.deleted`) |
| POST | `/portal/items/{id}/not-applicable` | C | "I don't have this" | `{note}` (required, ≤ 1000, no links: `422 note_required`) → `200` the portal view; the item becomes `na_proposed` for staff review and a sent request `in_progress`. Only from `missing` or `rejected` (`409 invalid_item_transition`); `409 request_closed`; `403 preview_read_only`. The client's note replaces a staff rejection note on that item. Audited (`item.na_proposed`, with the previous status; notes stay out of the audit log) |
| POST | `/portal/logout` | C | End session (or preview) | → `204`, session deleted and cookie cleared |

`C` routes need the `cf_portal` cookie of a live session: a client session slides to 2 h after each use, never past 12 h from its start; a staff preview never slides. Every failure (no cookie, expired, link revoked or expired, request cancelled, client archived, a staff cookie instead) gives the same `401 unauthenticated`. Expired sessions are deleted hourly (`portal.purge_expired_sessions`). Staff sign-in, logout and password reset delete that user's previews; a sign-in also ends a preview left open in that browser, whoever opened it. Writes check the link again under a lock: one replaced or revoked since the session check gives the same `401` (a file being completed is then dropped). Client actions are audited with the request, `link_id`, `visit_id` (the portal session), IP and browser.

Portal `state` values shown to clients: `uploading`, `checking` (scanning, or clean for less than a minute with the AI result still to come), `looks_good`, `warning` (the AI check found a `mismatch` or `unreadable` file and staff have not decided; other results show as `looks_good`), `rejected_by_staff`, `accepted`, `file_rejected` (infected/wrong type).

### Webhooks and ops
| Method | Route | Auth | Purpose |
|---|---|---|---|
| POST | `/webhooks/paddle` | W (`Paddle-Signature`, verify header name in Paddle docs) | Store raw event (idempotent), process in task, `200` fast |
| GET | `/healthz` | P | Liveness → `200 {"status": "ok"}`; checks no dependencies |
| GET | `/readyz` | I | `SELECT 1` as the app role + Valkey `PING` (timeouts 5 s / 2 s) → `200 {"status":"ok","checks":{"database":"ok","valkey":"ok"}}`, else `503` problem `upstream_unavailable` (the failing check is only logged as `readiness_check_failed`). Not in OpenAPI |
| GET | `/metrics` | I (Nginx denies public) | Prometheus exposition: `http_request_duration_seconds` (histogram; labels `method`, `route` = route name, `status` or `aborted`), `http_request_errors_total` (5xx + aborted). Not in OpenAPI |

## 5. Rate limits

Implemented in `app/core/ratelimit.py` (T1.7). It uses no FastAPI, so services can call it.

How it counts:
- Each limit is a sliding window: a sorted set in Valkey, updated atomically by a Lua script.
- Hits are timed by Valkey's own clock (`TIME`), and only allowed hits count.
- Keys are `rl:{scope}:{HMAC-SHA256(identity)}`, with the HMAC key derived from `SECRET_KEY`. No IP or email is stored, and none can be brute-forced back out of a key.

How routes and services use it:
- **Routes** use `app/core/deps.py::rate_limit(scope, "10/15m", key=…, fail_open=False)`.
  - The default key is `client_ip(request)`: IPv4 as is, IPv6 as its /64.
  - A `key` that returns `None` falls back to the client IP. It never skips the limit.
  - Key on resolved, server-side ids (the session id after lookup), never on raw cookies or headers.
- **Services** call `enforce(scope, parse_rate(...), identity(ip, email))`. `identity` trims, case-folds and JSON-joins the parts.
  - Check the wider scope first (per IP, then per IP + email).

Responses and failures:
- Over the limit → `429 rate_limited` + `Retry-After` (seconds, rounded up; correct even after a limit is lowered).
- Valkey unreachable → **fails closed** with `503 upstream_unavailable`.
  - Only the default authenticated per-session limit uses `fail_open=True`, so a Valkey outage cannot take the whole API down.

| Scope | Limit |
|---|---|
| `POST /auth/login` | 10 / 15 min per IP+email; 50 / 15 min per IP; separately, 10 wrong passwords in 15 min lock the account for 15 min |
| `POST /auth/signup` | 5 / hour per IP; 3 / hour per email address, registered or not (no inbox flooding); a refused password does not count |
| `POST /auth/password/forgot` | 5 / hour per IP; 3 / hour per email address, registered or not |
| `POST /auth/password/reset` | 20 / hour per IP |
| `POST /auth/invites/accept` | 20 / hour per IP |
| `POST /firm/invites` | 30 / hour per IP; 20 / day per firm (the email carries names the owner typed) |
| `POST /auth/verify-email` | 20 / hour per IP; 10 / hour per account with a live link |
| `POST /auth/mfa/*` | 30 / 15 min per IP; verify and recover also 10 / 15 min per account |
| `POST /demo/start` | 5 / day per IP; 200 active demo firms global |
| `POST /portal/session` | 10 / min per IP |
| `POST /portal/uploads` | 30 / hour per portal link (a new session does not reset it); fails closed |
| `POST /portal/uploads/{id}/complete` | 60 / hour per portal link; fails closed |
| Authenticated API (default) | 300 / min per session |
| `POST /requests/{id}/remind` | 1 / hour per request |
| `POST /requests` | 500 created / 24 h per firm (demo: 50), counted in Postgres under the firm lock |
| Client writes (`POST /clients`, `PATCH /clients/{id}`, `POST /clients/{id}/archive`) | 60 / min per firm (fail-open) |
| Template writes (`POST`, `PUT`, `DELETE /templates…`) | 60 / min per firm, all its sessions together (fail-open) |
| Item writes (`POST`, `PATCH`, `DELETE /requests/{id}/items…`; `PATCH`, `DELETE /uploads/{id}`) | 120 / min per firm, shared (fail-open) |
| `GET /uploads/{id}/download-url`, `/preview-url` | 120 / min per firm, shared (fail-open; each one writes an audit event) |
| Link writes (`POST /requests/{id}/send`, `/portal-link`, `/preview-portal`) | 30 / min per firm (fail-open) |
| Emails carrying a portal link (send, `send_now`, rotate, remind; a rejection or completion counts too, but is saved without its email instead of refused, and an automatic reminder moves to the next working day) | 10 / day per recipient address (`+tags` ignored), across firms; 30 / day per firm; 60 / day in total; of these, automatic ones (reminders, recurring requests) at most 20 / day per firm and 40 / day in total (fail-closed; demo firms send nothing and are exempt) |
| Portal routes (`C`) | 300 / min per portal session (fail-open) |
| `GET /dashboard/summary` | Default session limit; answers come from the 30 s per-firm cache, so only a write or an expired entry reaches Postgres (one firm-bounded query; while Valkey is down every call does) |

## 6. Plans (in `app/core/plans.py`)

| plan_code | Active clients | Staff users | Storage | Notes |
|---|---|---|---|---|
| trial | 10 | 2 | 1 GB | 14 days |
| solo | 25 | 1 | 10 GB | Sandbox price £15/mo |
| practice | 100 | 5 | 50 GB | £45/mo |
| firm | 300 | unlimited | 150 GB | £99/mo |
| demo | 10 | 1 | 100 MB | 24 h, 20 uploads, 10 AI checks |

Row caps (abuse caps, not plan features; archived rows count): clients 5,000 per firm (demo 50) → `409 client_limit_reached`; templates 200 (demo 20) → `409 template_limit_reached`.

"Active client" = client with ≥ 1 request in `sent`/`in_progress` in the current billing period. Until billing periods exist (P7) it is counted as of now. The limit is checked when a request is created (owner 2026-12-15) and again when one is sent (P4).

Request status machine (FR-REQ-02, `requests/status.py`): `draft → sent → in_progress → complete`, and any open status → `cancelled`. `sent` becomes `in_progress` when any item leaves `missing`; `sent`/`in_progress` becomes `complete` on its own once every required item is accepted or not applicable (a request with only optional items completes once all of them are done). `complete` and `cancelled` are final.
