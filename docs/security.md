# ClientFlow — Security

ClientFlow handles financial documents. Even though the portfolio demo uses synthetic data only, it is built as if real data were stored. **Any change touching auth, tenancy, uploads, tokens or secrets must satisfy this file and be reviewed by the `security-reviewer` subagent.**

## 1. Threat model (short)

| Asset | Threat | Primary controls |
|---|---|---|
| Client documents | Cross-tenant read; public bucket; link leakage | RLS + explicit filters; private bucket; 60 s presigned GET; download audit |
| Staff accounts | Credential stuffing, phishing | argon2id, lockout, rate limits, mandatory TOTP |
| Portal links | Forwarded/leaked email, link scanners | 256-bit token, hashed at rest, POST-to-exchange, expiry, rotate/revoke, scoped session |
| Uploads | Malware, oversized/disguised files | ClamAV, magic bytes, size verification, download only when `clean` |
| AI pipeline | Prompt injection inside documents | Document treated as untrusted data; output schema-validated enum; AI cannot accept items or call tools |
| Webhooks | Forged billing events | Signature verification, idempotency table, reconcile |
| Demo mode | Abuse (storage, AI quota, spam) | Per-IP/global caps, 5 MB files, no outbound email, 24 h expiry; row caps (50 clients, 20 templates, 50 requests a day) and per-firm write rates |
| Secrets | Leak via git/logs | gitleaks, `.env` ignored, structured logs with scrubbing |

## 2. Authentication

- Passwords: argon2id (argon2-cffi defaults or stronger); 12–128 chars. Reject common passwords: the bundled list is the SecLists top 10k plus every 12–128-character entry of its top 1M, 56k entries; the top 10k alone is almost entirely shorter than 12. Also reject single-repeated-character passwords and anything resembling the email.
- Primitives live in `app/core/security.py` (T2.1); services compose them:
  - `password_problems()`: 12–128 characters, valid Unicode, not one repeated character, not in the bundled list (`app/core/data/common_passwords.txt.gz`, SecLists, MIT; compared after NFKC + case folding), and not the email, its local part or containing a local part of 4+ characters.
  - `hash_password`/`verify_password`: argon2id with argon2-cffi defaults (t=3, m=64 MiB, p=4).
    - At most 2 concurrent hashes per process. Each takes 64 MiB, and an uncapped burst could kill the 400 MB API container. Call them from sync code, never directly inside `async def`.
    - A missing hash or unusable password still runs one verification, so unknown and demo users take the same time.
    - `password_needs_rehash` lets login upgrade old hashes.
  - `new_token()`: `token_urlsafe(32)` plus its SHA-256 for storage. `constant_time_equals` for comparisons.
  - TOTP: a 160-bit base32 secret. `verify_totp` requires a timezone-aware time and returns the matched time step.
    - Replay protection (`users.mfa_last_totp_step`): a code is accepted only through an atomic `UPDATE … WHERE mfa_last_totp_step IS NULL OR mfa_last_totp_step < :step`.
    - MFA verify is rate-limited per account and per IP, and failures count toward lockout.
    - The enrolment QR and URI carry the secret: `Cache-Control: no-store`, never logged, and only served before `mfa_enabled_at`.
  - `qr_svg_data_uri`: segno SVG, inline, with no external request.
  - `encrypt_field`/`decrypt_field`: Fernet with `FIELD_ENCRYPTION_KEY`. Fernet is AES-128-CBC + HMAC-SHA256, kept over AES-256-GCM: approved, authenticated, and with no nonce handling of our own. Key rotation (MultiFernet with a previous key, plus a re-encrypt task) is a follow-up.
- Lockout: 10 failures / 15 min per account → `locked_until` for 15 min; generic error messages; constant-time compare.
  - The window is a Valkey sliding window (`auth.login_failure`); `users.failed_login_count` counts failures since the last success and is informational.
  - Attempts while locked do not count and do not extend the lock. A correct password is refused while locked.
  - Anyone can lock a known account by guessing wrongly; the lock is short, and a password reset clears it.
  - Wrong second-factor codes (TOTP or recovery) also have caps of their own (`lockout.count_mfa_failure`), because whoever reaches that step has the password:
    - 5 in 15 minutes (`auth.mfa_failure`) lock the account for 15 minutes;
    - 20 in 24 hours (`auth.mfa_failure_daily`) lock it for 24 hours and email the user (`mfa_failures`, no token, a link to `/reset`). At most one email a day, because attempts while locked do not count. Demo accounts get no email.
    - A lock never shortens a longer one. `auth.account_locked` records `reason` (`failures`, `mfa_window` or `mfa_daily`) and is written only when the lock gets longer. Only expiry or the first password reset in 24 hours ends the daily lock. That reset calls both `lockout.clear` and `lockout.reset_windows` (which empties the three failure windows), or the next typo would lock the account again. A successful sign-in empties nothing, because whoever guessed may still have the password.
- Password reset (`modules/auth/password_reset.py`, D-30):
  - `forgot` answers `202` with no body for any address; only a non-demo account in a firm gets an email. 3 per hour per address (registered or not), on top of 5 per IP. Timing differs by a few database writes for a known address, as with sign-up.
  - The link is a 256-bit single-use token (hash stored), 30 minutes; asking again adds a link and leaves older ones valid until one is used. The email carries no firm or person name.
  - `reset` checks the password rules (errors on `new_password`), hashes outside any transaction, then under the user's row lock claims the token atomically. The link only works while the user still belongs to a firm, and is judged (expiry included) again at that point. It sets the password, marks the email verified (the link proves the mailbox), uses up every outstanding reset and verify link, and revokes every session of the user in every firm.
  - The first reset in 24 hours that has something to lift (a lock or counted failures; `lockout.may_lift_by_reset`, `auth.reset_unlock`) also lifts the lockout (`lockout.clear`, then `lockout.reset_windows` after commit); later ones that day leave the lock and the failure windows alone. Otherwise someone holding only the mailbox could reset after every few wrong codes and guess without limit. `auth.password_reset` records `lock_lifted`. Known gap: a database failure after the allowance is taken rolls the reset back but keeps the allowance used, so a retry that day leaves the lock (it expires on its own).
  - MFA and recovery codes stay: the mailbox alone must not get past the second factor. A reset does not sign the user in.
  - Unknown, used, expired and verification tokens all give `422` on `token` (`invalid_or_expired`); a refused password leaves the link usable. Password attempts on one link are limited only by 20 per hour per IP: unlike verify-email, the caller already holds a live link and proves nothing by guessing.
- Members and invites (`modules/firms/members.py`, D-30):
  - Owner-only routes use `require_owner`; another firm's user, or nobody, gives the same `404` on removal.
  - Removing a member deletes the membership and revokes that user's sessions in this firm in one transaction. Membership is checked unlocked first (no locks on other firms' users), then lock order users (`FOR NO KEY UPDATE`) → memberships (the target's and every owner's row, in id order) → sessions → the invitations they sent, which are cancelled. Two owners removing each other at once leave exactly one owner, and the last owner cannot be removed (`409`).
  - Owner rights are re-checked inside the locked transaction of every owner action (`firms.service.confirm_owner`, or the locked owner rows on removal): the session check ran in an earlier transaction, and an owner removed meanwhile gets `403`. Firm rows are locked `FOR NO KEY UPDATE`, so the lock order firms → memberships of invite and settings never meets removal, which locks no firm.
  - Invitations: 256-bit single-use link (hash stored), 7 days, bound to the invited address and role. Pending invitations take a seat, checked under the firm's row lock; a new invitation to the same address replaces the old one. Demo firms cannot invite. 20 per firm per day, because the email carries the firm and inviter names from our domain (names are single-line and link-free). Each invitation records its sender (`auth_tokens.invited_by`). Owners can list pending invitations and cancel one, which uses the token up and frees its seat; removing a member cancels the invitations they sent in the same transaction, so a removed owner cannot rejoin through an address they control. Invitations sent before the sender was recorded have no sender and survive the sender's removal until they expire (at most 7 days after the release).
  - Names (firm, person) are one line and must not look like a link: no `://`, no `www.`, no bare domain such as `pay-secure.com` (`core.validation.looks_like_link`, checked at the API and again on the queued email). `J.Smith` is refused for the same reason; `J. Smith` is fine.
  - Accepting refuses deleted and demo firms like a bad link. `GET /firm/members` is `no-store`.
  - Known gaps (one firm per account, D-30): someone removed from their only firm keeps their account, so they cannot be invited back; and anyone can sign up with a person's address to stop them accepting invitations (a reset then only makes them owner of that firm).
  - An address that already has an account is invited like any other, so the owner learns nothing; accepting gives `409`, seen only by the mailbox holder. Accepting creates the user already verified (the link proves the mailbox), checks the password rules and the seats again, and does not sign in: the new member logs in and sets up MFA.
- Login (`modules/auth/login.py`): unknown address, wrong password, unverified, locked and no-firm all answer the same `401` and run one argon2 verification. A known account also writes an audit event (`auth.login_failed` with a reason), so timing differs by a few database writes. Attempts on a locked account write nothing, so they cannot grow the audit log. A successful login ends the session the browser already held, upgrades an outdated password hash, and opens the new session in the user's oldest firm.
- MFA: TOTP (pyotp, 30 s, ±1 step); secret encrypted with `FIELD_ENCRYPTION_KEY`; 10 recovery codes hashed; MFA mandatory for all non-demo staff before any `S` endpoint.
  - Flow (`modules/auth/mfa.py`): each `enroll` replaces the pending secret; the first valid code enables MFA and creates the recovery codes; passing MFA rotates the session token and the CSRF token.
  - Recovery codes are 80 random bits, shown once, single use; case, spaces and hyphens are ignored. Stored as HMAC-SHA256 under a key derived from `SECRET_KEY`, so rotating that key invalidates them (users then need their authenticator).
  - Wrong codes (audited `auth.mfa_failed`) count toward the same lockout as wrong passwords; a locked account is refused even with a right code.
  - Limits: someone who already has the password gets at most 20 code guesses a day (roughly 0.006% per day: TOTP only, 3 valid steps per guess), and the user is emailed when they are used up. Someone who also controls the mailbox gets at most about 40 a day (one lock-lifting reset a day), and the warning email goes to that mailbox. The same person can keep the account locked for 24 hours at a time; the first reset in a day ends that. Whoever has the password can enrol first on an account that has no MFA yet. A user who loses both the authenticator and the recovery codes has no self-service way back.
- Sessions (`modules/auth/sessions.py`; dependencies `current_session`, `current_staff`, `require_owner` in `core/deps.py`): random 256-bit token in the session cookie (HttpOnly, Secure, SameSite=Lax, Path=/, no Domain; named `__Host-cf_session` when `APP_BASE_URL` is https, which production enforces, and `cf_session` on local http: `core/cookies.py`, D-34); only SHA-256 stored; 12 h idle, 7 d absolute; a session that has not passed MFA ends 15 minutes after it starts, however busy (`PRE_MFA_LIFETIME`, checked in `resolve` and again in `rotate_after_mfa`) (`last_seen_at` is written at most once a minute); rotate token on MFA verify and privilege change; revoke all on password reset/member removal (the schema does not tie a session to a membership: `remove_member` must revoke that user's sessions for the firm in the same transaction). `resolve_session` also ignores revoked and expired sessions, sessions of deleted or expired-demo firms and of users no longer members (defence in depth).
- Audit trail: written only through `app/modules/audit/service.py::record(db, firm_id, actor, action, entity, *, metadata, request_meta)` inside the same `tenant_session` as the change (it refuses a session for another firm, and RLS rejects one too). Actions are `AuditAction` constants (`modules/audit/actions.py`). Metadata carries ids and field names, never secrets:
  - secret-looking keys are stored as `[redacted]`;
  - URL query strings, DSN passwords and `token=`-style values inside strings are redacted;
  - emails are kept, so the owner sees who was invited or removed;
  - the JSON is capped at 4 KB.

  Besides the P2 auth and member events, these are audited (owner 2026-12-15): item accepted, rejected, not applicable, note changed and removed (ids and statuses only, never the note); client email changed (old and new address) and client archived (the request ids it cancelled). Each can close a request or redirect where a client's emails and links go.

  IP and user agent come from `deps.request_meta`. The user agent is stripped of control characters and cut to 512.
- `clientflow_app` cannot UPDATE/DELETE `audit_events` or draw ids from its sequence. The app cannot DELETE `firms` either (D-28), because a firm delete cascades its audit rows (FK cascades run as the table owner); firms are soft-deleted and hard deletes need the P7 maintenance path. Limit: an INSERT may still supply explicit ids (`OVERRIDING SYSTEM VALUE`), so ids are not tamper-evident.
- Email tokens (verify, reset, invite): 256-bit, hashed, single use, expiry 24 h / 30 min / 7 d.
- Auth emails (`modules/auth/emails.py`, task `emails.send_auth_email`):
  - The raw link travels only in the Celery message, never through the outbox. It sits in Valkey until a worker takes it (with `appendonly yes`, also in the AOF until rewritten), so Valkey stays internal; the message expires with the link.
  - Celery's logs and events show redacted `argsrepr`/`kwargsrepr` headers (also on retry), and `celery inspect` reports a redacted request (`RedactedRequest`). The message body still holds the arguments: never dump or paste queue contents. Adapter errors carry a status and error name only.
  - With the broker unreachable, `enqueue_auth_email` returns False instead of raising, so the response does not differ for addresses that would get an email.
  - The queued context is validated again before sending: one recipient, known fields, names on one line, and a link whose scheme and host are those of `APP_BASE_URL`.
- Sign-up (`modules/auth/service.py`) does not reveal whether an address is registered:
  - same `202` and no body; the password is hashed before the lookup, so both paths cost about the same (not identical: a new account also writes its firm, membership, token and the copied system templates, about 20 rows; argon2 dominates);
  - an existing account is never modified, so nobody can change another person's password or names by signing up with their address. Unverified: a new verification link (older links stay valid until one is used). Verified: a "you already have an account" email. Demo: nothing;
  - 3 sign-ups per hour per address, on top of 5 per IP;
  - the verification email carries no firm or person name, because anyone can sign up with someone else's address;
  - verifying takes the link **and** the sign-up password, so someone who registers another person's address cannot get the account activated by its owner. A wrong password leaves the link usable; guesses are limited to 10 per hour per account;
  - an owner whose address was registered first recovers through password reset, which also marks the email verified. Whoever registered it could never verify, so they never signed in: there is no MFA, no member and no invite of theirs to undo (D-30);
  - login gives unverified accounts the same generic `401` and no session, otherwise sign-up would reveal which addresses have accounts.
- Demo users: no password, no MFA, `is_demo=true`, session limited to their demo firm, cannot change email/password, cannot invite.

## 3. Client portal tokens

- Token: 256 bits, URL-safe (a link's is `core.security.portal_token`, below; a preview's is random); stored as SHA-256 in `portal_links.token_hash`; URL `/p/{token}`.
- Landing page sets `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, contains no request data until the button POST succeeds.
- Link validity: until the end of the day 14 days after the due date (after today, for a link issued once the due date has passed), in the firm's time zone; a due-date change moves the live link's expiry. Reusable within window (mail scanners prefetch) but a GET never creates a session.
- The raw token exists only in the URL inside the client's email; no response, row or log holds it. It is `HMAC-SHA256(key derived from SECRET_KEY, outbox message id)` (D-42), so a retried send rebuilds the identical email. A database leak alone cannot produce it; `SECRET_KEY` together with the database can, for links still live. Rotating `SECRET_KEY` leaves sent links working and fails emails still queued; the next review email of a request then replaces its link.
- Emails about a review ("please replace", "all done") and reminders reuse the live link instead of issuing one (D-43). They issue a link, audited as `portal.link_rotated` by `system`, only when none is live or its token cannot be rebuilt, and never for a cancelled request, an archived client or an address changed since they were queued.
- The Outbox (T5.5) never shows the link: the preview is rendered without it, with a note in its place, and a provider's own error text is reduced to `refused`. The HTML is served with CSP `sandbox; default-src 'none'`, and the page shows it as `srcDoc` in an `<iframe sandbox="">` (no scripts, forms, popups or access to our origin). "Open as client" sits outside the frame and opens a staff preview session.
- Replies go to the staff member who sent or reviewed, unless they had left the practice by the first send attempt.
- A queued email is dropped (`failed`) if its link no longer works (replaced, cancelled, expired, client archived or email changed) or it is over 24 h old (4 days for an automatic reminder, which waits for working hours over a weekend).
- Email abuse: anyone can sign up and type any address as a client's, so link emails are capped per recipient address (10 a day, `+tags` ignored, across firms), per firm (30 a day) and in total (60 a day, leaving room in Resend's 100 for sign-up and reset emails), failing closed. Automatic emails (reminders, recurring requests) also have lower caps, 20 a day per firm and 40 in total, so they cannot block staff from sending or from replacing a leaked link. A recurring series pauses while nobody at the practice has signed in for 90 days, and series are capped per client and per plan (D-45). The caps are checked together (`ratelimit.enforce_all`): an email one of them refuses uses up none. Past a cap, send, rotate and the manual reminder are refused, an automatic reminder waits for the next working day, the next request of a series for the next hourly scan; a review is saved and its email is not sent. Staff and firm names in the From header are quoted and may not look like links, and MIME encoded words are broken in every subject and From line, so they cannot smuggle one in.
- Portal session: separate cookie `cf_portal`, 2 h sliding within an absolute cap (12 h; database CHECK), scoped to one request; can only list that request, presign/complete/delete own uploads (`uploads.link_id` = the session's link), mark N/A.
- `/p/{token}` keeps the token in the address bar until the button is pressed (a client can refresh, or open it in another browser); `replace` then takes it out of Back. The browser's global history keeps the visit and the link is reusable until it expires, so signing out does not protect a shared computer: the signed-out page says to clear the history, and staff can replace the link. Accepted risk (T4.9).
- Staff "Open as client" creates a portal session with `created_by_staff` set and an audit event; the portal shows a "Preview" banner. Previews are read-only (no upload, delete or N/A), last at most 2 h without sliding, and end when the member is removed; staff sign-in, logout and password reset also delete that user's previews, and a sign-in ends a preview left open in the same browser by anyone.
- Portal access ends when the link is revoked or expires, the request is cancelled, or the client is archived (checked in `resolve_portal_token` / `resolve_portal_session`). Rotating, cancelling and changing the client's email revoke every live link of the request (email change: all of the client's requests). Every portal write checks the link again under a row lock (`sessions.lock_live_link`), so a write already past the session check cannot outlive a revoke.

## 4. Authorization and tenancy

- Every staff endpoint depends on `current_staff` (session + MFA) and optionally `require_owner`.
- Every DB transaction for tenant data opens via `tenant_session(firm_id)` which sets `app.current_firm` (transaction-local).
- Postgres RLS enabled **and forced** on every tenant table; app role has no `BYPASSRLS`. The only BYPASSRLS role is the NOLOGIN `clientflow_definer`, which owns the pre-tenant SECURITY DEFINER functions (D-27, `database.md` §4); dev adds `clientflow_readonly`. `app.current_firm` is re-set at the start of every transaction, so a value pinned on a pooled connection cannot leak; SQL injected as the app could still set it, which is why queries only ever use bound parameters.
- Cross-tenant ids return **404** (never 403).
- Pre-tenant lookups only via the `SECURITY DEFINER` functions listed in `database.md` — adding one requires a `decisions.md` entry.

## 5. CSRF, CORS, headers

- Double-submit: CSRF cookie (`__Host-cf_csrf` over https, `cf_csrf` on local http; not HttpOnly) + `X-CSRF-Token` header on every non-GET; plus SameSite=Lax. `create_app` applies `core/csrf.py::csrf_protect` to every route, so new routes are covered by default. A new token is set by `GET /auth/csrf`, on login, after MFA and on logout. Over https only the prefixed names are read, by the API and by the web app, so a cookie planted under the plain name by another subdomain is ignored.
- No CORS for the app (same origin). Webhook routes exempt from CSRF (signature instead).
- Nginx headers: `Strict-Transport-Security: max-age=31536000; includeSubDomains`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` (portal landing: `no-referrer`), `Permissions-Policy: camera=(), microphone=(), geolocation=()`, `X-Frame-Options: DENY`.
- CSP (set by Next.js): `default-src 'self'; img-src 'self' data: blob: https://<account>.r2.cloudflarestorage.com; connect-src 'self' https://<account>.r2.cloudflarestorage.com https://*.paddle.com; frame-src https://*.paddle.com; script-src 'self' 'nonce-…' https://cdn.paddle.com; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'`. Verify the Paddle.js domains in Paddle's docs.

## 6. File handling

- Allowed types: PDF, JPEG, PNG. Declared type must be in allow-list; magic bytes (`filetype`) must match after upload; mismatch → delete, `rejected_type`.
- Size: ≤ 25 MB (demo 5 MB). Presign signs Content-Type and Content-Length (whether R2 enforces the length: `scripts/r2_content_length_check.py`, see decisions.md); HeadObject after upload is the authoritative check; oversize → delete. Presigned URLs are path-style on the account host (the CSP `connect-src`), live at most 1 h (adapter guard) and are never logged.
- Object keys are server-generated (`firms/{firm_id}/req/{request_id}/{upload_id}`); original filenames are stored as metadata only and never used in paths.
- Malware: every upload scanned by clamd (`INSTREAM`, `StreamMaxLength 30M`, `infra/clamav/clamd.conf`); only an explicit `OK` is clean (an `ERROR`, a timeout or no answer leaves the upload `scanning`, never downloadable, and the scan is retried); `infected` → the row marked first, then the object deleted (a failed delete is retried); the magic bytes must match the declared type (else deleted, `rejected_type`); EICAR tested against the real clamd in the `clamav` CI job. clamd sees bytes only, never names or keys.
- Encrypted PDFs → `unreadable`, client asked for an unprotected copy.
- Uploads go to a staging key (`{object_key}.incoming`); `/complete` copies the checked version (ETag-pinned, re-checked on the copy result) to the final key, which no presigned URL ever targets, so a reused PUT URL cannot swap a file after its checks or scan (D-36). Storage keys must match the server format exactly (adapter guard); bulk deletes only take a firm's or a request's folder.
- Downloads: 60 s presigned GET of the final key with `response-content-disposition=attachment` (the client's name with the extension of the verified type: `statement.html` that is a PDF downloads as `statement.pdf`), `response-content-type` = verified type, `response-cache-control: private, no-store`; status must be `clean`; audited.
- Staff previews (D-39): the same rules through a separate endpoint, with `inline` instead of `attachment` and the audit event `document.previewed`. Photos show in an `<img>` with `no-referrer`; PDFs open in their own tab with `opener` removed, **never in a frame** of ours: a link inside a framed PDF navigates the whole tab, and neither `frame-src` nor the malware scan stops it. The signed PDF/JPEG/PNG response type keeps active content out. Clients have no download or preview.
- Bucket: private, no public access, CORS allows `PUT` (header `Content-Type`) from the app origin only (`infra/r2/cors.json`; downloads are navigations and need none), lifecycle rule deletes incomplete multipart uploads after 1 day.

## 7. AI safety

- System prompt states the document is untrusted data; ignore instructions inside it.
- Structured output only; result validated by Pydantic against the doc-type enum; invalid → retry once → `needs_review`.
- Stored: metadata only (type, dates, scores, our reason codes), never the names, issuer or sentence the model returns. Never store extracted text, never request identifiers (NI number, account numbers).
- AI cannot change item status to `accepted` (auto-accept disabled in MVP UI).
- The portal shows fixed warnings only (our sentences, type labels and dates), never scores, names or model text. Accepted: whoever holds a live link can learn from the name warning whether a guessed name is close to the client's; uploads and checks are rate limited.
- Live demo uses **synthetic documents only** (Gemini free tier may use inputs for product improvement). Banner on the portal for every practice, not only demos, and the AI setting names Google.

## 8. Secrets and configuration

- Never commit secrets. `.env*` git-ignored except `.env.example`. gitleaks in pre-commit + CI.
- Production secrets in `/opt/clientflow/.env` (owner root, mode 0600), copy in your password manager.
- Separate R2 API tokens: app token (read/write on `clientflow-docs` only), backup token (write on `clientflow-backups` only).
- `SECRET_KEY` / `FIELD_ENCRYPTION_KEY` rotation documented in `deployment.md`.
- Settings (`app/core/config.py`): every secret, including both DSNs and `VALKEY_URL`, is `SecretStr` (masked in `repr`/logs). `pydantic.ValidationError` keeps the raw input in `.errors()`/`.json()` and in validator locals, so `get_settings()` converts it into `SettingsError`, whose message names variables only and which chains no exception (`__cause__`/`__context__` are `None`). Never log or return `Settings` as a whole. In production, startup fails unless secrets are present (blank counts as missing) and strong enough (`SECRET_KEY` >= 64 chars, valid Fernet key), `DATABASE_URL` does not use `clientflow_owner` and differs from `MIGRATIONS_DATABASE_URL`, and public URLs are https and not loopback. When Sentry/structlog arrive (T1.3, P8): `include_local_variables=False`, no `show_locals`.
- Claude Code is denied reading `.env` files (`.claude/settings.json`).

## 9. Logging and privacy

- Never log: passwords, tokens, cookies, Authorization headers, presigned URLs, document contents, AI raw output.
- Client emails in logs are masked (`j***@example.com`) by the scrub processor in `app/core/logging.py`. The processor also redacts values whose key names a secret: it matches key segments (snake, kebab and camel case), e.g. password, token, cookie, auth/authorization, bearer, jwt, csrf, session, api/private/access key, secret, credentials, dsn, presigned, signature, otp/totp/mfa, pin, refresh/recovery. In every string, including the event and the exception text, it strips URL query strings (presigned signatures), single-use tokens in URL paths (43 URL-safe characters in mixed case, the `new_token()` shape), Bearer/Basic credentials, `secret=value` pairs, DSN passwords and Pydantic `input` echoes. It applies at any depth, including Pydantic models and dataclasses. Standard-library loggers (uvicorn, SQLAlchemy, httpx) go through the same processor; `uvicorn.access` is silenced in code because its lines carry query strings. It is a safety net: still never pass those values to a logger. Tracebacks are logged without local variables; the access log (`request_finished`) never includes query strings. `X-Request-ID` from upstream is accepted only if it matches a strict pattern (no log or header injection); in production Nginx overwrites it, so clients cannot choose the id.
- Sentry: `send_default_pii=False`, scrub cookies/headers/bodies on `/portal/*` and `/auth/*`.
- Retention purge deletes documents after `retention_months`; demo firms deleted after 24 h.

## 10. Infrastructure

- Oracle VM: SSH key only, password auth off, non-root deploy user, `ufw` allow 22 (your IP if static), 80/443 from Cloudflare IP ranges only; Oracle security list mirrors this.
- Automatic security updates (`unattended-upgrades`); Docker images rebuilt weekly in CI.
- Postgres, Valkey, clamd, Prometheus not exposed outside the Docker network. Grafana behind Nginx basic auth (or Cloudflare Access free).
- Application rate limits (`app/core/ratelimit.py`, `app/core/deps.py`, api.md §5):
  - They key on `request.client.host`, with IPv6 collapsed to its /64 so rotating addresses does not buy fresh buckets. Forwarding headers are never parsed in app code, because clients can forge them.
  - Behind Nginx this is the real client IP only if uvicorn trusts the Nginx container. `--proxy-headers` alone trusts only 127.0.0.1, so prod also needs `--forwarded-allow-ips` set to the Nginx address only (never `*`) (T8). Nginx sets `X-Forwarded-For` from `$remote_addr`, which `real_ip_header CF-Connecting-IP` with `set_real_ip_from` limited to Cloudflare ranges has already resolved.
  - Without this, every client shares one bucket.
  - Identities are HMAC'd (key derived from `SECRET_KEY`) before reaching Valkey.
  - Limits fail closed (503), except the default per-session limit and the per-firm write rates (clients, templates, items: D-33), which fail open; the row caps in Postgres still hold while Valkey is down.
  - T8: Valkey `maxmemory-policy noeviction`, because eviction would silently drop `rl:` keys and Celery data.
- Request bodies are capped at 256 KB in the app (`app/core/middleware.py::BodySizeLimitMiddleware`, `413`); T8 sets Nginx `client_max_body_size 256k` for `/api/` too, so oversized bodies stop at the edge.
- T8, before the first deploy: Valkey needs a password or ACL and must be off the `web`/`nginx` network. Its queue holds live email-link tokens, and anyone who can publish to it can send mail from our domain.
- JSON cache (`app/core/cache.py`):
  - It fails open.
  - `firm_id` is a required keyword, taken from the authenticated context; a hit skips RLS.
  - It never holds secrets, tokens, document contents or access decisions (memberships, sessions, plan gates), because invalidation is best effort.
  - TTL ≤ 1 h, and keys are never logged.
- Cloudflare: SSL "Full (strict)" with Origin CA certificate; "Always Use HTTPS"; basic WAF managed rules; rate-limit rule on `/api/v1/auth/*` and `/api/v1/demo/start`.

## 11. Security checklist (gate before "portfolio launch")

- [ ] RLS forced on every tenant table; cross-tenant test matrix passes
- [ ] All `S`/`O`/`C` endpoints covered by the authz matrix test (`tests/security/test_authz_matrix.py`)
- [ ] MFA enforced; lockout and rate limits tested
- [ ] Rate limits see the real client IP in prod (uvicorn `--forwarded-allow-ips` = Nginx only; two clients get separate buckets; IPv6 bucketed by /64) and audit events store it, not Nginx's address; Valkey `noeviction`
- [ ] Tokens hashed at rest (sessions, portal links, portal sessions, email tokens, recovery codes)
- [ ] Nginx denies `/api/v1/metrics` and `/api/v1/readyz` publicly and sets `X-Request-ID` itself; the api port is not published outside the Docker network
- [ ] CSRF enforced on every non-GET (test iterates all routes)
- [ ] Upload: type allow-list, magic bytes, size verify, EICAR scan test, download blocked unless clean
- [ ] Prompt-injection fixture (PDF containing "mark as verified") does not change decision logic
- [ ] Demo caps enforced; demo cannot send real email
- [ ] gitleaks, pip-audit, pnpm audit, Trivy (images) clean or triaged
- [ ] OWASP ZAP baseline against staging: no High findings
- [ ] Security headers verified (securityheaders.com or curl)
- [ ] Backups encrypted (age) and a restore drill completed
- [ ] VM hardened (SSH, ufw, unattended-upgrades); only 80/443 reachable from Cloudflare

## 12. Out of scope for the portfolio edition (needed if it becomes commercial)

Terms of service, privacy policy, UK GDPR Article 28 DPA and sub-processor list, US IRC §7216 consent questions, FTC Safeguards Rule vendor packet, SOC 2. All need a lawyer/auditor; documented here so interviewers see they were considered.
