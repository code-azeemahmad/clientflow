# ClientFlow — Roadmap

**Rule:** build the full loop thinly (request → portal upload → scan → AI check → review → reminder → report) before polishing any part, and deploy early. Work **one phase at a time, one task at a time**; a phase is done only when its exit criteria pass. Task-level steps are in `implementation-plan.md`; status lives in `project-management/tasks.md`.

Estimated effort ≈ **205 hours ≈ 8–9 weeks at ~25 h/week**.

```text
P0 Setup ─► P1 Foundation ─► P2 Auth & firm ─► P3 Core domain ─► P4 Portal & uploads ─► P5 Email/reminders/recurrence
                                                                          │
                                                                          └─► P6 AI validation ─► P7 Reports/billing/demo ─► P8 Deploy & polish
(T0.7 cloud accounts start in week 1 — Oracle Arm capacity can take days to obtain)
```

| Phase | Weeks | Hours | Objective | Key outputs | Depends on |
|---|---|---|---|---|---|
| **P0 Setup** | 1 | 15 | Repo, tooling, CI, local stack, cloud accounts | Monorepo; `make dev` runs api+web+pg+valkey+mailpit; CI green; Oracle VM + domain on Cloudflare | — |
| **P1 Foundation** | 1–2 | 20 | Backend skeleton that every feature relies on | Config, DB roles, `tenant_session`, RLS helper, errors, logging, metrics, rate limit, audit, OpenAPI→RTK codegen pipeline | P0 |
| **P2 Auth & firm** | 2–3 | 25 | Secure staff accounts and firm settings | Signup/verify/login/MFA/reset/invites; staff shell UI; CSRF; lockout | P1 |
| **P3 Core domain** | 3–4 | 25 | Clients, templates, requests, items, dashboard | CRUD + status machines + plan limits; staff pages | P2 |
| **P4 Portal & uploads** | 4–5 | 30 | Clients can upload safely | Portal links/sessions; R2 presigned PUT; ClamAV scan; review accept/reject; notifications | P3 |
| **P5 Email & jobs** | 5–6 | 25 | Chasing on autopilot | Outbox + Resend/Mailpit; request/reject/complete emails; reminder engine; recurrence; Outbox page | P4 |
| **P6 AI validation** | 6–7 | 20 | The differentiator, measured | Validator adapters; checks; portal warnings; review queue; eval report | P4 (P5 for notifications polish) |
| **P7 Reports, billing, demo** | 7–8 | 25 | Portfolio-ready product surface | CSV/HTML reports; audit page; Paddle sandbox; retention; **demo mode**; landing page | P5, P6 |
| **P8 Deploy & polish** | 8–9 | 20 | Live, monitored, documented | arm64 images; Oracle deploy; backups + drill; Prometheus/Grafana; security checklist; README with demo + eval | P7 (T8.1–T8.3 may start after P4) |

## Phase exit criteria

| Phase | Done when |
|---|---|
| P0 | `make dev` boots all services; `make check` passes; CI green on `main`; Oracle VM reachable by SSH; domain resolves through Cloudflare |
| P1 | Migration 0001 applies/reverts; schema test proves RLS forced; `/healthz`, `/readyz`, `/metrics` work; error shape test passes; `make openapi` produces `contracts/openapi.json` + `generated.ts` and CI drift check works |
| P2 | Playwright *staff-onboarding* passes; all auth tests green; no `S` route reachable without MFA (authz matrix) |
| P3 | Staff can create client → request from template → see it on dashboard; status-machine table tests and cross-tenant matrix pass |
| P4 | Portal upload works end-to-end locally with real clamd; EICAR blocked; only clean files downloadable; accept/reject updates request status |
| P5 | Playwright *request-loop* and *reject-loop* pass; 30-day reminder timeline test and 1-year recurrence test pass; demo/suppressed emails visible in Outbox |
| P6 | Eval report meets targets (`ai-validation.md`); portal warning appears for mismatches; review queue works with keyboard |
| P7 | Playwright *demo* passes; Paddle sandbox checkout updates plan via webhook; reports download; retention + demo cleanup tested |
| P8 | Public URL live behind Cloudflare; deploy via workflow; restore drill done; dashboards + alerts live; security checklist (security.md §11) complete; README final; tag `v1.0.0` |

## Milestones

| Milestone | End of | Demo-able result |
|---|---|---|
| M1 "Skeleton" | P1 | Health checks, CI, deployed hello-world optional |
| M2 "Staff can work" | P3 | Create clients and requests |
| M3 "Loop closed" | P5 | Client uploads, reminders chase, staff reviews |
| M4 "Smart" | P6 | AI warnings + published eval numbers |
| M5 "Portfolio launch" | P8 | Live demo link on CV |

## After launch (Version 1 candidates, pick by interview value)

ZIP export · staff upload on behalf · email bounce webhooks · daily digest · CSV client import · firm branding · PDF report · comments per item · HEIC conversion · billing reconcile · k3s deployment variant (learning exercise; keep Compose as primary).

## Explicitly not in this roadmap

Client accounts, OAuth, WebSockets, microservices, LangChain/LangGraph/RAG/Qdrant, Kubernetes as primary runtime, real payments, OCR pipelines, multi-language, custom roles.
