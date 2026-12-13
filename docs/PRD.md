# ClientFlow — Product Requirements Document

> **Edition:** Portfolio edition (free-tier, non-commercial). Last updated: 2026-12-13.
> **Source of truth for:** what we are building, for whom, and why. Technical detail lives in the other `docs/` files.

## 1. One-line summary

ClientFlow is a multi-tenant web app that small accounting and bookkeeping practices use to **chase clients for documents** on recurring deadlines: send a checklist, let the client upload from any device without an account, scan and AI-check every file, remind automatically until everything arrives.

## 2. Why this project exists

| Goal | What it means for decisions |
|---|---|
| **Primary: a portfolio project for job applications** | It must show production-grade engineering (multi-tenancy, auth, background jobs, file security, AI evaluation, CI/CD, monitoring) and be **live and easy for a recruiter to try in under 2 minutes**. |
| **Constraint: $0/month infrastructure** | Every service runs on a free tier. The only optional cost is a domain (~$10/yr, or free via the GitHub Student Pack). |
| **Secondary: a credible SaaS foundation** | The architecture must be able to become a paid product later without a rewrite (billing, plans, retention are designed in, but run in sandbox/demo mode). |

**Not a goal (this edition):** taking real payments, onboarding real firms, storing real client documents, legal/compliance sign-off.

## 3. Problem

Practices that need documents from dozens of clients (bank statements, invoices, P60s, receipts) chase them by email, track gaps in spreadsheets and re-send reminders by hand. Existing portals fail because clients forget logins, struggle on phones, and get reminders that do not say what is still missing. In the UK, Making Tax Digital for Income Tax (from 6 April 2026) turns once-a-year collection into a **quarterly** cycle for sole traders and landlords, multiplying the chasing.

## 4. Target users

| Persona | Description | Main job |
|---|---|---|
| **Firm owner** (staff, role `owner`) | Runs a 1–10 person practice | Set up the firm, templates, reminder policy, members, billing; see everything |
| **Staff member** (role `staff`) | Bookkeeper / accountant | Create requests, review uploads, accept/reject, chase overdue clients |
| **Client** (no account) | Sole trader, landlord, small business owner | Open a link, see what is missing, upload from phone, done |
| **Recruiter / interviewer** (demo visitor) | Evaluating the developer | Click "Try the demo", explore both staff and client sides with realistic data |

## 5. Core user stories (MVP)

Staff
- **US-01** As an owner I can sign up, verify my email and secure my account with an authenticator app (TOTP MFA).
- **US-02** As an owner I can invite staff by email and remove them.
- **US-03** As staff I can create, search, edit and archive clients.
- **US-04** As staff I can create a document request for a client from a template (seeded: *UK MTD quarterly*, *UK year-end*, *General onboarding*) or ad hoc, with a due date.
- **US-05** As staff I can make a request recur monthly/quarterly/annually so the next period's request is created automatically.
- **US-06** As staff I can send the request; the client receives an email with a secure link.
- **US-07** As staff I can see a dashboard of open, overdue, due-soon and awaiting-review requests.
- **US-08** As staff I can preview/download each uploaded file (only after it is malware-scanned clean) and accept or reject it with a reason; a rejection emails the client automatically.
- **US-09** As staff I can see the AI validation result per upload (type, period, legibility, name match) and a review queue of mismatches.
- **US-10** As staff I can configure reminders per request (interval, max count, overdue interval, quiet hours) and send a manual nudge.
- **US-11** As staff I receive in-app notifications (upload received, mismatch, request complete).
- **US-12** As staff I can download a completion report (CSV + print-friendly HTML).
- **US-13** As an owner I can see the audit log and choose a (sandbox) subscription plan.

Client
- **US-20** As a client I open the email link, click "Open my request", and see only what is still outstanding.
- **US-21** As a client I upload PDF/JPEG/PNG files (≤ 25 MB) from my phone with a progress bar.
- **US-22** As a client I am warned immediately if my upload looks wrong (wrong document/period/unreadable) and can replace it.
- **US-23** As a client I can mark an item "I don't have this" with a note.

Demo visitor
- **US-30** As a recruiter I click "Try the demo" and land in a private, pre-filled demo firm (no sign-up, no MFA) that is deleted after 24 h.
- **US-31** As a recruiter I can click "Open as client" on any request to experience the client portal, and view sent emails in an in-app **Outbox** (demo emails are never really sent).

## 6. Features by release

| Release | Features |
|---|---|
| **MVP (portfolio launch, ~8–9 weeks)** | US-01 → US-31; seeded templates; reminders + recurrence; ClamAV scanning; AI validation with eval report; CSV/HTML report; audit log; Paddle **sandbox** checkout + webhooks; demo mode; monitoring dashboards; CI/CD to Oracle Cloud |
| **Version 1** | ZIP export; staff upload on client's behalf; email bounce/complaint webhooks; daily staff digest email; CSV client import; firm branding on portal/emails; PDF report; comments per item; HEIC→JPEG; billing reconcile job |
| **Future** | SMS/WhatsApp reminders; checklist generation from last period; email-in ingestion; e-signature; Drive/OneDrive export; pgvector search over a client's documents; per-firm custom domains; k3s deployment variant |
| **Explicitly NOT in MVP** | Client accounts/passwords; OAuth/social login; WebSockets; microservices or separate AI service; LangChain/LangGraph/LlamaIndex/RAG/Qdrant; Kubernetes; real payments; OCR pipelines (Textract/Tesseract); folders/general DMS; multi-language UI; custom roles; admin impersonation |

## 7. Success criteria

| Criterion | Target |
|---|---|
| Live demo | Public URL; "Try the demo" → populated dashboard in < 5 s |
| Full loop works end-to-end | request → email → portal upload → scan → AI check → review → reminder stops → report, verified by Playwright E2E in CI |
| Tenant isolation | Automated cross-tenant test matrix passes; every `firm_id` table has RLS forced |
| AI quality (measured, published in README) | On the synthetic eval set: doc-type accuracy ≥ 90%, mismatch recall ≥ 90%, cost ≈ $0 (free tier) |
| Engineering quality | CI green on every merge: lint, types, tests (backend coverage ≥ 80% on `modules/*/service.py`), OpenAPI drift check, security scans |
| Operability | Grafana dashboard + alerts live; nightly backup with a documented restore drill done once |
| Cost | $0/month (domain excepted) |

## 8. Scope boundaries and assumptions

- **A1** Only synthetic documents are ever uploaded to the live demo (the Gemini free tier may use inputs to improve Google products). A banner states this on the portal and upload screens.
- **A2** English-only UI; UK-first templates and terminology (MTD, P60), dates shown as `DD MMM YYYY`.
- **A3** Files: PDF, JPEG, PNG; max 25 MB (5 MB in demo firms).
- **A4** Single region; single VM (Oracle Cloud Always Free, 2 OCPU / 12 GB Arm).
- **A5** The developer works ~25 h/week.
- **A6** A domain is available (placeholder `clientflow.example` throughout the docs — replace with your own).

## 9. Decisions that need the owner's input

See `docs/decisions.md` → "Open questions".
