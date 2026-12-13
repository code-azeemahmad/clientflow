# Progress

Keep this short and current. Claude Code reads it at the start of each session (and after compaction) to know where things stand.

## Current state

- **Phase:** P0 — Setup (in progress)
- **Current task:** —
- **Next task:** T0.2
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
