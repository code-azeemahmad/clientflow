# ClientFlow — Coding Standards

Enforced by tools wherever possible (`make lint`, `make typecheck`, pre-commit, CI). If a rule here and a linter disagree, fix the config so they agree.

## 1. General

- Small, focused changes; one task (from `project-management/tasks.md`) per branch/PR.
- Read the relevant code before writing new code; reuse existing helpers.
- No dead code, no commented-out code, no `TODO` without a task ID (`# TODO(T5.3): …`).
- Names say what things are: `due_reminder_requests`, not `get_data`. Booleans read as questions: `is_demo`, `has_uploads`.
- Never hard-code secrets, URLs or limits; use `config.py` / `plans.py`.

## 2. Python (apps/api)

| Rule | Detail |
|---|---|
| Style | ruff format (line length 100); ruff lint rules `E,F,I,B,S,UP,SIM,RUF,N,PL,DTZ` (`DTZ` enforces tz-aware datetimes) (tuned in `pyproject.toml`) |
| Types | Full type hints; mypy `--strict` on `app/` |
| Layers | `router` → `service` → `models`/`integrations`. Routers never touch the ORM; services never import FastAPI |
| Sessions | `with tenant_session(firm_id) as db:` — never create `Session()` directly |
| Endpoints | `def` (sync) endpoints; never block on external I/O in a request except storage presign/HEAD (fast) and, in upload `/complete`, the server-side copy and delete of D-36 (no DB lock held across them) |
| Schemas | Pydantic v2, `model_config = ConfigDict(extra="forbid")`; string length caps; enums as `Literal`/`StrEnum` |
| Errors | Raise domain exceptions from `core/errors.py` (`NotFoundError`, `ForbiddenError`, `ConflictError`, `PlanLimitExceededError`, `ValidationFailedError`, `UpstreamUnavailableError`, … one per `code` in `api.md` §2; ruff `N818` requires the `Error` suffix); never `HTTPException` inside services |
| Time | `datetime.now(UTC)` only; tz-aware everywhere; `zoneinfo` for firm timezones |
| Tasks | Thin Celery wrappers: take ids, call one service function, be idempotent; set `name=` explicitly |
| Logging | `log = structlog.get_logger()`; events as `snake_case` strings with key/values: `log.info("upload_scanned", upload_id=…, result=…)` |
| Audit | Security-relevant actions call `audit.service.record(...)` in the same transaction |
| Imports | Absolute (`from app.modules.clients import service as clients_service`) |
| Files | `snake_case.py`; tests mirror module paths: `tests/integration/test_requests_api.py` |

## 3. TypeScript / React (apps/web)

| Rule | Detail |
|---|---|
| Style | Prettier defaults (+ Tailwind plugin for class sorting); ESLint `next/core-web-vitals` + `@typescript-eslint/strict` |
| Types | `strict: true`, no `any` (use `unknown` + narrowing); API types only from `lib/api/generated.ts` |
| Components | Function components; `PascalCase.tsx`; one component per file; Server Components by default, `"use client"` only where needed (forms, uploads, RTK Query hooks) |
| Data fetching | RTK Query hooks from the generated API slice; no ad-hoc `fetch` in components (exception: XHR upload in `lib/upload.ts`) |
| State | Server data → RTK Query cache; local UI → `useState`; global UI (toasts, banners) → `uiSlice`. Don't copy server data into slices |
| Forms | react-hook-form + zod schemas mirroring backend limits; always display server `errors[]` |
| Styling | Tailwind utilities + tokens from `design.md`; no inline hex colours; no CSS-in-JS |
| Accessibility | Labels for every input, buttons not divs, focus management in dialogs |
| Files | Routes follow App Router conventions; hooks `useSomething.ts`; utils `camelCase.ts` |

## 4. SQL / migrations

- Migration file name: `YYYYMMDD_HHMM_<slug>.py` (configure Alembic `file_template`).
- One logical change per migration; reversible `downgrade()`.
- Every new tenant table: `firm_id` + `enable_rls()` + composite index starting with `firm_id`.
- No data-destructive change without the expand/contract steps in `database.md`.

## 5. API design rules

- Follow `api.md` conventions (paths plural nouns, actions as sub-resources `POST /requests/{id}/send`).
- Every new endpoint: auth dependency, schema with limits, rate-limit class, audit if security-relevant, tests (happy path, validation, authz, cross-tenant).
- Update `docs/api.md` in the same PR, then `make openapi`.

## 6. Git

- Trunk-based: `main` always deployable; branches `feat/T4.2-presign-upload`, `fix/…`, `chore/…`; live < 3 days.
- Conventional Commits, with no phase or task IDs in the subject or body: `feat(uploads): presigned PUT to R2`. Types: feat, fix, refactor, test, docs, chore, ci, perf, security.
- PR template: what/why, task ID, screenshots for UI, checklist (tests, docs, openapi, migration reviewed).
- Squash merge; tags `v0.x.y` at phase completions (changelog entry required).

## 7. Definition of done for any task

1. Code follows this file; lint, typecheck and tests pass locally (`make check`).
2. New behaviour has tests (unit for rules, integration for endpoints, E2E for user-visible flows when the phase says so).
3. Docs updated if behaviour/contract changed (`api.md`, `database.md`, `architecture.md`, …).
4. `make openapi` run if API changed.
5. `project-management/tasks.md` + `progress.md` updated; `changelog.md` if user-visible.
