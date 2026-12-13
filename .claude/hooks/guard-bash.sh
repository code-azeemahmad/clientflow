#!/usr/bin/env bash
# PreToolUse (Bash): block destructive git, production compose, and reading .env files.
# Best-effort defence in depth; the deny list in .claude/settings.json is the primary control.
# The command is split into segments on ; && || | and newlines, and each segment is checked
# by its leading command, so text inside grep patterns or echo strings does not trigger it.
set -uo pipefail
source "$(dirname "$0")/lib.sh" || { echo "Blocked: .claude/hooks/lib.sh missing" >&2; exit 2; }

read_hook_input
cmd="$(json_field tool_input.command)" || input_error $?
[[ -z "$cmd" ]] && exit 0

# git, optionally followed by global options (-C <dir>, -c <k=v>, --no-pager, --git-dir=…).
GIT_PREFIX='^git([[:space:]]+(-[Cc][[:space:]]+[^[:space:]]+|--?[A-Za-z-]+(=[^[:space:]]+)?))*[[:space:]]+'

# Strip surrounding quotes from a token.
unquote() {
  local t="${1#[\"\']}"
  printf '%s' "${t%[\"\']}"
}

# True if the token names a .env file other than .env.example.
is_env_file() {
  local name
  name="$(basename -- "$(unquote "$1")")"
  [[ "$name" == ".env.example" ]] && return 1
  [[ "$name" == ".env" || "$name" == .env.* || "$name" == .env[*?[]* ]]
}

check_env_read() {
  local -a words
  read -ra words <<<"$1"
  local prog="${words[0]:-}" i start=1 end=${#words[@]} skipped_pattern=0
  local token

  # Input redirection from a .env file, whatever the command.
  for ((i = 0; i < ${#words[@]}; i++)); do
    token="${words[i]}"
    if [[ "$token" == "<" ]] && ((i + 1 < ${#words[@]})) && is_env_file "${words[i + 1]}"; then
      block "reading .env files is not allowed; use .env.example."
    fi
    if [[ "$token" == "<"?* ]] && is_env_file "${token#<}"; then
      block "reading .env files is not allowed; use .env.example."
    fi
    if [[ "$token" == if=* ]] && is_env_file "${token#if=}"; then # dd if=.env
      block "reading .env files is not allowed; use .env.example."
    fi
  done

  case "$prog" in
    cat | less | more | head | tail | tac | bat | nl | cut | sort | diff | xxd | od | strings | \
      base64 | cmp | jq | vi | vim | nano | source | . | grep | egrep | rg | awk | sed) ;;
    cp | mv | scp | rsync) end=$((end - 1)) ;; # the destination may be .env (e.g. setup from .env.example)
    *) return 0 ;;
  esac

  for ((i = start; i < end; i++)); do
    token="${words[i]}"
    [[ "$token" == -* ]] && continue
    case "$prog" in
      grep | egrep | rg | awk | sed)
        if ((!skipped_pattern)); then # first operand is the pattern/program, not a file
          skipped_pattern=1
          continue
        fi
        ;;
    esac
    if is_env_file "$token"; then
      block "reading .env files is not allowed; use .env.example."
    fi
  done
}

check_segment() {
  local seg="$1"
  # Trim leading whitespace and subshell/group openers.
  seg="${seg#"${seg%%[![:space:]({]*}"}"
  [[ -z "$seg" ]] && return 0

  if [[ "$seg" =~ ${GIT_PREFIX}push([[:space:]]|$) ]]; then
    if [[ "$seg" =~ [[:space:]](--force([-=][^[:space:]]*)?|-[A-Za-z]*f[A-Za-z]*)([[:space:]]|$) ]] \
      || [[ "$seg" =~ [[:space:]]\+[^[:space:]]+ ]]; then
      block "force push is not allowed."
    fi
  fi

  if [[ "$seg" =~ ${GIT_PREFIX}reset([[:space:]]|$) && "$seg" =~ [[:space:]]--hard([[:space:]]|$) ]]; then
    block "git reset --hard is not allowed."
  fi

  if [[ "$seg" == *compose.prod* && ("$seg" == *docker* || "$seg" == *COMPOSE_FILE*) ]]; then
    block "production compose must not be run from Claude Code; ask the user."
  fi

  # `compose config` prints every variable after .env substitution.
  if [[ "$seg" =~ (docker[[:space:]]+compose|docker-compose)[^\;\|\&]*[[:space:]]config([[:space:]]|$) ]]; then
    block "'docker compose config' prints resolved secrets; inspect the compose file instead."
  fi

  # git clean -x/-X deletes ignored files, including local .env files.
  if [[ "$seg" =~ ${GIT_PREFIX}clean([[:space:]]|$) && "$seg" =~ [[:space:]]-[A-Za-z]*[xX] ]]; then
    block "git clean -x would delete ignored local files such as .env."
  fi

  check_env_read "$seg"
}

segments="$cmd"
for sep in '&&' '||' ';' '|'; do
  segments="${segments//"$sep"/$'\n'}"
done

while IFS= read -r segment; do
  check_segment "$segment"
done <<<"$segments"

exit 0
