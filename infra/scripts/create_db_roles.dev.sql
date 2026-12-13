-- DEV ONLY (mounted by infra/compose/compose.dev.yml, never by prod or tests).
-- Read-only role for the clientflow-db MCP server (.claude/mcp/README.md). BYPASSRLS so all
-- tenants are visible when inspecting the local database. Must not exist in production.
--   CLIENTFLOW_ENV                 must be "dev" (set only by compose.dev.yml)
--   CLIENTFLOW_READONLY_PASSWORD   matches the DSN in .mcp.json / CLIENTFLOW_DEV_DB_READONLY_URL
\set ON_ERROR_STOP on

SET log_min_error_statement = panic;
SET log_statement = none;

\getenv clientflow_env CLIENTFLOW_ENV
\getenv db_name POSTGRES_DB
\getenv readonly_password CLIENTFLOW_READONLY_PASSWORD

\if :{?clientflow_env}
\else
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_ENV is not set; this script is dev-only'; END $$;
\endif
SELECT :'clientflow_env' = 'dev' AS is_dev \gset
\if :is_dev
\else
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_ENV must be "dev"; refusing to create a BYPASSRLS role'; END $$;
\endif

\if :{?readonly_password}
\else
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_READONLY_PASSWORD is not set'; END $$;
\endif
SELECT length(:'readonly_password') = 0 AS readonly_password_empty \gset
\if :readonly_password_empty
  DO $$ BEGIN RAISE EXCEPTION 'CLIENTFLOW_READONLY_PASSWORD is empty'; END $$;
\endif

CREATE ROLE clientflow_readonly LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION BYPASSRLS
  PASSWORD :'readonly_password';
GRANT CONNECT ON DATABASE :"db_name" TO clientflow_readonly;
GRANT USAGE ON SCHEMA public TO clientflow_readonly;
-- SELECT-only grants are the real control; read_only below is a guard against accidents.
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner IN SCHEMA public
  GRANT SELECT ON TABLES TO clientflow_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner IN SCHEMA public
  GRANT SELECT ON SEQUENCES TO clientflow_readonly;
ALTER ROLE clientflow_readonly SET default_transaction_read_only = on;
