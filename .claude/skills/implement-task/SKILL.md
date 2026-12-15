---
name: implement-task
description: Implement one ClientFlow task end to end (plan, code, tests, docs, tracking) by its ID from project-management/tasks.md.
argument-hint: "[task-id e.g. T3.5]"
disable-model-invocation: true
---

Implement task **$ARGUMENTS** for ClientFlow.

1. **Locate the task.** Find $ARGUMENTS in `project-management/tasks.md` and its steps in `docs/implementation-plan.md`. If the ID is missing, or an earlier task in the same phase is not `done`, stop and tell me.
2. **Load context.** Read `project-management/progress.md`, then only the docs mapped to this work in the table in `CLAUDE.md` §1. Inspect the existing code in the affected modules.
3. **Plan.** Mark the task `doing` in `tasks.md`. Write a short plan: files to create/change, tests to add (use the phase's must-have cases from `docs/testing.md`), docs to update, anything from the "verify" list to check. If the plan needs an architecture change, a new dependency, or contradicts a doc, stop and ask me.
4. **Implement** in small steps following `docs/coding-standards.md`. Use the `/add-endpoint` and `/db-migration` checklists when relevant.
5. **Test.** Write tests with the code. Run `make check` (and `make e2e` if the task's ✅ line mentions Playwright). Fix until green. Never weaken tests or rules to pass.
6. **Review.** Delegate to the `code-reviewer` subagent. If the task touches auth, sessions, tokens, tenancy/RLS, uploads, webhooks, AI prompts or infra, also delegate to `security-reviewer`; for migrations, `database-specialist`. Fix every *Must fix* / *Critical* / *High*.
7. **Sync docs.** API changed → `make openapi` + `docs/api.md`. Schema → `docs/database.md`. Behaviour/architecture → relevant doc. New dependency (approved) → `docs/tech-stack.md` + `docs/decisions.md`.
8. **Track.** In `tasks.md` set `done` + date. Add a session entry to `progress.md` (done, decisions, tests, next task) and update "Current state". Add a `changelog.md` line if user-visible.
9. **Finish** with: summary of changes, test results, follow-ups, and a Conventional Commit message without phase or task IDs. Do not commit unless I ask.
