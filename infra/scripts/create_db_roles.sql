-- ClientFlow database roles (docs/database.md §4). Run once per cluster as a superuser, connected
-- to the application database (Postgres docker-entrypoint-initdb.d, prod init, test harness T1.5).
-- Not idempotent: CREATE ROLE fails if the roles already exist.
--
-- Passwords and the database name come from the environment (psql \getenv), never from this file:
--   POSTGRES_DB                  application database name
--   CLIENTFLOW_OWNER_PASSWORD    clientflow_owner: owns the schema; used by Alembic only
--   CLIENTFLOW_APP_PASSWORD      clientflow_app:   API + workers; NOBYPASSRLS, DML only
-- clientflow_definer (NOLOGIN, no password) owns only the SECURITY DEFINER pre-tenant functions.
\set ON_ERROR_STOP on

-- Keep role passwords out of the server log if a statement below fails (session-level only).
SET log_min_error_statement = panic;
SET log_statement = none;

\getenv db_name POSTGRES_DB
\getenv owner_password CLIENTFLOW_OWNER_PASSWORD
\getenv app_password CLIENTFLOW_APP_PASSWORD

\if :{?db_name}
\else
  DO $$ BEGIN RAISE EXCEPTION 'POSTGRES_DB is not set'; END $$;
\endif
\if :{?owner_password}
\else
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_OWNER_PASSWORD is not set'; END $$;
\endif
\if :{?app_password}
\else
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_APP_PASSWORD is not set'; END $$;
\endif

-- An empty PASSWORD '' means "no password" in Postgres: reject it explicitly.
SELECT length(:'owner_password') = 0 AS owner_password_empty,
       length(:'app_password') = 0 AS app_password_empty \gset
\if :owner_password_empty
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_OWNER_PASSWORD is empty'; END $$;
\endif
\if :app_password_empty
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_APP_PASSWORD is empty'; END $$;
\endif

-- Neither login role bypasses RLS (FORCE RLS applies to the owner too).
CREATE ROLE clientflow_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  PASSWORD :'owner_password';
CREATE ROLE clientflow_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS
  PASSWORD :'app_password';

-- Owner of the SECURITY DEFINER pre-tenant functions (docs/database.md §4, decision D-27).
-- A definer function runs as its owner; with FORCE RLS an owner-owned function would see no
-- rows, so these functions belong to a role that bypasses RLS. It cannot log in, gets SELECT
-- only on the tables its functions read (granted by the migrations), and returns ids only.
CREATE ROLE clientflow_definer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS;
-- Migrations (as clientflow_owner) hand function ownership to it: SET only, no inherited
-- privileges (role attributes such as BYPASSRLS are never inherited anyway).
GRANT clientflow_definer TO clientflow_owner WITH INHERIT FALSE, SET TRUE;

-- The owner owns the database (and therefore the public schema via pg_database_owner).
-- No TEMPORARY for the app: temp tables could shadow tables read by SECURITY DEFINER functions.
ALTER DATABASE :"db_name" OWNER TO clientflow_owner;
REVOKE ALL ON DATABASE :"db_name" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db_name" TO clientflow_app;

-- Runaway queries and forgotten transactions must not hold locks or connections. App role only:
-- migrations (owner) may legitimately run long, e.g. CREATE INDEX CONCURRENTLY.
ALTER ROLE clientflow_app SET statement_timeout = '15s';
ALTER ROLE clientflow_app SET idle_in_transaction_session_timeout = '30s';

REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO clientflow_app;
-- USAGE only. Migrations grant CREATE transiently while they create a definer function
-- (alembic/helpers/functions.py), so code running as the definer cannot create objects.
GRANT USAGE ON SCHEMA public TO clientflow_definer;

-- Objects created later by migrations (as clientflow_owner) get these grants automatically.
-- Per-table exceptions (e.g. REVOKE UPDATE, DELETE ON audit_events) live in the migrations.
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner IN SCHEMA public
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO clientflow_app;
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner IN SCHEMA public
  GRANT USAGE, SELECT ON SEQUENCES TO clientflow_app;
-- Functions (incl. SECURITY DEFINER pre-tenant lookups) are granted explicitly per function.
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner
  REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_definer
  REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
