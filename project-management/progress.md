# Progress

Keep this short and current. Claude Code reads it at the start of each session (and after compaction) to know where things stand.

## Current state

- **Phase:** P1 — Foundation (in progress; P0 only has the manual T0.7 left)
- **Current task:** —
- **Next task:** T1.2 (owner: T0.7 in parallel)
- **Blockers:** none
- **Live URL:** not deployed yet

## Phase status

| Phase | Status | Exit criteria met on |
|---|---|---|
| P0 Setup | doing | |
| P1 Foundation | doing | |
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
| Next 16 route guard file name | `proxy.ts` with named export `proxy` (`middleware.ts` deprecated) | 2026-12-13 |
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
