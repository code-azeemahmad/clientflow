# MCP servers for ClientFlow

Project-scoped servers are configured in the root **`.mcp.json`** (this folder only holds notes). Claude Code asks you to approve them the first time you open the project; reset choices with `claude mcp reset-project-choices`.

| Server | Purpose | Setup | Safety |
|---|---|---|---|
| `clientflow-db` (DBHub, stdio) | Let Claude inspect the **local dev** database: schema, `EXPLAIN ANALYZE`, sample rows | `compose.dev.yml` init creates a **dev-only** role `clientflow_readonly` (`SELECT` only, `BYPASSRLS` so you can see all tenants locally). Optionally set `CLIENTFLOW_DEV_DB_READONLY_URL` in your shell | Never point this at production. The role must not exist in `compose.prod.yml` / production init scripts |
| `playwright` (stdio) | Drive a browser to check UI flows, take screenshots, debug E2E failures against `http://localhost:3000` | Node.js installed; first run downloads browsers | Local URLs only |
| `github` (HTTP) | Read issues/PRs/Actions runs for this repo | Export `GITHUB_PAT` (fine-grained token, this repo only, read access + PR write if wanted) in your shell before starting Claude Code | Never commit the token; an unset variable loads literally with a warning — the server then fails to authenticate, which is safe |

Add the dev-only read-only role to `infra/scripts/create_db_roles.dev.sql` (mounted only by `compose.dev.yml`):

```sql
CREATE ROLE clientflow_readonly LOGIN PASSWORD 'readonly' BYPASSRLS;
GRANT CONNECT ON DATABASE clientflow TO clientflow_readonly;
GRANT USAGE ON SCHEMA public TO clientflow_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE clientflow_owner IN SCHEMA public GRANT SELECT ON TABLES TO clientflow_readonly;
```

Add a server only if it is free, needed by a task, and documented here.
