# Changelog

All notable changes to ClientFlow. Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer. Tag a version at the end of each phase (`v0.<phase>.0`) and `v1.0.0` at portfolio launch.

## [Unreleased]

### Added
- Project documentation set (PRD, requirements, architecture, tech stack, design, database, API, security, AI validation, testing, deployment, roadmap, implementation plan, decisions) and Claude Code configuration (`CLAUDE.md`, `.claude/`, `.mcp.json`).
- Monorepo skeleton, root `Makefile` (`make help`), `.gitignore`, `.editorconfig`, and Claude Code guardrail hooks with tests (T0.1).
- Backend skeleton: FastAPI app factory with `GET /api/v1/healthz`, uv project, ruff/mypy/pytest config, hardened multi-stage API image (T0.2).
- Frontend skeleton: Next.js 16.5 app with design tokens, Inter font, baseline security headers, Vitest + Testing Library, Playwright config (T0.3).
- Local development stack (`make dev`): Postgres 18 with least-privilege roles, Valkey, Mailpit, hot-reloading API and web (T0.4).
- Git pre-commit hooks (`make hooks`): ruff, mypy, prettier, eslint, gitleaks secret scan, and blocks on committing `.env` files or keys (T0.5).
- Continuous integration on every PR and push to `main`: backend and frontend lint, type checks, tests and build, plus secret scanning and dependency audits (T0.6).

<!-- Template for each release:
## [0.1.0] - YYYY-MM-DD  (P1 Foundation)
### Added
### Changed
### Fixed
### Security
-->
