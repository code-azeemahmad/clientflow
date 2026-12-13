---
name: db-migration
description: Create and verify an Alembic migration for ClientFlow with RLS, grants and definer functions. Use for any table, column, index, constraint or function change.
argument-hint: "[short description of the change]"
---

Create a migration for: **$ARGUMENTS**

1. Read `docs/database.md` (§1 conventions, §4 RLS/functions, §5 strategy). Confirm the change matches the documented design; if it changes the design, update `docs/database.md` first and tell me.
2. Update SQLAlchemy models (`modules/<domain>/models.py`) with types, constraints and indexes matching the doc.
3. Generate a draft: `cd apps/api && uv run alembic revision --autogenerate -m "<slug>"`. Then **review the file by hand**:
   - Fix anything autogenerate gets wrong (CHECK constraints, partial indexes, server defaults, `citext`, GIN trigram indexes).
   - For every new table with `firm_id`: call `enable_rls(op, "<table>")` from `alembic/helpers/rls.py`.
   - Definer functions via `alembic/helpers/functions.py` (`SECURITY DEFINER`, `SET search_path = public`, return ids only, `GRANT EXECUTE … TO clientflow_app`).
   - Breaking change? Use expand → migrate → contract (see §5); never drop/rename in the same release as the code change.
   - Write a complete `downgrade()`.
4. Never edit a migration already on `main` (the hook blocks it) — add a new one.
5. Verify: `make migrate`, then run `uv run pytest tests/integration/test_migrations.py tests/security/test_rls_enforced.py`.
6. Ask the `database-specialist` subagent to review the migration; fix its *Must fix* items.
7. Update `docs/database.md` (tables/indexes/functions) in the same change.
