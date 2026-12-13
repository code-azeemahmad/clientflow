# Progress

Keep this short and current. Claude Code reads it at the start of each session (and after compaction) to know where things stand.

## Current state

- **Phase:** P0 — Setup (in progress)
- **Current task:** —
- **Next task:** T0.3
- **Blockers:** none
- **Live URL:** not deployed yet

## Phase status

| Phase | Status | Exit criteria met on |
|---|---|---|
| P0 Setup | doing | |
| P1 Foundation | todo | |
| P2 Auth & firm | todo | |
| P3 Core domain | todo | |
| P4 Portal & uploads | todo | |
| P5 Email & jobs | todo | |
| P6 AI validation | todo | |
| P7 Reports, billing, demo | todo | |
| P8 Deploy & polish | todo | |

## Verified facts (from the "verify" list in `docs/decisions.md`)

| Item | Result | Date |
|---|---|---|
| Next 16 route guard file name | | |
| R2 signed Content-Length enforced? | | |
| clamav arm64 image tag | | |
| Gemini model id + free-tier limits | | |
| Paddle signature header / custom_data | | |
| GitHub arm64 runners for public repos | | |

## Metrics to record

| Metric | Value | Date |
|---|---|---|
| AI eval (provider / prompt version): type accuracy, mismatch recall, verified precision, p95 latency | | |
| Dashboard p95 with 300 clients | | |
| Backend coverage (services/core) | | |
| Last restore drill (rows matched?) | | |

## Session log (newest first)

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
