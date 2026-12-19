# ClientFlow

**Quarterly document chasing for small accounting practices.** Send a checklist, let clients upload from their phone without an account, scan and AI-check every file, and let reminders chase until everything arrives.

> 🔗 **Live demo:** `https://app.clientflow.example` — click **Try the demo** (no sign-up; a private demo firm with sample data is created for you and deleted after 24 h).
> ⚠️ Portfolio project: all documents in the demo are synthetic. Billing runs in Paddle **sandbox** mode.

<!-- Add: demo GIF / 2-minute video here (T8.9) -->

## What it does

- **Staff:** clients, reusable checklist templates (UK MTD quarterly, year-end, onboarding), one-off or recurring requests, dashboard of overdue/due-soon/awaiting review, review queue with accept/reject, completion reports, audit log.
- **Clients:** open a secure link, see only what's missing, upload PDFs/photos with progress, get instant feedback if a file looks wrong, mark "I don't have this".
- **Automation:** malware scanning (ClamAV), AI validation (right document? right period? readable? right person?), reminders that list only missing items and stop when done, recurring requests generated automatically.

## Architecture (short)

```text
Cloudflare ─► Nginx ─┬─ /      Next.js 16 (staff app + client portal)
                     └─ /api/  FastAPI ──► PostgreSQL 18 (row-level security per firm)
                               Celery workers + beat ──► Valkey · ClamAV · Gemini · Resend
Browser ──presigned PUT──► Cloudflare R2 (private bucket)
Prometheus + Grafana · Sentry · GitHub Actions → GHCR (arm64) → Oracle Cloud Always Free VM
```

Details: [`docs/architecture.md`](docs/architecture.md) · decisions and trade-offs: [`docs/decisions.md`](docs/decisions.md).

## Engineering highlights

| Area | What to look at |
|---|---|
| Multi-tenancy | Postgres RLS forced on every tenant table + a CI test that fails if a table is missing a policy |
| Auth | Server-side sessions, argon2id, mandatory TOTP MFA, CSRF double-submit; account-less client portal with hashed, POST-exchanged magic links |
| File security | Direct-to-storage uploads, post-upload verification, ClamAV scanning, downloads only for clean files via 60-second URLs |
| Background jobs | Idempotent Celery tasks; reminder/recurrence state in Postgres so a broker loss never loses a schedule |
| AI | One structured LLM call + deterministic checks; prompt-injection-resistant; measured with an eval set |
| Quality | Testcontainers integration tests, cross-tenant + authz matrices, Playwright E2E, OpenAPI drift check |
| Ops | $0 infrastructure, arm64 images, encrypted backups with restore drills, dashboards and alerts |

## AI validation results

| Provider / prompt | Doc-type accuracy | Mismatch recall | Verified precision | p95 latency |
|---|---|---|---|---|
| Gemini 3.5 Flash-Lite / v1 | 100 % (93/93) | 97.2 % (35/36) | 100 % (65/65) | 4.8 s |

101 synthetic documents, 2026-12-19, including 4 with instructions planted in them (none verified). Clean synthetic pages are easier than real clients' photos. [Full report](apps/api/evals/reports/2026-12-19-gemini-v1.md) · [method](docs/ai-validation.md#6-evaluation)

## Tech stack

Next.js 16 · React 19 · TypeScript · Redux Toolkit / RTK Query · Tailwind CSS 4 · FastAPI · Pydantic 2 · SQLAlchemy 2 · Alembic · PostgreSQL 18 · Celery 5.7 · Valkey 9 · ClamAV · Cloudflare R2 · Gemini API · Resend · Paddle (sandbox) · Docker Compose · Nginx · Prometheus · Grafana · Sentry · GitHub Actions. Full list with reasons: [`docs/tech-stack.md`](docs/tech-stack.md).

## Run locally

Prerequisites: Docker, `uv`, `pnpm`, `make`, `pre-commit` (`uv tool install pre-commit`), `jq` (used by Claude Code hooks).

```bash
cp infra/compose/.env.example infra/compose/.env   # dev-only DB passwords (gitignored)
cp apps/api/.env.example apps/api/.env
cp apps/web/.env.example apps/web/.env
make hooks     # git pre-commit hooks (ruff, mypy, eslint, prettier, gitleaks); if a formatter
               # rewrites files the commit stops: `git add` them and commit again
make dev       # api :8000, web :3000, mailpit :8025
make migrate
make check     # lint, types, tests
```

No cloud accounts are needed locally: storage, scanner, LLM and billing have fake adapters (`STORAGE_BACKEND=fake`, `SCANNER_BACKEND=fake`, `LLM_PROVIDER=fake`).

## Documentation

| Doc | Purpose |
|---|---|
| [`docs/PRD.md`](docs/PRD.md) | Product requirements |
| [`docs/requirements.md`](docs/requirements.md) | Functional / non-functional requirements (IDs) |
| [`docs/architecture.md`](docs/architecture.md) | System design and flows |
| [`docs/tech-stack.md`](docs/tech-stack.md) | Technologies, versions, free-tier limits |
| [`docs/database.md`](docs/database.md) | Schema, RLS, migrations |
| [`docs/api.md`](docs/api.md) | REST API |
| [`docs/security.md`](docs/security.md) | Security controls and checklist |
| [`docs/ai-validation.md`](docs/ai-validation.md) | AI pipeline and evaluation |
| [`docs/design.md`](docs/design.md) | UI/UX and design system |
| [`docs/testing.md`](docs/testing.md) | Test strategy and acceptance criteria |
| [`docs/deployment.md`](docs/deployment.md) | Environments, CI/CD, backups, monitoring |
| [`docs/roadmap.md`](docs/roadmap.md) · [`docs/implementation-plan.md`](docs/implementation-plan.md) | Phases and step-by-step tasks |
| [`docs/coding-standards.md`](docs/coding-standards.md) · [`docs/folder-structure.md`](docs/folder-structure.md) | Conventions |
| [`docs/decisions.md`](docs/decisions.md) | Architecture decisions |
| [`project-management/`](project-management/) | Tasks, progress, changelog |
| [`CLAUDE.md`](CLAUDE.md) | Instructions for Claude Code |

## Status

🚧 In development — see [`project-management/progress.md`](project-management/progress.md).

## What would change for a commercial launch

Managed Postgres with point-in-time recovery, AWS S3 + GuardDuty (presigned POST size enforcement), Paddle live (merchant of record), DPA/ToS/privacy policy reviewed by a lawyer, paid LLM tier with no-training terms. See `docs/decisions.md` D-16.
