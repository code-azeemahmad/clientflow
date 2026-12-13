#!/usr/bin/env bash
# PostToolUse (Edit|Write): format the edited file when the formatter is installed.
# Never blocks: always exits 0.
set -uo pipefail
source "$(dirname "$0")/lib.sh" || exit 0

read_hook_input
file_path="$(json_field tool_input.file_path 2>/dev/null)" || exit 0
[[ -n "$file_path" && -f "$file_path" ]] || exit 0

root="${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel 2>/dev/null || pwd)}"
file_path="$(realpath -- "$file_path")" || exit 0

case "$file_path" in
  *.py)
    if [[ "$file_path" == "$root/apps/api/"* && -f "$root/apps/api/pyproject.toml" ]] && command -v uv >/dev/null 2>&1; then
      uv run --directory "$root/apps/api" ruff format --quiet -- "$file_path" >/dev/null 2>&1 || true
    fi
    ;;
  *.ts | *.tsx | *.js | *.mjs | *.cjs | *.css | *.json | *.md | *.yml | *.yaml)
    prettier="$root/apps/web/node_modules/.bin/prettier"
    if [[ "$file_path" == "$root/apps/web/"* && -x "$prettier" ]]; then
      "$prettier" --write --log-level silent -- "$file_path" >/dev/null 2>&1 || true
    fi
    ;;
esac

exit 0
