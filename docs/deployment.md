# ClientFlow — Deployment & Infrastructure

Target: **$0/month**. One Oracle Cloud Always Free Arm VM behind Cloudflare. Images built in GitHub Actions (arm64), pushed to GHCR, pulled on the VM.

## 1. Environments

| Env | Runs where | Data | Email | LLM | Storage |
|---|---|---|---|---|---|
| local | Docker Compose on your laptop | Local PG | Mailpit (`http://localhost:8025`) | `fake` (or Gemini key) | moto server (`storage` service, emptied on restart; D-39) |
| test/CI | GitHub Actions | testcontainers | fake | fake | moto |
| production | Oracle VM | PG container + nightly backups | Resend (demo firms suppressed) | Gemini free tier | R2 `clientflow-docs` |

No separate staging VM (free limits). Use a **pre-deploy smoke run** of the production compose file in CI (`compose.prod.yml` with test env) and keep production deploys manual (`workflow_dispatch` with an image tag).

## 2. Local development

```bash
git clone … && cd clientflow
cp infra/compose/.env.example infra/compose/.env    # dev DB passwords + optional host ports; compose reads it
cp apps/api/.env.example apps/api/.env && cp apps/web/.env.example apps/web/.env   # from T1.1 (optional overrides)
make hooks      # pre-commit install (first commit builds gitleaks once, a few minutes)
make dev-key    # prints FIELD_ENCRYPTION_KEY=…: add it to apps/api/.env once (two-factor setup needs it)
make dev        # docker compose -f infra/compose/compose.dev.yml up --build
make migrate    # alembic upgrade head (as clientflow_owner)
make seed-dev   # optional: a dev firm with sample data
# web http://localhost:3000 · api http://localhost:8000/api/docs · mailpit http://localhost:8025 · grafana http://localhost:3001
```

> **Role script changed (T1.2, D-27):** clusters initialised before 2026-12-14 lack `clientflow_definer`. The init scripts only run on an empty volume, so recreate the dev database once: `make down && docker volume rm clientflow_pgdata && make dev` (dev data only). Check the volume name with `docker volume ls`.

`compose.dev.yml` services: `postgres` (18; init runs `infra/scripts/create_db_roles.sql` and the dev-only `create_db_roles.dev.sql`, passwords from `infra/compose/.env`), `valkey`, `mailpit`, `storage` (moto as an S3 server on port 9000, `STORAGE_HOST_PORT`; presigned URLs use `http://storage.localhost:9000`; files vanish on restart), `api` (Dockerfile `dev` target, uvicorn --reload, `app/` mounted read-only), `web` (`node:24-slim`, `pnpm dev`, container-owned `node_modules`/`.next` volumes; `API_INTERNAL_URL=http://api:8000` makes `next dev` forward `/api/*` to the API, which Nginx does in production); `worker` (queues `default,emails`) and `beat` run the api image; they do not reload on code changes (`docker compose -f infra/compose/compose.dev.yml restart worker beat`), and `worker-ai` is added with the first `ai` task (P6); optional profile `scan` (clamav) and `monitoring` (prometheus, grafana). Ports bind to `127.0.0.1`; host ports are overridable via `*_HOST_PORT` in `infra/compose/.env`. Default `SCANNER_BACKEND=fake` to save RAM locally.

## 3. Configuration (env vars)

API settings are typed in `apps/api/app/core/config.py` and documented per variable in `apps/api/.env.example`. `APP_ENV` is required. With `APP_ENV=production` the API refuses to start unless every **Prod** variable below is set, no adapter is `fake`, email is `resend`, `APP_BASE_URL` is https and not localhost, `S3_ENDPOINT_URL` is https, `DATABASE_URL` neither uses `clientflow_owner` nor equals `MIGRATIONS_DATABASE_URL`, `SECRET_KEY` has at least 64 characters and `FIELD_ENCRYPTION_KEY` is a valid Fernet key. Boot errors are a `SettingsError` naming variables, never values: first any value that does not parse (bad DSN prefix, port out of range, …), then — once every value parses — one error listing all missing variables and cross-field problems. Empty values (`VAR=`) count as unset. `PADDLE_ENV=sandbox` is allowed in production (portfolio edition). In every environment, a selected adapter needs its own variables (e.g. `STORAGE_BACKEND=s3compat` needs the four `S3_*`).

| Var | Example | Prod | Notes |
|---|---|---|---|
| `APP_ENV` | `production` | ✔ | `local` / `test` / `production`; no default |
| `APP_BASE_URL` | `https://app.clientflow.example` | https | Used in emails/links; default `http://localhost:3000` |
| `SECRET_KEY` | 64 random bytes (`secrets.token_urlsafe(64)`) | ✔ | Signing CSRF values |
| `FIELD_ENCRYPTION_KEY` | Fernet key | ✔ | TOTP secrets |
| `DATABASE_URL` / `MIGRATIONS_DATABASE_URL` | `postgresql+psycopg://clientflow_app:…@postgres/clientflow` / `…clientflow_owner…` | ✔ / — | Two roles. The owner DSN is not required by the API; give it only to the migrate container |
| `VALKEY_URL` | `redis://valkey:6379/0` | ✔ | Broker + rate limits + cache |
| `STORAGE_BACKEND`, `S3_ENDPOINT_URL`, `S3_ACCESS_KEY_ID`, `S3_SECRET_ACCESS_KEY`, `S3_BUCKET` | `s3compat`, `https://<acct>.r2.cloudflarestorage.com` | ✔ | `fake` \| `s3compat`; R2 token scoped to one bucket |
| `SCANNER_BACKEND`, `CLAMD_HOST`, `CLAMD_PORT` | `clamav`, `clamav`, `3310` | ✔ | `fake` \| `clamav` |
| `EMAIL_BACKEND`, `SMTP_HOST`, `SMTP_PORT`, `RESEND_API_KEY`, `EMAIL_FROM_DOMAIN` | `resend` | ✔ (resend) | `fake` \| `smtp` (Mailpit locally) \| `resend` |
| `LLM_PROVIDER`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `AI_RATE_LIMIT` | `gemini` | ✔ (provider key) | see `ai-validation.md`; `AI_RATE_LIMIT` is `<n>/s\|m\|h` |
| `PADDLE_ENV`, `PADDLE_API_KEY`, `PADDLE_WEBHOOK_SECRET`, `PADDLE_CLIENT_TOKEN`, `PADDLE_PRICE_IDS` | `sandbox` | ✔ (all but env) | `PADDLE_PRICE_IDS` is JSON `{"<plan>:<interval>": "pri_…"}` |
| `SENTRY_DSN_API` | | | Optional |
| `DEMO_ENABLED`, `DEMO_MAX_ACTIVE`, `DEMO_PER_IP_DAILY` | `true`, `200`, `5` | | Defaults `false`, `200`, `5` |

Not read by the API:
- `NEXT_PUBLIC_SENTRY_DSN`: web, documented in `apps/web/.env.example`.
- `BACKUP_AGE_RECIPIENT`, `BACKUP_S3_BUCKET`, `BACKUP_S3_*`: backup script (P8), with a separate write-only R2 token.
- `CLIENTFLOW_*_PASSWORD`, `*_HOST_PORT`: dev compose only (`infra/compose/.env.example`).

## 4. One-time cloud setup (checklist)

1. **Domain** → add to Cloudflare (free); nameservers switched.
2. **Oracle Cloud:** create account (choose home region carefully), create VM: shape `VM.Standard.A1.Flex` **2 OCPU / 12 GB**, Ubuntu 24.04 aarch64, 100 GB boot volume, your SSH key. If "Out of host capacity", retry later or pick another availability domain.
3. **Oracle networking:** VCN security list ingress 22 (your IP), 80, 443; reserve a public IP.
4. **Provision VM:** `infra/scripts/provision_vm.sh` → creates `deploy` user, disables password SSH, installs Docker Engine + compose plugin, `ufw` (allow 22, 80/443 from Cloudflare ranges only), `unattended-upgrades`, Docker log rotation, `/opt/clientflow` layout, cron for backups.
5. **Cloudflare:** DNS `A app → VM IP` (proxied); SSL/TLS "Full (strict)"; create Origin CA certificate → `/opt/clientflow/certs/`; Always Use HTTPS; WAF managed rules on; rate-limit rule for `/api/v1/auth/*` and `/api/v1/demo/start`; optional Cloudflare Access (free) on `/grafana`.
6. **R2:** buckets `clientflow-docs`, `clientflow-backups`; API tokens (app: object read/write on docs; backup: write on backups); CORS from `infra/r2/cors.json` (PUT only, from the app origin — replace the placeholder `https://app.clientflow.example` with the real domain before configuring the bucket — header `Content-Type`; the browser sets Content-Length itself; S3 `PutBucketCors` JSON, accepted by the dashboard's CORS editor). `infra/r2/cors.dev.json` (`http://localhost:3000`) is for the dev bucket `clientflow-dev` only, never the production bucket; lifecycle: abort incomplete multipart after 1 day; backups expire after 14 days.
7. **Resend:** add domain `mail.clientflow.example`; add SPF, DKIM records in Cloudflare; DMARC `v=DMARC1; p=none; rua=mailto:…` (Gmail sender rules).
8. **Gemini:** API key in Google AI Studio.
9. **Paddle sandbox:** account, products/prices for solo/practice/firm (monthly/yearly), webhook → `https://app.clientflow.example/api/v1/webhooks/paddle`, client-side token.
10. **Sentry** projects (web, api); **UptimeRobot** monitors (`/api/v1/healthz`, `/`).
11. **GitHub:** repo public; secrets `VM_HOST`, `VM_SSH_KEY`, `GHCR` uses `GITHUB_TOKEN`; environment `production` with required manual approval.
12. Copy `.env` to `/opt/clientflow/.env` (0600).

## 5. Production compose (shape)

```yaml
# infra/compose/compose.prod.yml (abridged)
services:
  nginx:      { image: nginx:1-alpine, ports: ["80:80","443:443"], volumes: [../nginx:/etc/nginx:ro, /opt/clientflow/certs:/certs:ro], depends_on: [web, api] }  # api location: proxy_set_header X-Request-ID $request_id; (never pass the client's)
  web:        { image: ghcr.io/<you>/clientflow-web:${TAG}, env_file: /opt/clientflow/.env }
  api:        { image: ghcr.io/<you>/clientflow-api:${TAG}, command: uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 --proxy-headers --no-access-log }
  worker:     { image: ghcr.io/<you>/clientflow-api:${TAG}, command: celery -A app.workers.celery_app worker -Q default,emails -c 2 }
  worker-ai:  { image: ghcr.io/<you>/clientflow-api:${TAG}, command: celery -A app.workers.celery_app worker -Q ai -c 2 }
  beat:       { image: ghcr.io/<you>/clientflow-api:${TAG}, command: celery -A app.workers.celery_app beat --schedule /tmp/celerybeat-schedule }   # /app is read-only; needs only APP_ENV, VALKEY_URL
  migrate:    { image: ghcr.io/<you>/clientflow-api:${TAG}, command: alembic upgrade head, profiles: ["migrate"] }
  postgres:   { image: postgres:18, volumes: [pgdata:/var/lib/postgresql/data] }
  valkey:     { image: valkey/valkey:9, command: valkey-server --appendonly yes }
  clamav:     { image: clamav/clamav-debian:1.5, volumes: [clamdb:/var/lib/clamav] }  # arm64 (clamav/clamav is amd64-only)
  prometheus: { image: prom/prometheus, volumes: [../monitoring/prometheus.yml:/etc/prometheus/prometheus.yml:ro] }
  grafana:    { image: grafana/grafana, environment: [GF_SERVER_ROOT_URL=https://app.clientflow.example/grafana/, GF_SERVER_SERVE_FROM_SUB_PATH=true] }
  node-exporter: { image: prom/node-exporter }
  postgres-exporter: { image: prometheuscommunity/postgres-exporter }
# all services: restart: unless-stopped, healthchecks, mem_limit per RAM budget (tech-stack.md), json-file log rotation
```

## 6. CI/CD

```text
PR / push to main ── ci.yml
  ├─ api: ruff, mypy, pytest (testcontainers), migration up/down
  ├─ web: make openapi + git diff (contract drift, T1.9), eslint, tsc, vitest, next build
  ├─ e2e: compose (fake LLM/scanner) + playwright           (main + PRs labelled e2e)
  ├─ security: gitleaks, pip-audit, pnpm audit
  └─ images (main only): docker buildx --platform linux/arm64 → ghcr.io/<you>/clientflow-{api,web}:sha-<short>, Trivy scan

deploy.yml (workflow_dispatch: tag) — environment "production" (manual approval)
  1 ssh deploy@VM "cd /opt/clientflow && TAG=<tag> docker compose pull"
  2 run migrate profile (alembic upgrade head as clientflow_owner)
  3 docker compose up -d --remove-orphans
  4 smoke: curl /api/v1/healthz, /, POST /demo/start (expect 201), check Celery heartbeat
  5 on failure: redeploy previous TAG (runbooks/rollback.md)

security-scan.yml (weekly): Trivy on latest images, ZAP baseline against production
ai-eval.yml (manual): run evals with GEMINI_API_KEY (environment "ai-eval", main only), upload report artifact
```

Build arm64 natively on GitHub's Arm Linux runners (`runs-on: ubuntu-24.04-arm`, available for public repos — verify) to avoid slow QEMU emulation.

**`ci.yml` today (T0.6):** jobs `api`, `web`, `security` run on every PR, push to `main` and weekly (new advisories). They call the same Makefile targets as `make check`. `security` runs gitleaks (full history + tree, with a config written by the workflow; in-repo `.gitleaks.toml`, `.gitleaksignore` and `gitleaks:allow` are ignored so a PR cannot disable its own scan), `infra/scripts/check_forbidden_files.sh` (CI copy of the pre-commit file guards), pip-audit (runtime + dev deps, `--strict`) and `pnpm audit --audit-level high`. Actions are pinned by SHA; gitleaks is a checksum-verified binary; pnpm is the hash-pinned `packageManager` version. The other jobs above arrive with their phases (migrations/OpenAPI P1, e2e P4, images P8). **T4.6:** job `clamav` (not a required check: it depends on ClamAV's signature mirror) starts `clamav/clamav-debian:1.5` with `infra/clamav/clamd.conf` after checkout, waits for `clamdcheck.sh`, and runs `tests/integration/test_clamd_live.py` (EICAR found, a clean PDF passes, a stream past `StreamMaxLength` gets no verdict); locally that file is skipped unless `CLAMD_TEST_HOST` is set.

**Audit findings without a fix:** don't weaken the gate. Add the advisory ID to the job (`pip-audit --ignore-vuln <ID>` / `pnpm.auditConfig.ignoreGhsas` in `apps/web/package.json`) with a comment naming the reason and a review date, and note it in `progress.md`.

**GitHub settings (owner, once):** ruleset on `main` (PR required, required checks `api`/`web`/`security` from GitHub Actions, up to date before merge, no force push or deletion, no bypass); Actions → workflow permissions "read", no PR creation by Actions, approval required for fork PR workflows, only selected actions and SHA pinning required; secret scanning + push protection, Dependabot alerts, private vulnerability reporting.

## 7. Backups and recovery

- `infra/scripts/backup_db.sh` (cron 02:30 UTC): `pg_dump -Fc` → `age -r $BACKUP_AGE_RECIPIENT` → upload to `clientflow-backups/YYYY/MM/DD.dump.age`; writes heartbeat metric; R2 lifecycle keeps 14 days.
- Documents in R2 are not backed up separately (portfolio, synthetic); note this as a commercial-path gap.
- `restore_db.sh <date>` restores into a scratch database; `restore_drill.sh` runs monthly and compares row counts.
- RPO 24 h, RTO 4 h. Keep the `age` private key offline (password manager).

## 8. Monitoring and alerts

- Prometheus scrapes: `api:8000/api/v1/metrics`. **Planned (T8), not yet in the repo:** Nginx denies `/api/v1/metrics` and `/api/v1/readyz` from outside (`location = /api/v1/metrics { deny all; }`, same for readyz) — mandatory before the first deploy; the prod api service runs `--workers 2` (§5), so it must set `PROMETHEUS_MULTIPROC_DIR=/run/prometheus` on an **empty tmpfs** (`tmpfs: [/run/prometheus]`, wiped on every start) — api service only, not the Celery services sharing the image — or each scrape sees one worker only; node-exporter, postgres-exporter, Celery queue-depth gauge (exposed via API metrics registry from Valkey `LLEN`).
- Grafana dashboards (provisioned JSON): *API* (RPS, p95, 5xx), *Jobs* (queue depth, task failures, reminder sends), *Uploads & AI* (statuses, decisions, latency), *Host* (CPU, RAM, disk), *Postgres*.
- Alert rules (Grafana → email): 5xx > 2 % 5 min; queue depth > 200 10 min; disk > 80 %; RAM > 90 % 10 min; backup heartbeat > 26 h; Celery beat heartbeat stale > 15 min.
- UptimeRobot: homepage + `/api/v1/healthz` every 5 min. The api container healthcheck stays on `/api/v1/healthz` (a Valkey blip must not mark the API unhealthy or restart-loop it); `/api/v1/readyz` gates deploys (smoke step) and Nginx/monitoring. Probe intervals ≥ 10 s (worst case ≈ 5 s connect + 2 s query + 2 s Valkey).
- Sentry: errors from web/api/workers.

## 9. Maintenance cadence

| When | What |
|---|---|
| Weekly | Merge Renovate PRs; rebuild images (base image patches); review Sentry |
| Monthly | Next.js security release check; restore drill; review Oracle usage stays within Always Free |
| Quarterly | Rotate R2 tokens, Resend key, `SECRET_KEY` (sessions invalidated — fine for demo) |

## 10. Cost summary

| Item | Cost |
|---|---|
| Oracle VM, Cloudflare, R2 (≤ 10 GB), Resend free, Gemini free, Paddle sandbox, GitHub public, Sentry, UptimeRobot | $0 |
| Domain | $0 (Student Pack `.me`, 1 yr) or ~$10/yr |
| **Total** | **$0–1/month** |

Free-tier risks: Oracle limit changes (already halved in 2026) or capacity; Gemini free-tier terms/limits; R2 > 10 GB (demo cleanup prevents). Fallback if Oracle is lost: any 8 GB VPS (~$10/mo) runs the same compose file unchanged. Never switch production to the fake scanner; if RAM is short, drop the monitoring containers first.
