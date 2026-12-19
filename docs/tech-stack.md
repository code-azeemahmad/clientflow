# ClientFlow — Tech Stack

Versions were checked against npm/PyPI and official sites on **2026-12-13**. Pin exact versions in `uv.lock` and `pnpm-lock.yaml`; upgrade deliberately (Renovate PRs). Manifests: exact pins for the web framework (`next`, `react`, `react-dom`, `tailwindcss`, `eslint-config-next`), compatible ranges for tooling and libraries; the lockfile is authoritative (CI installs with `uv sync --locked` / `pnpm install --frozen-lockfile`). **Do not add a dependency that is not listed here without adding it to this file and to `decisions.md`.**

## 1. Application

| Technology | Version | Role | Why | Essential? |
|---|---|---|---|---|
| Python | 3.14 | Backend runtime | FastAPI/SQLAlchemy need ≥ 3.11; 3.15 is new and some wheels may lag | Yes |
| FastAPI | 0.168.x | REST API, OpenAPI | Developer skill; typed, fast | Yes |
| Pydantic / pydantic-settings | 2.14.x | Validation, config | FastAPI native | Yes |
| uvicorn | 0.56.x | ASGI server | Standard | Yes |
| SQLAlchemy | 2.1.x | ORM (sync) | One data layer for API + Celery | Yes |
| psycopg | 3.3.x | Postgres driver | Modern, sync + binary | Yes |
| Alembic | 1.20.x | Migrations | Standard with SQLAlchemy | Yes |
| Celery | 5.7.x | Background jobs + beat | Developer skill; mature | Yes |
| redis-py | current | Client for Valkey (broker, rate limit, cache) | Valkey speaks the Redis protocol | Yes |
| argon2-cffi, pyotp, cryptography | current | Password hashing, TOTP, field encryption (Fernet) | Vetted primitives | Yes |
| boto3 | current | S3-compatible client for Cloudflare R2 | Same code works with AWS S3 | Yes |
| google-genai | current | Gemini API (structured output) | Free tier | Yes (fake adapter otherwise) |
| anthropic | current | Optional second validator for eval comparison | Swap-in if credits available | Optional |
| pypdf, filetype | current | PDF checks, magic-byte sniffing | Permissive licences (avoid AGPL PyMuPDF) | Yes |
| Jinja2 | current | Email templates (HTML + text) | Simple | Yes |
| segno | current | TOTP enrolment QR code as SVG (server-side) | Pure Python, no frontend dependency | Yes |
| rapidfuzz | current | Fuzzy name matching in AI checks | Fast, MIT | Yes |
| reportlab | current (dev only) | Generates synthetic eval/demo documents; brings Pillow, used for the photos and scans | — | Dev only |
| structlog, prometheus-client, sentry-sdk | current | Logs, metrics, errors | Observability | Yes |
| Next.js | 16.5.x | Web app (App Router, standalone output) | Developer skill | Yes |
| React | 19.3.x | UI | — | Yes |
| TypeScript | 5.x (strict) | Types | — | Yes |
| Redux Toolkit + RTK Query (+ react-redux 9.x bindings, D-29) | current 2.x | API data fetching/caching, cross-page UI state | Developer skill; RTK Query codegen from OpenAPI gives typed hooks; react-redux provides the React hooks (`useDispatch`/`useSelector`, RTK Query hooks) | Yes |
| @rtk-query/codegen-openapi | current | Generates the API slice from `contracts/openapi.json` | Keeps FE/BE types in sync | Yes |
| Tailwind CSS | 4.3.x | Styling | Developer skill | Yes |
| react-hook-form + zod | zod 4.x | Forms + client validation (server stays authoritative) | — | Yes |
| lucide-react | current | Icons | — | Optional |

## 2. Data and infrastructure (all free tier)

| Service | Free-tier limit (as researched 2026-12-12/13) | Role | Risk / note |
|---|---|---|---|
| **Oracle Cloud Always Free** — Ampere A1 VM | **2 OCPU / 12 GB RAM** total since 2026-08-18 (previously 4/24); 200 GB block storage | Runs every container | Instances above the limit are terminated; Arm capacity often unavailable in popular regions (try another home region); card needed for verification; idle-reclaim policy unverified — keep light constant load (monitoring) |
| PostgreSQL 18 (container) | — | System of record | PG 19 released 2026-11-19; stay on 18 for stability |
| Valkey 9 (container) | — | Broker, rate limits, cache | Upstash free (500K commands/month) is **not** suitable for Celery polling |
| ClamAV (`clamav/clamav-debian:1.5` container) | 1.5 | Malware scanning | Needs ~1.5–3 GB RAM; `clamav/clamav` is amd64-only, the `-debian` image has arm64 (verified 2026-12-16) |
| Cloudflare R2 | 10 GB storage free, zero egress; standard storage price rises to $0.0185/GB-month from 2027 (irrelevant within free tier) | Documents bucket + backups bucket | No presigned POST → size verified after upload (see `decisions.md` D-04) |
| Cloudflare Free | DNS, proxy, universal SSL, WAF | Edge | Needs your domain on Cloudflare |
| Resend Free | 3,000 emails/month, **100/day** | Transactional + reminder email | Requires verified sending domain; demo firms never send |
| Mailpit (container) | — | Local email catcher | Dev only |
| Google Gemini API free tier | Rate-limited, free; **inputs may be used to improve Google products** | AI validation | Synthetic documents only; check current model name + RPM limits in AI Studio |
| Paddle Sandbox | Free | Checkout + webhooks demo | No real money; production would need Paddle KYC (Stripe unavailable in Pakistan) |
| GitHub (public repo) + Actions + GHCR | Free for public repos; arm64 Linux runners available for public repos (verify) | CI/CD, image registry | Keep repo public for unlimited minutes |
| Sentry Developer | 5k errors/month, 1 cron monitor | Error tracking | PII scrubbing on |
| UptimeRobot Free | 50 monitors, 5-min interval, commercial use allowed | External uptime | — |
| Prometheus + Grafana (self-hosted containers) | — | Metrics, dashboards, alerts | Shows Prometheus/Grafana skills; ~400 MB RAM |
| Domain | Namecheap `.me` free 1 yr via GitHub Student Pack, else ~$10/yr | `clientflow.example` placeholder | Only non-free item |

### RAM budget on the 12 GB VM (target ≤ 8 GB used)

| Container | Approx. |
|---|---|
| postgres | 1 GB |
| clamav | 2–3 GB |
| api (2 workers) | 400 MB |
| web | 300 MB |
| worker + worker-ai + beat | 800 MB |
| valkey | 100 MB |
| prometheus + grafana + exporters | 600 MB |
| nginx | 50 MB |

## 3. Tooling

| Tool | Use |
|---|---|
| uv | Python packaging/lock |
| pnpm (via corepack; version pinned in `apps/web/package.json` `packageManager`) | JS packaging/lock |
| Node.js 24 LTS | JS runtime (Vitest 5 needs ≥ 22.12; Next 16 needs ≥ 20.9) |
| ruff (lint + format, rules incl. `S`, `B`), mypy (strict on `app/`) | Python quality |
| ESLint (Next config + typescript-eslint strict), Prettier (+ prettier-plugin-tailwindcss), `next typegen && tsc --noEmit` | TS quality |
| pytest 9.x, testcontainers 4.x, httpx, moto, factory-boy, freezegun | Backend tests |
| flask, flask-cors (dev only) | moto's server mode: the S3 stand-in of the local stack (`infra/dev-storage/serve.py`, D-39) |
| Vitest 5.x, Testing Library (`@testing-library/react`, `/dom`, `/jest-dom`, `/user-event`), jsdom, Playwright 1.66.x | Frontend unit + E2E (D-26) |
| pre-commit, gitleaks, pip-audit, `pnpm audit`, Trivy, OWASP ZAP baseline | Security gates |
| Docker, Docker Compose (buildx for arm64) | Runtime |
| Make | Task runner (`make dev`, `make test`, `make lint`, `make openapi`, `make migrate`) |

## 4. Deliberately excluded

| Excluded | Reason | Revisit when |
|---|---|---|
| LangChain / LangGraph / LlamaIndex / RAG / Qdrant | One structured LLM call; no retrieval, no agent loop | Semantic search over documents (try pgvector first) |
| Kubernetes | One VM; Compose is enough | Multi-node; optional k3s variant as a future learning exercise |
| Microservices / separate AI service | Solo developer; shared code path API + workers | Never for this scope |
| AWS compute, ElastiCache, GuardDuty | Not free long-term (AWS free plan is credit-based, 6 months) | If the project becomes commercial (storage adapter already S3-compatible) |
| Vercel | Same-origin cookie design is simpler with Nginx on the VM | — |
| TanStack Query | RTK Query covers it and matches developer skills | — |
| Better Auth / Clerk / NextAuth | Auth is owned by FastAPI to keep one runtime writing to the DB | Clerk is the fallback if auth slips |
| WebSockets | Polling is enough | Real-time collaboration |
