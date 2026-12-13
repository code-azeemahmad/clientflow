#!/usr/bin/env bash
# SessionStart: print the "Current state" section of progress.md into Claude's context.
set -uo pipefail

progress="${CLAUDE_PROJECT_DIR:-.}/project-management/progress.md"
[[ -f "$progress" ]] || exit 0

echo "ClientFlow — current state (project-management/progress.md):"
awk '/^## Current state/ {on = 1; next} /^## / {on = 0} on' "$progress"
exit 0
