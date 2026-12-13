#!/usr/bin/env bash
# PreToolUse (Edit|Write): block edits to secrets and generated files.
set -uo pipefail
source "$(dirname "$0")/lib.sh" || { echo "Blocked: .claude/hooks/lib.sh missing" >&2; exit 2; }

read_hook_input
file_path="$(json_field tool_input.file_path)" || input_error $?
[[ -z "$file_path" ]] && exit 0

# Normalise ./, ../ and symlinks so path tricks don't slip past the checks below.
resolved="$(cd "${CLAUDE_PROJECT_DIR:-.}" && realpath -m -- "$file_path")"
name="$(basename -- "$resolved")"

case "$name" in
  .env.example) ;;
  .env | .env.* | .envrc) block "$file_path is a secrets file; document variables in .env.example instead." ;;
  *.pem | *.key | *.p12 | *.pfx | id_rsa* | id_ed25519* | credentials.json | service-account*.json)
    block "$file_path looks like a key, certificate or credentials file." ;;
esac

case "$resolved" in
  */contracts/openapi.json | */apps/web/src/lib/api/generated.ts)
    block "$file_path is generated; change the backend and run 'make openapi'." ;;
esac

exit 0
