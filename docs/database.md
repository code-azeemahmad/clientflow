# ClientFlow — Database

PostgreSQL 18. Migrations with Alembic (`apps/api/alembic/`). **Every schema change goes through a reviewed migration; never edit an applied migration.**

## 1. Conventions

- Primary keys: `uuid DEFAULT gen_random_uuid()` (except `audit_events`: `bigint GENERATED ALWAYS AS IDENTITY`).
- Timestamps: `timestamptz` in UTC; firm timezone applied only in reminders, digests and UI.
- Enumerations: `text` + `CHECK (... IN (...))`, not Postgres enum types (easier to change).
- Tenant tables: `firm_id uuid NOT NULL REFERENCES firms(id) ON DELETE CASCADE`, **RLS enabled + forced**, composite indexes start with `firm_id`.
- Links between tenant rows are **composite tenant FKs** (D-31): a referenced parent has `UNIQUE (firm_id, id)` and the child has `FOREIGN KEY (firm_id, <x>_id) REFERENCES <parent>(firm_id, id)`, so the database rejects a link to another firm's row (FK checks ignore RLS). Optional links use `ON DELETE SET NULL (<x>_id)` (PG 15+ column list), never plain `SET NULL`, which would also null `firm_id`. A user a tenant row must name as a **current member** references `memberships(firm_id, user_id)` (assignee, notification recipient); history columns (`created_by`, `reviewed_by`) reference `users` and the service checks membership on write.
- Secrets: tokens stored as SHA-256 (`bytea`); TOTP secrets encrypted with `FIELD_ENCRYPTION_KEY` (Fernet) before storage; never raw.
- Plan limits live in code (`app/core/plans.py`), not in tables.
- Extensions: `citext` (emails, migration 0001), `pg_trgm` (client search, migration 0005), `pgcrypto` not needed (`gen_random_uuid()` is core). Both are trusted extensions created by `clientflow_owner` (`helpers/extensions.py`, plain `CREATE EXTENSION`), dropped by the downgrade of the migration that created them.
- Naming: tables plural snake_case; FKs `<entity>_id`; indexes `ix_<table>_<cols>`; constraints `ck_/uq_/fk_` prefixes (set via SQLAlchemy `naming_convention` in `app/core/db.py`). Pass `name=` explicitly for every `CheckConstraint` (`ck_<table>_<name>`), for partial unique indexes (e.g. `uq_clients_firm_email … WHERE archived_at IS NULL`) and for expression/GIN indexes (e.g. the `gin_trgm_ops` index), which have no usable column name. Names over 63 characters are truncated with a hash.

## 2. Entity relationships

```text
firms 1─* memberships *─1 users 1─* sessions
users 1─* auth_tokens, mfa_recovery_codes
firms 1─* clients 1─* document_requests 1─* request_items 1─* uploads 1─* classifications
firms 1─* checklist_templates 1─* template_items
request_series 1─* document_requests
document_requests 1─* portal_links 1─* portal_sessions
document_requests 1─* email_messages
firms 1─1 subscriptions   memberships 1─* notifications   firms 1─* audit_events
webhook_events (global, idempotency)
```

## 3. Tables

### 3.1 Global (no RLS)

```sql
users(
  id uuid PK, email citext NOT NULL UNIQUE,
  password_hash text,                                   -- argon2id; NULL for demo users
  full_name text NOT NULL CHECK (length(full_name) <= 120),
  is_demo bool NOT NULL DEFAULT false,
  email_verified_at timestamptz, mfa_secret_enc bytea, mfa_enabled_at timestamptz,
  mfa_last_totp_step bigint,                            -- last TOTP step accepted (replay guard)
  failed_login_count int NOT NULL DEFAULT 0, locked_until timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), last_login_at timestamptz)

sessions(
  id uuid PK, user_id uuid NOT NULL → users ON DELETE CASCADE,
  firm_id uuid NOT NULL → firms ON DELETE CASCADE,
  token_hash bytea NOT NULL UNIQUE, mfa_verified bool NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), last_seen_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL, revoked_at timestamptz, ip inet, user_agent text,
  CHECK (octet_length(token_hash) = 32), CHECK (length(user_agent) <= 512))   -- service truncates UA
  INDEX ix_sessions_user_id (user_id), INDEX ix_sessions_expires_at (expires_at)

auth_tokens(                                            -- verify_email | reset_password | invite
  id uuid PK, purpose text NOT NULL CHECK (purpose IN ('verify_email','reset_password','invite')),
  user_id uuid → users ON DELETE CASCADE, firm_id uuid → firms ON DELETE CASCADE,
  email citext, role text CHECK (role IN ('owner','staff')),
  invited_by uuid → users ON DELETE SET NULL,           -- invite sender; NULL if unknown or deleted
  token_hash bytea NOT NULL UNIQUE, expires_at timestamptz NOT NULL, used_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (octet_length(token_hash) = 32),
  CHECK (purpose <> 'invite' OR (firm_id IS NOT NULL AND email IS NOT NULL AND role IS NOT NULL)),
  CHECK (purpose = 'invite' OR user_id IS NOT NULL),
  CHECK (purpose = 'invite' OR invited_by IS NULL))
  INDEX ix_auth_tokens_invited_by (invited_by) WHERE invited_by IS NOT NULL,
  INDEX ix_auth_tokens_firm_id_created_at (firm_id, created_at) WHERE purpose = 'invite' AND used_at IS NULL

mfa_recovery_codes(
  id uuid PK, user_id uuid NOT NULL → users ON DELETE CASCADE,
  code_hash bytea NOT NULL, used_at timestamptz)  INDEX (user_id)

webhook_events(                                         -- Paddle (MVP), email provider (V1)
  id uuid PK, provider text NOT NULL, event_id text NOT NULL, event_type text NOT NULL,
  payload jsonb NOT NULL, received_at timestamptz NOT NULL DEFAULT now(),
  processed_at timestamptz, error text, UNIQUE (provider, event_id))   -- app: no DELETE (replay guard)
```

> `sessions` carries `firm_id` but is resolved **before** the tenant is known, so it is accessed through `resolve_session(hash)` and is not RLS-protected. It is listed in the RLS-exemption allow-list in the schema test.

### 3.2 Tenant root

```sql
firms(
  id uuid PK, name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z0-9]+(-[a-z0-9]+)*$' AND length(slug) <= 63),
  country char(2) NOT NULL DEFAULT 'GB', timezone text NOT NULL DEFAULT 'Europe/London',
  ai_enabled bool NOT NULL DEFAULT true, ai_auto_accept bool NOT NULL DEFAULT false,
  ai_confidence_threshold numeric(3,2) NOT NULL DEFAULT 0.90 CHECK (ai_confidence_threshold BETWEEN 0.50 AND 0.99),
  retention_months smallint NOT NULL DEFAULT 12 CHECK (retention_months BETWEEN 3 AND 24),
  reminder_defaults jsonb NOT NULL DEFAULT '{}',        -- validated by Pydantic model ReminderDefaults
  storage_bytes_used bigint NOT NULL DEFAULT 0 CHECK (storage_bytes_used >= 0),
  plan_code text NOT NULL DEFAULT 'trial' CHECK (plan_code IN ('trial','solo','practice','firm','demo')),
  trial_ends_at timestamptz,
  is_demo bool NOT NULL DEFAULT false, demo_expires_at timestamptz,
  demo_uploads_used smallint NOT NULL DEFAULT 0, demo_ai_used smallint NOT NULL DEFAULT 0,
  created_at timestamptz NOT NULL DEFAULT now(), deleted_at timestamptz,
  CHECK (NOT is_demo OR demo_expires_at IS NOT NULL))
  INDEX ix_firms_demo_expires_at (demo_expires_at) WHERE is_demo
  -- RLS policy: id = current firm. Sign-up picks the firm id in the app and inserts the row
  -- inside tenant_session(new_id) (WITH CHECK on id). The app only soft-deletes (deleted_at);
  -- hard deletes cascade everywhere incl. audit_events and need the P7 maintenance path (D-28).

memberships(
  id uuid PK, firm_id uuid NOT NULL → firms ON DELETE CASCADE, user_id uuid NOT NULL → users ON DELETE CASCADE,
  role text NOT NULL CHECK (role IN ('owner','staff')),
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (firm_id, user_id))
  INDEX ix_memberships_user_id (user_id)                -- memberships_for_user()
  -- "at least one owner" enforced in service layer
```

### 3.3 Tenant data (RLS on every table)

```sql
clients(                                                -- migration 0005
  id uuid PK, firm_id uuid NOT NULL,
  display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 200),
  email citext NOT NULL CHECK (length(email) <= 320),
  secondary_names text[] NOT NULL DEFAULT '{}' CHECK (cardinality(secondary_names) <= 10),  -- element length: Pydantic
  phone text CHECK (length(phone) <= 40), external_ref text CHECK (length(external_ref) <= 100),
  notes text CHECK (length(notes) <= 2000),
  email_status text NOT NULL DEFAULT 'ok' CHECK (email_status IN ('ok','bounced','unsubscribed')),
  archived_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (firm_id, id))                                 -- composite FK target (D-31)
  UNIQUE INDEX uq_clients_firm_email (firm_id, email) WHERE archived_at IS NULL
  INDEX (firm_id, display_name); GIN INDEX ix_clients_display_name_trgm (display_name gin_trgm_ops)
  -- the trigram index spans all firms; RLS filters rows after the index scan

checklist_templates(
  id uuid PK, firm_id uuid NOT NULL,
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120), description text CHECK (length(description) <= 1000),
  default_recurrence text NOT NULL DEFAULT 'none' CHECK (default_recurrence IN ('none','monthly','quarterly','annual')),
  is_archived bool NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (firm_id, name), UNIQUE (firm_id, id))

template_items(
  id uuid PK, firm_id uuid NOT NULL,
  template_id uuid NOT NULL, FK (firm_id, template_id) → checklist_templates(firm_id, id) ON DELETE CASCADE,
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200), help_text text CHECK (length(help_text) <= 1000),
  expected_doc_type text NOT NULL DEFAULT 'other' CHECK (length(expected_doc_type) <= 64),  -- code: seed/doc_types.json (service)
  required bool NOT NULL DEFAULT true, allow_multiple bool NOT NULL DEFAULT true,
  position smallint NOT NULL CHECK (position >= 0),
  UNIQUE (template_id, position) DEFERRABLE INITIALLY DEFERRED)

request_series(
  id uuid PK, firm_id uuid NOT NULL,
  client_id uuid NOT NULL, FK (firm_id, client_id) → clients(firm_id, id),
  template_id uuid, FK (firm_id, template_id) → checklist_templates(firm_id, id) ON DELETE SET NULL (template_id),
  recurrence text NOT NULL CHECK (recurrence IN ('monthly','quarterly','annual')),
  anchor_date date NOT NULL, due_offset_days smallint NOT NULL DEFAULT 14 CHECK (due_offset_days BETWEEN 1 AND 90),
  lead_days smallint NOT NULL DEFAULT 3 CHECK (lead_days BETWEEN 0 AND 30),   -- 30 = MAX_LEAD_DAYS, used by due_recurrences()
  -- next_period_start: the day after the period the NEXT request asks for; that request goes out lead_days
  -- before it and is due due_offset_days after the period ends (D-45)
  next_period_start date NOT NULL, active bool NOT NULL DEFAULT true,
  created_at timestamptz NOT NULL DEFAULT now(), UNIQUE (firm_id, id))
  INDEX (next_period_start) WHERE active
  INDEX (firm_id, client_id); INDEX (firm_id, template_id) WHERE template_id IS NOT NULL   -- FK lookups

document_requests(
  id uuid PK, firm_id uuid NOT NULL,
  client_id uuid NOT NULL, FK (firm_id, client_id) → clients(firm_id, id),          -- clients are archived, not deleted
  series_id uuid, FK (firm_id, series_id) → request_series(firm_id, id) ON DELETE SET NULL (series_id),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  period_start date, period_end date, due_date date NOT NULL,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','sent','in_progress','complete','cancelled')),
  assigned_user_id uuid, FK (firm_id, assigned_user_id) → memberships(firm_id, user_id)
    ON DELETE SET NULL (assigned_user_id),              -- only a current member; removal unassigns
  created_by uuid NOT NULL → users,                     -- history: outlives membership (service checks it on write)
  reminders_enabled bool NOT NULL DEFAULT true,
  reminder_interval_days smallint NOT NULL DEFAULT 3 CHECK (reminder_interval_days BETWEEN 1 AND 30),
  overdue_interval_days smallint NOT NULL DEFAULT 2 CHECK (overdue_interval_days BETWEEN 1 AND 30),
  send_on_due_date bool NOT NULL DEFAULT true,
  max_reminders smallint NOT NULL DEFAULT 6 CHECK (max_reminders BETWEEN 0 AND 20),
  reminder_count smallint NOT NULL DEFAULT 0 CHECK (reminder_count >= 0),
  next_reminder_at timestamptz, last_reminder_at timestamptz, last_manual_nudge_at timestamptz,
  sent_at timestamptz, completed_at timestamptz, cancelled_at timestamptz, purge_after timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (period_end IS NULL OR (period_start IS NOT NULL AND period_start <= period_end)),
  CHECK (series_id IS NULL OR period_start IS NOT NULL),   -- NULLs would dodge the key below
  UNIQUE (firm_id, series_id, period_start),            -- recurrence idempotency; firm_id first, so a foreign
                                                        -- series id fails the FK, not this key (no existence probe)
  UNIQUE (firm_id, id))
  INDEX (firm_id, status, due_date); INDEX (firm_id, client_id, created_at DESC)
  INDEX (next_reminder_at) WHERE status IN ('sent','in_progress') AND reminders_enabled
  INDEX (purge_after) WHERE purge_after IS NOT NULL
  INDEX (firm_id, assigned_user_id) WHERE assigned_user_id IS NOT NULL; INDEX (created_by)

request_items(
  id uuid PK, firm_id uuid NOT NULL,
  request_id uuid NOT NULL, FK (firm_id, request_id) → document_requests(firm_id, id) ON DELETE CASCADE,
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200), help_text text CHECK (length(help_text) <= 1000),
  expected_doc_type text NOT NULL DEFAULT 'other' CHECK (length(expected_doc_type) <= 64),
  required bool NOT NULL DEFAULT true, allow_multiple bool NOT NULL DEFAULT true,
  position smallint NOT NULL CHECK (position >= 0),
  status text NOT NULL DEFAULT 'missing'
    CHECK (status IN ('missing','received','accepted','rejected','not_applicable','na_proposed')),
  status_note text CHECK (length(status_note) <= 1000),
  reviewed_by uuid → users, reviewed_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (request_id, position) DEFERRABLE INITIALLY DEFERRED,
  UNIQUE (firm_id, id),
  UNIQUE (firm_id, request_id, id))                     -- target for uploads' item FK (D-35, migration 0006)
  INDEX (firm_id, request_id, status); INDEX (reviewed_by) WHERE reviewed_by IS NOT NULL

uploads(                                                -- migration 0006
  id uuid PK, firm_id uuid NOT NULL,
  request_id uuid NOT NULL, FK (firm_id, request_id) → document_requests(firm_id, id) ON DELETE CASCADE,
  item_id uuid, FK (firm_id, request_id, item_id) → request_items(firm_id, request_id, id)
    ON DELETE SET NULL (item_id),                       -- the item is always in the upload's own request (D-35)
  uploaded_by_kind text NOT NULL CHECK (uploaded_by_kind IN ('client','staff','seed')),
  uploaded_by_user uuid → users,                        -- history; set exactly for staff uploads
  link_id uuid, FK (firm_id, request_id, link_id) → portal_links(firm_id, request_id, id)
    ON DELETE SET NULL (link_id),                       -- the link a client upload came through (own-uploads rule)
  object_key text NOT NULL
    CHECK (object_key = 'firms/' || firm_id::text || '/req/' || request_id::text || '/' || id::text),
  original_filename text NOT NULL CHECK (length(original_filename) BETWEEN 1 AND 255),   -- metadata only
  declared_content_type text NOT NULL CHECK (declared_content_type IN ('application/pdf','image/jpeg','image/png')),
  detected_content_type text CHECK (length(detected_content_type) <= 100),
  size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 26214400), page_count smallint CHECK (page_count >= 0),
  status text NOT NULL DEFAULT 'pending_upload' CHECK (status IN
    ('pending_upload','scanning','clean','infected','rejected_type','abandoned','deleted')),
  scan_result text CHECK (length(scan_result) <= 500), scanned_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT now(), completed_at timestamptz, deleted_at timestamptz,
  object_deleted_at timestamptz,                        -- migration 0009: objects confirmed gone from storage
  CHECK (object_deleted_at IS NULL OR status IN ('infected','rejected_type','abandoned','deleted')),
  -- partial INDEX (created_at, id) WHERE unstamped and removed: the hourly retry, cross-firm
  CHECK ((uploaded_by_kind = 'staff') = (uploaded_by_user IS NOT NULL)),
  CHECK (status <> 'deleted' OR deleted_at IS NOT NULL),
  CHECK (uploaded_by_kind = 'client' OR link_id IS NULL),  -- one-way: the link's SET NULL never violates it
  UNIQUE (firm_id, id))                                 -- target for classifications
  INDEX (firm_id, request_id, created_at); INDEX (firm_id, request_id, item_id) WHERE item_id IS NOT NULL
  INDEX (firm_id, request_id, link_id) WHERE link_id IS NOT NULL
  INDEX (status, created_at) WHERE status IN ('pending_upload','scanning')
  INDEX (uploaded_by_user) WHERE uploaded_by_user IS NOT NULL

classifications(                                        -- migration 0013; one row per run, the newest counts
  id uuid PK, firm_id uuid NOT NULL,
  upload_id uuid NOT NULL, FK (firm_id, upload_id) → uploads(firm_id, id) ON DELETE CASCADE,
  provider text NOT NULL CHECK (provider IN ('gemini','anthropic','fake')),
  model text NOT NULL CHECK (length(model) BETWEEN 1 AND 100),
  prompt_version text NOT NULL CHECK (length(prompt_version) BETWEEN 1 AND 20),
  expected_doc_type text CHECK (length(expected_doc_type) <= 64),  -- the item's type when checked (D-47); NULL: no item
  doc_type text CHECK (length(doc_type) <= 64),         -- what the model saw; code: seed/doc_types.json
  period_start date, period_end date,                   -- as the model gave them: can be reversed, no CHECK
  document_year smallint CHECK (2000..2100),
  name_match_score numeric(3,2) CHECK (0..1), is_legible bool, confidence numeric(3,2) CHECK (0..1),
  decision text NOT NULL CHECK (decision IN ('verified','mismatch','needs_review','unreadable','error')),
  reason_codes text[] NOT NULL DEFAULT '{}' CHECK (cardinality(reason_codes) <= 10),  -- values checked in code
  reasons text CHECK (length(reasons) <= 500),
  input_tokens int, output_tokens int, cost_usd numeric(10,6), latency_ms int,        -- each CHECK (>= 0)
  created_at timestamptz NOT NULL DEFAULT now())
  INDEX (firm_id, upload_id, created_at DESC); INDEX (firm_id, decision, created_at)

portal_links(                                           -- migration 0006
  id uuid PK, firm_id uuid NOT NULL,
  request_id uuid NOT NULL, FK (firm_id, request_id) → document_requests(firm_id, id) ON DELETE CASCADE,
  token_hash bytea NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
  expires_at timestamptz NOT NULL, revoked_at timestamptz, last_used_at timestamptz,
  use_count int NOT NULL DEFAULT 0 CHECK (use_count >= 0), created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (firm_id, request_id, id))                     -- target for portal_sessions' link FK (D-35)
  UNIQUE INDEX uq_portal_links_live_request (firm_id, request_id) WHERE revoked_at IS NULL
  -- one live link per request: rotating revokes the old link before inserting the new one.
  -- No client_id: the client is the request's (resolve_portal_token returns it).

portal_sessions(                                        -- migrations 0006, 0007
  id uuid PK, firm_id uuid NOT NULL,
  request_id uuid NOT NULL, FK (firm_id, request_id) → document_requests(firm_id, id) ON DELETE CASCADE,
  link_id uuid, FK (firm_id, request_id, link_id) → portal_links(firm_id, request_id, id) ON DELETE CASCADE,
  created_by_staff uuid, FK (firm_id, created_by_staff) → memberships(firm_id, user_id)
    ON DELETE CASCADE,                                  -- "Open as client" preview: a current member
  token_hash bytea NOT NULL UNIQUE CHECK (octet_length(token_hash) = 32),
  expires_at timestamptz NOT NULL, ip inet, user_agent text CHECK (length(user_agent) <= 512),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK ((link_id IS NULL) <> (created_by_staff IS NULL)),  -- a client session or a preview, never both
  CHECK (expires_at <= created_at + CASE WHEN created_by_staff IS NULL
         THEN interval '12 hours' ELSE interval '2 hours' END))  -- absolute cap despite the 2 h sliding expiry
  -- expired rows (they keep ip/user_agent) are deleted hourly (`portal.purge_expired_sessions`,
  -- through expired_portal_sessions(), migration 0007); request purge cascades them
  INDEX (firm_id, request_id, link_id); INDEX (firm_id, created_by_staff) WHERE created_by_staff IS NOT NULL;
  INDEX (expires_at, id)       -- 0007: the hourly cleanup; no firm_id prefix on purpose (the scan is cross-firm)

email_messages(
  id uuid PK, firm_id uuid NOT NULL, request_id uuid → document_requests ON DELETE SET NULL,
  client_id uuid → clients ON DELETE SET NULL, to_email citext NOT NULL,
  kind text NOT NULL CHECK (kind IN ('request_initial','reminder','item_rejected','request_complete','member_invite','digest')),
  template_name text NOT NULL, template_context jsonb NOT NULL DEFAULT '{}',   -- NEVER contains raw tokens
  idempotency_key text NOT NULL UNIQUE, subject text NOT NULL, provider_message_id text UNIQUE,
  status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','sent','delivered','bounced','complained','failed','suppressed')),
  error text, created_at timestamptz NOT NULL DEFAULT now(), sent_at timestamptz)
  INDEX (firm_id, request_id, created_at); INDEX (firm_id, created_at DESC); INDEX (firm_id, client_id)
  INDEX (created_at, id) WHERE status = 'queued'        -- the stale sweep
  -- template_context also holds the reviewer's notes of an `item_rejected` email (purge with the request: T7.4);
  --   `item_ids` without `items` = still collecting rejections, `link_message_id` = the message whose id the link's token comes from (D-43)
  -- suppressed = never sent on purpose: a demo firm, or error 'nothing_to_replace' / 'nothing_to_remind'
  -- built by migration 0010; composite (firm_id, …) FKs, each SET NULL on its own column;
  -- also CHECKs: to_email ≤ 320, subject 1–500, error ≤ 500, context ≤ 64 KB

notifications(                                          -- one row per recipient (a firm-wide event is fanned out)
  id uuid PK, firm_id uuid NOT NULL,
  user_id uuid NOT NULL, FK (firm_id, user_id) → memberships(firm_id, user_id) ON DELETE CASCADE,
  kind text NOT NULL CHECK (length(kind) BETWEEN 1 AND 64),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  link_path text CHECK (length(link_path) <= 500)
    CHECK (link_path ~ '^(/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)+/?(\?[A-Za-z0-9._~=&-]*)?$'),  -- in-app path only
  payload jsonb NOT NULL DEFAULT '{}' CHECK (octet_length(payload::text) <= 4096),        -- ids/labels, no PII
  read_at timestamptz, created_at timestamptz NOT NULL DEFAULT now())
  INDEX (firm_id, user_id, read_at, created_at DESC)    -- also serves the memberships FK
  -- RLS isolates firms, not members: the service must filter by the signed-in user

subscriptions(
  id uuid PK, firm_id uuid NOT NULL UNIQUE, provider text NOT NULL DEFAULT 'paddle',
  provider_customer_id text, provider_subscription_id text UNIQUE, plan_code text NOT NULL,
  billing_interval text CHECK (billing_interval IN ('month','year')),
  status text NOT NULL CHECK (status IN ('trialing','active','past_due','paused','canceled')),
  current_period_end timestamptz, cancel_at timestamptz, updated_at timestamptz NOT NULL DEFAULT now())

audit_events(                                           -- append-only
  id bigint GENERATED ALWAYS AS IDENTITY PK, firm_id uuid NOT NULL,
  actor_kind text NOT NULL CHECK (actor_kind IN ('user','client','system')), actor_id uuid,
  action text NOT NULL,                                 -- AuditAction constant, e.g. auth.login_succeeded, document.downloaded
  entity_type text NOT NULL, entity_id uuid, ip inet, user_agent text,
  metadata jsonb NOT NULL DEFAULT '{}', created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (length(user_agent) <= 512))                    -- ORM attribute `metadata_` (name reserved)
  INDEX ix_audit_events_firm_id_created_at (firm_id, created_at DESC)
  INDEX ix_audit_events_firm_id_entity_type_entity_id (firm_id, entity_type, entity_id)
  -- firm hard-delete cascades: audit history does not outlive a deleted firm
```

**21 tables** (20 built through migration 0013; `subscriptions` comes later). Request status `complete` is derived in `requests/service.py::recompute_status()` after every item change, never set directly by clients.

`na_proposed` = client said "I don't have this"; staff confirms → `not_applicable` or reverts → `missing`.

## 4. Roles, RLS and pre-tenant functions

Roles, database grants and default privileges are created by `infra/scripts/create_db_roles.sql` (source of truth; run once per cluster as superuser with `POSTGRES_DB`, `CLIENTFLOW_OWNER_PASSWORD`, `CLIENTFLOW_APP_PASSWORD` set; needs the `psql` binary for `\getenv`/`\if`; not idempotent). The dev stack also runs `create_db_roles.dev.sql` (`clientflow_readonly`, BYPASSRLS, refuses to run unless `CLIENTFLOW_ENV=dev`). `clientflow_app` has `CONNECT` only, no `TEMPORARY`. Summary:

```sql
CREATE ROLE clientflow_owner   LOGIN NOBYPASSRLS;   -- owns schema; Alembic only
CREATE ROLE clientflow_app     LOGIN NOBYPASSRLS;   -- API + workers
CREATE ROLE clientflow_definer NOLOGIN BYPASSRLS;   -- owns SECURITY DEFINER functions only (D-27)
GRANT clientflow_definer TO clientflow_owner WITH INHERIT FALSE, SET TRUE;
GRANT USAGE ON SCHEMA public TO clientflow_definer;  -- CREATE only transiently, see below
GRANT USAGE ON SCHEMA public TO clientflow_app;
ALTER ROLE clientflow_app SET statement_timeout = '15s';
ALTER ROLE clientflow_app SET idle_in_transaction_session_timeout = '30s';
-- every table a migration creates gets app DML through default privileges:
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO clientflow_app;
-- per-table exceptions live in the migrations:
REVOKE ALL ON alembic_version FROM clientflow_app;            -- baseline revision
REVOKE UPDATE, DELETE ON audit_events FROM clientflow_app;     -- T1.4
REVOKE USAGE, SELECT ON SEQUENCE audit_events_id_seq FROM clientflow_app;  -- T1.4 (INSERT needs none)
REVOKE DELETE ON webhook_events FROM clientflow_app;           -- T1.4 (replay guard)
REVOKE DELETE ON firms FROM clientflow_app;                    -- 0002, D-28 (soft delete only)

-- alembic/helpers/rls.py::enable_rls(table) emits:
ALTER TABLE <t> ENABLE ROW LEVEL SECURITY;
ALTER TABLE <t> FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON <t>
  USING      (firm_id = NULLIF(current_setting('app.current_firm', true), '')::uuid)
  WITH CHECK (firm_id = NULLIF(current_setting('app.current_firm', true), '')::uuid);
-- firms: enable_rls("firms", column="id")
-- NULLIF: once a pooled connection has used the setting it reads '' (not NULL) outside a
-- tenant transaction; ''::uuid would raise, NULLIF makes it match no rows instead.
```

`app.current_firm` is set by a session event in `app.core.db` at the start of every transaction: the firm for `tenant_session(firm_id)`, `''` for `system_session()` (for calling the functions below, and for the global tables without RLS: sign-up and login read `users`, and email links read `auth_tokens` by token hash, before any tenant is known). It is `set_config(..., true)`: transaction-local, gone at COMMIT/ROLLBACK, and it overrides any session-level value left on a pooled connection. Inside the block the transaction belongs to the context manager: after a stray `db.commit()` every statement raises. Limit of GUC-keyed RLS: SQL injected as `clientflow_app` could call `set_config` itself, so injection is still prevented at the source (bound parameters only).

Lock order: a flow that changes a user's auth state locks the `users` row first and only then touches `sessions`. Per flow: login and MFA take users → sessions; password reset takes users (`FOR UPDATE`) → `auth_tokens` (spends the reset and verify links) → sessions; member removal takes users → memberships → sessions → `auth_tokens`. Member removal locks the user row `FOR NO KEY UPDATE`, not `FOR UPDATE`: an invite holds the sender's membership `FOR SHARE` and its `auth_tokens.invited_by` FK takes `KEY SHARE` on the sender's user row, so `FOR UPDATE` there deadlocks with an owner being removed while inviting (regression test in `test_firm_api.py`). Removal then takes memberships → sessions → `auth_tokens` (cancelling the removed member's invites) and no firm row; since 0005 the membership delete also cascades to the member's `notifications` and unassigns their `document_requests`, and since 0006 deletes their preview `portal_sessions` (FK actions inside the same statement); deleting a request cascades to its items, uploads, portal links and portal sessions; invite and cancel take firms → memberships → `auth_tokens`; accept takes firms → `auth_tokens` (claims the link), then inserts the user and the membership. Login rehashes an outdated password after its transaction commits, with `UPDATE … WHERE password_hash = :old`, so argon2 never runs under the user row lock. Requests (T3.5): create takes firms (`FOR NO KEY UPDATE`, daily cap) → memberships (`FOR KEY SHARE`: creator and assignee) → clients (`FOR NO KEY UPDATE`, waits for an archive) → inserts; PATCH takes the assignee's membership before the request row; client archive takes clients → document_requests. Client create (T3.3) and template create (T3.4) take the firm row (`FOR NO KEY UPDATE`, row caps) before inserting. Item writes (T3.6) take the caller's membership → request (`FOR NO KEY UPDATE`) → item (`FOR NO KEY UPDATE`; `FOR UPDATE` to delete). Recurrence (T5.4) must re-check the active-client limit after locking the firm row, in the same order as send. Portal links (T4.3) are always written after the request row: send takes firms (`FOR NO KEY UPDATE`, active-client limit) → memberships (`FOR KEY SHARE`) → clients (`FOR NO KEY UPDATE`) → document_requests (`FOR NO KEY UPDATE`) → portal_links (revoke, insert); rotate and preview take the same order without the firm row (preview then inserts its `portal_sessions` row); cancel and a due-date PATCH take document_requests → portal_links; a client email change takes clients (`FOR UPDATE`) → portal_links, so a send or rotate in flight waits on the client row and never issues a link behind it. Portal writes (presign, complete, delete, not applicable) take (firms →) document_requests → their `portal_links` row (`FOR SHARE`, so they wait for a revoke and check it again) → request_items → uploads. Sign-in takes users → sessions and the member's preview `portal_sessions`. Starting a portal session (T4.4) updates the link row (`last_used_at`, `use_count`; it only matches an unrevoked, unexpired link, so a rotate or cancel that committed first wins and one in flight is waited for) and then inserts the `portal_sessions` row; staff logout and password reset delete the user's previews after their session/user locks. Portal uploads (T4.5): presign takes firms (`FOR NO KEY UPDATE`: exact demo cap and storage check, with the reservation of recent uncounted uploads) → document_requests (`FOR SHARE`, waits for a cancel) → request_items (`FOR NO KEY UPDATE`: serialises presigns of one item for the one-file rule and the per-item cap) → inserts the upload; `/complete` holds no lock across storage calls: it claims the upload in one short transaction (document_requests `FOR SHARE` → request_items `FOR SHARE`, after an unlocked read of the upload's item → uploads `FOR UPDATE`, sets `completed_at`), calls storage, then counts it in another (firms `FOR NO KEY UPDATE`, quota re-checked → document_requests `FOR SHARE` → request_items `FOR SHARE`, both re-checked → uploads); delete takes firms (`FOR NO KEY UPDATE`) → document_requests (`FOR SHARE`) → request_items (`FOR NO KEY UPDATE`) → uploads (`FOR UPDATE`), and removes the objects after commit; "I don't have this" takes document_requests (`FOR NO KEY UPDATE`) → request_items (`FOR NO KEY UPDATE`). The scan (T4.6) holds no lock while it streams and scans; to record the result it takes, for a clean file, document_requests (`FOR NO KEY UPDATE`) → request_items (`FOR NO KEY UPDATE`) → uploads (`UPDATE … WHERE status = 'scanning'`), and for an infected or wrongly typed one firms (`FOR NO KEY UPDATE`) → uploads, then the storage counter; the hourly cleanup updates only uploads, one firm at a time. Staff file actions (T4.7), after an unlocked read of the upload's request and item: move takes the caller's membership → document_requests (`FOR NO KEY UPDATE`) → both request_items (`FOR NO KEY UPDATE`, in id order, so two moves between the same items cannot deadlock) → uploads (`FOR UPDATE`, item re-checked); delete takes firms (`FOR NO KEY UPDATE`, the storage counter) → the caller's membership → document_requests → request_items → uploads in the same modes and removes the objects after commit; the download URL takes no lock. Item delete (`FOR UPDATE` on the item) checks for a clean file of an accepted item under that lock, so no move can file one in meanwhile. Notifications (T4.8) are inserted inside the transaction of their event, after its request (or, for an infected file, firm and upload) locks; a member removal takes memberships → document_requests, the opposite order, so recipients are read `FOR KEY SHARE SKIP LOCKED`: rows a removal holds (the member leaving and, for that moment, the owners) are skipped, never waited for, and if the assignee is skipped everyone else is told; the same unread news (kind, link, title) updates its row instead of adding one (`test_notification_race.py`).

Pre-tenant functions (`SECURITY DEFINER`, owner **`clientflow_definer`** (D-27), created with `alembic/helpers/functions.py` (`DefinerFunction`, `grant_definer_select` for the tables each reads, `create_definer_function`), `SET search_path = pg_catalog, public, pg_temp` (pg_temp last so temp tables can't shadow real ones), `EXECUTE` granted to `clientflow_app` only, **return ids only**; arguments are plain IN parameters without defaults, because the helpers reuse the argument list in GRANT/DROP). The definer can SELECT only the tables its functions read (`sessions`, `memberships`, `firms`; `request_series` from 0005; `document_requests`, `clients`, `portal_links`, `portal_sessions`, `uploads` from 0006; `email_messages` from 0010). The migration grants the definer CREATE on `public` just for the `CREATE FUNCTION` (under `SET LOCAL ROLE clientflow_definer`) and revokes it in the same transaction, so code running as the definer can never create objects:

| Function | Returns | Used by |
|---|---|---|
| `resolve_session(p_hash bytea)` | `session_id, user_id, firm_id, mfa_verified, expires_at` — only unrevoked, unexpired sessions whose user is still a member of a firm without `deleted_at` (and, for demo firms, not past `demo_expires_at`); idle timeout checked by the service | staff auth dependency |
| `resolve_portal_token(p_hash bytea)` | `link_id, firm_id, request_id, client_id` — only an unrevoked, unexpired link of a request that is not `draft`/`cancelled`, whose client is not archived, in a live firm (same filter as `resolve_session`); `client_id` is the request's (migration 0006) | `POST /portal/session` |
| `resolve_portal_session(p_hash bytea)` | `portal_session_id, firm_id, request_id` — only an unexpired session of a request that is not `cancelled`, whose client is not archived, in a live firm; a link session also needs a request that is not `draft` and its link unrevoked and unexpired (rotate/cancel ends it); a preview has no link and ends with the membership (FK). Sliding expiry is the service's (migration 0006) | portal dependency |
| `memberships_for_user(p_user uuid)` | `firm_id, role` — firms without `deleted_at`, oldest membership first | login (pick firm) |
| `due_reminder_requests(p_now timestamptz, p_limit int)` | `firm_id, request_id` — at most `p_limit` sent or in-progress requests with reminders on and `next_reminder_at` ≤ `p_now`, longest waiting first; live firms only (migration 0011) | `reminders.scan_due` |
| `due_recurrences(p_today date, p_limit int)` | `firm_id, series_id` — at most `p_limit` active series with `next_period_start - lead_days <= p_today` (bounded by `next_period_start <= p_today + 30`, the max `lead_days`, so the partial index prunes), in live firms (same firm filter as `resolve_session`), each firm's oldest period first, then each firm's second, and so on, so blocked series of a few firms cannot fill the batch (migration 0005, order from 0012) | `recurrence.generate_due` |
| `purgeable_requests(p_now timestamptz)` | `firm_id, request_id` | `retention.purge` |
| `expired_demo_firms(p_now timestamptz, p_limit int)` | `firm_id` | `demo.cleanup_expired` |
| `resolve_subscription(p_provider_sub text)` | `firm_id` | Paddle webhook |
| `expired_portal_sessions(p_before timestamptz, p_limit int)` | `firm_id, portal_session_id` — at most `p_limit` sessions (client sessions and previews) that expired before `p_before`, soonest first; no firm filter, so deleted firms are cleaned too (migration 0007) | `portal.purge_expired_sessions` (hourly; deletes per firm in `tenant_session`) |
| `stuck_scanning_uploads(p_after timestamptz, p_before timestamptz, p_limit int)` | `firm_id, upload_id` — at most `p_limit` `scanning` uploads completed between `p_after` and `p_before` (their scan was never queued, or lost), oldest first; `created_at < p_before` lets the partial `(status, created_at)` index serve it; no firm filter (migration 0008). Rows past the one-day window stay in the index range and are filtered every run, and a run re-queues at most 500 (oldest first), so a backlog of over 500 failing scans delays newer ones until it ages out: acceptable at this scale | `uploads.expire_pending` (hourly; re-queues the scan, 30 min to 1 day after completion) |
| `undeleted_upload_objects(p_before timestamptz, p_limit int)` | `firm_id, upload_id` — at most `p_limit` removed uploads (infected, rejected, abandoned, deleted) without `object_deleted_at`, created and last claimed before `p_before`, oldest first; no firm filter, so deleted firms are cleaned too (migration 0009) | `uploads.expire_pending` (hourly; deletes the objects and stamps the row) |
| `stale_pending_uploads(p_before timestamptz, p_limit int)` | `firm_id, upload_id` — at most `p_limit` `pending_upload` rows created before `p_before`, oldest first; no firm filter, so deleted firms are cleaned too (migration 0006) | `uploads.expire_pending` |
| `stale_queued_emails(p_before timestamptz, p_limit int)` | `firm_id, message_id` — at most `p_limit` `queued` emails created before `p_before`, oldest first; no firm filter (the task marks old or orphaned ones `failed`; migration 0010) | `emails.requeue_stale` (every 5 min) |

> **Verified (PG 18 docs, 2026-12-14):** table owners bypass RLS unless `FORCE ROW LEVEL SECURITY` is set; superusers and `BYPASSRLS` roles always bypass. Hence FORCE on every tenant table and the definer role above. `tests/security/test_rls_helpers.py` proves isolation, WITH CHECK, forced owner and definer ownership against a real cluster; `tests/security/test_rls_enforced.py` (T1.5) checks every table.

## 5. Migration strategy

1. One linear Alembic history; autogenerate is a **draft** only — review every file.
2. RLS, grants, functions and extensions are written with explicit `op.execute()` (via `alembic/helpers/rls.py`, `helpers/functions.py` and `helpers/extensions.py`, imported in migrations as `from helpers.rls import enable_rls`). Every model module is imported by `app/models.py`, which `env.py` loads so autogenerate sees the whole schema; `tests/integration/test_schema_identity.py` fails if models and migrated schema drift. Models: `Mapped[str]` is `text`, `Mapped[datetime]` is `timestamptz` (`Base.type_annotation_map`); enum CHECKs via `check_in(column, VALUES)`. New files: `uv run alembic revision -m "<slug>"` (`alembic.ini` puts `alembic/` on `sys.path`, so migrations importing `helpers` load in every CLI command) (name `YYYYMMDD_HHMM_<slug>.py`, ruff-formatted); the root revision is an empty `baseline`.
3. Migrations run as `clientflow_owner` (`alembic/env.py` refuses any other current/session user; URL from `MIGRATIONS_DATABASE_URL`). Each run takes a transaction-level advisory lock (one migration at a time) and `SET LOCAL lock_timeout = '5s'` (a migration fails instead of queueing every query behind a table lock; retry it). `alembic upgrade --sql` emits SQL without reading credentials; that SQL must be applied as `clientflow_owner`. Autogenerate cannot see RLS, policies, grants or functions, and `compare_server_default` reports noisy diffs for `now()`/`gen_random_uuid()`: review every draft in a one-off container **before** new app containers start (`make migrate`, deploy workflow).
4. Expand → migrate → contract for breaking changes (add nullable → backfill task → add constraint next release → drop old later).
5. CI runs `upgrade head → downgrade -1 → upgrade head` on a fresh Postgres 18.
6. Schema test (`tests/security/test_rls_enforced.py`) asserts: every table with `firm_id` (except the allow-list `sessions`, `auth_tokens`) and `firms` has RLS enabled **and** forced with exactly the `tenant_isolation` policy; only the definer bypasses RLS; every definer function is locked down. New tables are covered automatically.
7. Seed data (system templates, doc types) lives in `app/seed/*.json` and is copied into a firm by `firms/service.py::provision_firm` at sign-up (from T3.2) — never in migrations.
8. `CREATE INDEX CONCURRENTLY` in an autocommit block once a table passes ~100k rows.

## 6. Seed / reference data

Read and validated once by `app/seed/catalog.py` (Pydantic, same limits as the column CHECKs; template items must use known doc types). JSON, not YAML: no runtime dependency (D-32).

`app/seed/doc_types.json` — allowed `expected_doc_type` codes with labels; `country` is `GB` for UK-only types (`p60`, `p11d`, `vat_return`), otherwise `null` (any country):
`bank_statement, sales_invoice, purchase_receipt, expense_receipt, rental_statement, mortgage_statement, p60, p11d, payslip, pension_statement, dividend_voucher, interest_certificate, vat_return, id_document, proof_of_address, contract, other`.

`app/seed/system_templates.json` — *UK MTD quarterly* (bank statements, sales invoices, expense receipts, rental statements), *UK year-end* (P60, P11D, pension, interest, dividends, mortgage), *General onboarding* (ID, proof of address, signed engagement letter). Every new firm gets its own editable copy of all three (`templates/service.py::copy_system_templates`, called by `provision_firm` in the sign-up transaction).

`apps/api/seed_assets/demo/` — synthetic PDFs/PNGs for demo firms (generated, fictitious names, clearly watermarked "SAMPLE").
