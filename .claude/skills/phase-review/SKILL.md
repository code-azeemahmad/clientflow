---
name: phase-review
description: Verify that a ClientFlow roadmap phase meets its exit criteria before moving on, and update tracking files.
argument-hint: "[phase e.g. P4]"
disable-model-invocation: true
---

Review phase **$ARGUMENTS**.

1. Read the phase row and exit criteria in `docs/roadmap.md`, its tasks in `project-management/tasks.md`, and its must-have tests in `docs/testing.md` §3.
2. Confirm every task of the phase is `done`. List any that are not.
3. Verify each exit criterion with evidence: run the relevant commands (`make check`, `make e2e`, specific pytest paths), or point to files/tests that prove it. Mark each ✅ or ❌.
4. Check docs are in sync with the code for this phase: endpoints in `docs/api.md` vs `contracts/openapi.json`; tables in `docs/database.md` vs models/migrations; any "verify" items for this phase recorded in `progress.md`.
5. Run the `security-reviewer` subagent over the phase's diff (`git diff <previous phase tag>...HEAD`) for phases P2, P4, P6, P7, P8.
6. If everything passes: update the phase status in `progress.md`, add a `changelog.md` release section (`v0.<n>.0`), and suggest the git tag command. If not: list the gaps as new tasks (append to `tasks.md` with IDs like `T4.10`) and do not close the phase.
