#!/usr/bin/env bash
# Shared helpers for ClientFlow Claude Code hooks. Sourced, not executed.
# Hook input arrives as JSON on stdin; read it once with read_hook_input.

HOOK_INPUT=""

read_hook_input() {
  HOOK_INPUT="$(cat)"
}

readonly NO_JSON_PARSER=3
readonly BAD_HOOK_INPUT=4

# json_field <dotted.path> — prints the string at that path in HOOK_INPUT, or "".
# Uses jq when available, python3 otherwise.
# Returns NO_JSON_PARSER if neither exists, BAD_HOOK_INPUT if the input is not valid JSON.
json_field() {
  local path="$1"
  if command -v jq >/dev/null 2>&1; then
    printf '%s' "$HOOK_INPUT" | jq -r --arg p "$path" \
      'getpath($p | split(".")) // "" | if type == "string" then . else tostring end' \
      2>/dev/null || return "$BAD_HOOK_INPUT"
  elif command -v python3 >/dev/null 2>&1; then
    printf '%s' "$HOOK_INPUT" | python3 -I -c '
import json, sys
value = json.load(sys.stdin)
for key in sys.argv[1].split("."):
    value = value.get(key) if isinstance(value, dict) else None
print("" if value is None else value, end="")
' "$path" 2>/dev/null || return "$BAD_HOOK_INPUT"
  else
    return "$NO_JSON_PARSER"
  fi
}

# block <reason> — reject the tool call (exit 2 feeds stderr back to Claude).
block() {
  printf 'Blocked by ClientFlow hook: %s\n' "$1" >&2
  exit 2
}

# input_error <status> — guards fail closed, with a message that says why.
input_error() {
  if [[ "$1" == "$NO_JSON_PARSER" ]]; then
    block "jq or python3 is required to inspect tool input; install jq."
  fi
  block "could not parse the hook input JSON."
}
