---
name: run-checks
description: Run ClientFlow's quality gates (lint, typecheck, backend and frontend tests, optional e2e) and fix failures properly. Use before finishing any task or when CI fails.
argument-hint: "[optional: e2e]"
allowed-tools: Bash(make *) Bash(uv run *) Bash(pnpm *) Bash(git diff *) Bash(git status *)
---

Run the quality gates and get them green without cheating.

1. Make sure the local stack prerequisites are up (Docker running for testcontainers).
2. Run `make check`. If `$ARGUMENTS` contains `e2e`, also run `make e2e`.
3. For each failure, in this order: formatting → lint → types → unit → integration → security tests → web tests → e2e.
   - Read the failing output carefully; find the root cause in the code under test.
   - Fix the code. Only change a test if the test itself is wrong according to `docs/requirements.md` / `docs/testing.md`, and say why.
   - **Never** add `# type: ignore`, `# noqa`, `eslint-disable`, `pytest.skip`, or loosen thresholds without asking me.
4. Re-run until everything passes.
5. If `contracts/openapi.json` drift is reported, run `make openapi` and check the diff is intended.
6. Report: commands run, failures found, root causes, fixes, final status.
