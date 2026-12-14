# ClientFlow — Decision Log

Format: ID · decision · alternatives · reasons · consequences. **Status:** Accepted unless stated. Add a new entry (never rewrite history) before any architectural change; mark superseded entries.

| ID | Decision | Alternatives considered | Why | Consequences |
|---|---|---|---|---|
| D-01 | **Modular monolith** (FastAPI + Celery in one package; one Next.js app) | Microservices; separate AI service | Solo developer; one code path for API and workers; simpler deploys | Module boundaries enforced by convention + review, not network |
| D-02 | **Portfolio edition: $0 infrastructure** | Hetzner + AWS S3/GuardDuty (~$11–15/mo, commercial blueprint) | Project's purpose is job applications; must stay free | Single free VM; demo-scale limits; commercial path documented (D-16) |
| D-03 | **Oracle Cloud Always Free Arm VM** (2 OCPU/12 GB) running everything via Docker Compose | Render/Railway free tiers (sleep, no workers, expiring DBs); Fly.io; AWS free credits (6-month expiry) | Only free option that runs Postgres + Celery + ClamAV + monitoring 24/7 | Arm64 images required; capacity may be scarce at sign-up; must stay within limits or instance is terminated |
| D-04 | **Cloudflare R2** for documents, **presigned PUT** + post-upload HeadObject verification | AWS S3 presigned POST (enforces size, not free long-term); Oracle Object Storage (S3-compatible, 20 GB free) | 10 GB free, zero egress, S3 API via boto3 | R2 lacks POST policies → size enforced after upload; accepted risk mitigated by 5-min URL expiry, per-session presign limits, immediate delete of oversize objects. Storage adapter is S3-compatible so AWS S3 is a config change |
| D-05 | **ClamAV container** for malware scanning | GuardDuty Malware Protection for S3 ($0.09/GB, AWS-only) | Free; works with R2 | ~2–3 GB RAM; signature updates via freshclam; scan done by worker |
| D-06 | **Postgres 18 in a container** + nightly encrypted dump to R2 | Neon free (0.5 GB), Supabase free (pauses), Render free (expires 30 d) | Full control, RLS + roles, no pauses | Backups/restores are our job (scripts + drill) |
| D-07 | **Valkey 9 in a container** (broker, rate limit, cache) | Upstash free (500K commands/month — Celery polling exhausts it) ; Redis 8 (AGPL option) | Free, Redis-protocol compatible | One more container to run; state that matters lives in Postgres (D-09) |
| D-08 | **Celery 5.7 + one beat** | Procrastinate (Postgres queue, self-described not fully production-ready); arq/Dramatiq | Developer skill; mature; beat | Beat must be a singleton; tasks idempotent |
| D-09 | **Schedules and job state in Postgres** (`next_reminder_at`, series `next_period_start`) | State in broker / beat schedule | Broker loss can't lose reminders | Periodic scan tasks query Postgres |
| D-10 | **Auth owned by FastAPI** (argon2id sessions, TOTP MFA, portal tokens) | Better Auth (Next.js) + JWT bridge; Clerk; Auth.js (maintenance mode) | One runtime writes auth data; tenant context set in one place; shows security skill | Larger owned surface → strict tests + security reviewer; Clerk is fallback if schedule slips |
| D-11 | **Same origin via Nginx** (`/` → web, `/api` → api) on the VM | Vercel for web + API subdomain (CORS, cross-site cookie care) | First-party cookies, no CORS, one deploy target | Next.js runs on the VM (fits RAM budget) |
| D-12 | **Nginx** reverse proxy with Cloudflare Origin CA cert ("Full (strict)") | Caddy (auto-TLS); Traefik | Developer skill (Nginx on CV); Cloudflare cert lasts years | Cert renewal not needed for ~15 yrs; must restrict 80/443 to Cloudflare IPs |
| D-13 | **Pool multi-tenancy with forced RLS** + explicit `firm_id` filters | Schema-per-tenant; DB-per-tenant | AWS guidance for many small tenants; simple migrations | Pre-tenant lookups need `SECURITY DEFINER` functions (listed in `database.md`) |
| D-14 | **Sync SQLAlchemy on psycopg 3** in API and workers | Async SQLAlchemy in API + sync in workers | One data layer; slow I/O is offloaded anyway | `def` endpoints in threadpool |
| D-15 | **Redux Toolkit + RTK Query (codegen from OpenAPI)** | TanStack Query + openapi-fetch (commercial blueprint choice) | Developer skill on CV; typed generated hooks; cache invalidation via tags | Codegen step in `make openapi`; keep slices minimal (server data stays in RTK Query cache) |
| D-16 | **Commercial path documented, not built**: Hetzner/AWS S3+GuardDuty, Neon, Paddle live (Stripe unavailable in Pakistan; Lemon Squeezy closing) | Building commercial features now | Keeps scope to 8–9 weeks | Adapters (storage, billing, LLM) make the switch config-level |
| D-17 | **AI = one structured LLM call + deterministic checks**; **Gemini free tier** default, Anthropic optional | LangChain/LangGraph agents, RAG, Qdrant; OCR pipelines | No retrieval or multi-step reasoning needed; measurable; cheap | Synthetic docs only on free tier; provider-agnostic interface; eval drives choice |
| D-18 | **AI suggests, code decides, staff accept** | Auto-accept by AI | Trust + safety; prompt-injection resistance | Auto-accept flag exists but hidden in MVP |
| D-19 | **Demo mode** (ephemeral seeded firms, no MFA, no outbound email, 24 h TTL) | Shared demo account; video only | Recruiters try it in seconds; isolation demonstrates RLS | Caps + cleanup job required; demo users can't touch real auth flows |
| D-20 | **Resend** (prod, free 100/day) + **Mailpit** (local) behind `EmailSender` | SES (needs AWS); Brevo (300/day) | Simple API; domain auth | Demo never sends; real sends limited to own testing |
| D-21 | **Paddle sandbox** for billing | No billing; Stripe test mode (account not possible from Pakistan) | Shows webhook/idempotency/plan-limit skills | No real money; banner states sandbox |
| D-22 | **Self-hosted Prometheus + Grafana** (+ node/postgres exporters) and Sentry free | Grafana Cloud free (commercial blueprint) | Shows Prometheus/Grafana skills; free; RAM available | Grafana must be protected (basic auth / Cloudflare Access) |
| D-23 | **openapi.json committed + drift check** | Runtime schema fetch | Reviewable contract; deterministic FE codegen | `make openapi` after API changes |
| D-24 | **Public GitHub repo**, GHCR images, arm64 builds on GitHub's Arm runners | Private repo (limited minutes) | Unlimited Actions minutes for public repos; recruiters can read code | Never commit secrets (gitleaks) |
| D-25 | **Python 3.14, Postgres 18, Next.js 16.5** | Python 3.15, PG 19 (newest) | Ecosystem/wheel maturity | Upgrade after launch |
| D-26 | **Frontend test support packages: jsdom, @testing-library/dom, @testing-library/jest-dom, @testing-library/user-event** (dev only) | happy-dom; bare Testing Library without matchers/user-event | Standard Vitest + Testing Library setup; realistic form interaction tests; approved 2026-12-13 (T0.3) | Dev-only; Node ≥ 22.12 required by Vitest 5 → project standardises on **Node 24 LTS** (`apps/web/.node-version`, `engines`) |
| D-27 | **`clientflow_definer` (NOLOGIN, BYPASSRLS) owns the SECURITY DEFINER pre-tenant functions**; migrations create and drop them under `SET LOCAL ROLE clientflow_definer` (`clientflow_owner` is a SET-only member, no INHERIT) | Owner-owned functions (see no rows: FORCE RLS applies to the owner, verified in PG 18 docs); policy exemption `OR current_user = 'clientflow_definer'` on every table; dropping FORCE | Keeps FORCE RLS on every tenant table; one narrow bypass in a role nobody can log in as; policies stay uniform | The definer reads only tables granted per function (`grant_definer_select`); functions return ids only, `search_path` pinned, EXECUTE only for `clientflow_app`. A schema test must allow-list BYPASSRLS roles (T1.5). The definer holds CREATE on `public` only inside the migration step that creates a function (granted and revoked in the same transaction), so code running as it cannot plant objects. The owner can `SET ROLE` to it, which adds nothing (the owner can already `NO FORCE` its tables). Existing clusters need the role added (dev: recreate the Postgres volume). Approved 2026-12-14 (T1.2) |
| D-28 | **`clientflow_app` has no DELETE on `firms`** (migration 0002): the app soft-deletes (`deleted_at`); hard deletes (demo cleanup, retention) go through a dedicated maintenance path added in P7 | Keep app DELETE and document that a firm delete cascades its audit trail | A firm delete cascades to every tenant table incl. `audit_events` (FK cascades run as the table owner), so one injected or buggy statement could erase a tenant's audit history | P7 must add the hard-delete path (e.g. a `purge_firm`/`expired_demo_firms` maintenance step running as a role with DELETE on `firms`; a new definer function needs its own entry here). Approved 2026-12-14 |
| D-29 | **Contract pipeline details (T1.9), approved by the owner 2026-12-14:** (1) add `react-redux` 9.x, the React bindings RTK Query hooks need; (2) codegen config `apps/web/openapi-config.mjs`, JSDoc-typed; (3) `baseApi` uses `baseUrl: ""` with `credentials: "same-origin"`; (4) the drift check runs inside the required `web` CI job; (5) RTK packages are pinned to exact versions | (2) a `.ts` config, which needs esbuild-runner or ts-node (also new dependencies); (3) `baseUrl: "/api/v1"` + `credentials: "include"`, as first planned; (4) a separate `contract` job | (1) RTK Query React hooks cannot run without the bindings; (2) avoids extra dev dependencies; (3) contract paths already contain `/api/v1`, so a `/api/v1` base would double the prefix, and same-origin never sends cookies to another origin; (4) `api`/`web`/`security` are the required status checks, and a new job would not gate merges without changing branch protection; (5) codegen output must not change when the lockfile is regenerated | The `web` job also sets up uv/Python. Queries run in the browser only (`browserOnly` returns an error during a server render), because a relative URL cannot be fetched there. pnpm's pending "skills" approval for `@reduxjs/toolkit` (bundled agent-skill Markdown) is left unapproved, because unreviewed third-party agent instructions would be a prompt-injection path |

## Not doing (and why) — keep for interviews

Kubernetes (one node), LangGraph/RAG/Qdrant (no retrieval or agent loop), WebSockets (polling suffices), client accounts (adoption killer), OCR (LLM reads PDFs natively), real payments (not commercial yet).

## Open questions (need your input)

| # | Question | Default if no answer |
|---|---|---|
| Q-1 | Which domain will you use? | Placeholder `clientflow.example`; app at `app.` subdomain |
| Q-2 | Are you eligible for the GitHub Student Pack (free `.me` domain)? | Buy a cheap domain (~$10/yr) |
| Q-3 | Oracle home region (Arm capacity varies)? | Try a less busy region near you; it can't be changed later |
| Q-4 | Use your own name/branding on the landing page and link to your CV/LinkedIn? | Yes, footer links |
| Q-5 | Do you have Anthropic API credits to run the comparison eval? | Gemini-only eval; Anthropic adapter tested with fake responses |
| Q-6 | Keep UK MTD focus for templates/copy, or localise to Pakistan/GCC? | UK MTD (strongest research case) |

## Items to verify during implementation (flagged by research)

| Item | Verify in |
|---|---|
| Next.js 16 `proxy.ts` (renamed from `middleware.ts`) | ✅ Verified 2026-12-13 (T0.3, Next 16.5.1 docs): file `src/proxy.ts`, named export `proxy`; `middleware.ts` deprecated (codemod `middleware-to-proxy`) |
| R2 honours signed `Content-Length` on presigned PUT; `response-content-disposition` on GET | Phase 4 |
| `clamav/clamav` arm64 image tag | Phase 4 |
| Gemini free-tier model name, RPM/RPD limits, structured output params | Phase 6 |
| Paddle webhook signature header + `custom_data` + Paddle.js CSP domains | Phase 7 |
| GitHub arm64 runners for public repos | Phase 8 |
| Oracle idle-instance reclamation policy | Phase 8 |
| `FORCE ROW LEVEL SECURITY` behaviour on PG 18 | ✅ Verified 2026-12-14 (T1.2): applies to the table owner; superusers/BYPASSRLS always bypass → D-27 |
