#!/usr/bin/env bash
# Table-driven checks for the ClientFlow Claude Code hooks.
# Run: bash .claude/hooks/tests/test_hooks.sh   (exit 0 = all pass)
set -uo pipefail

hooks="$(cd "$(dirname "$0")/.." && pwd)"
failures=0

json_str() { python3 -I -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"; }

expect() { # expect <hook> <field> <value> <expected-exit> <label>
  local hook="$1" field="$2" value="$3" want="$4" label="$5" got
  printf '{"tool_input":{"%s":%s}}' "$field" "$(json_str "$value")" \
    | "$hooks/$hook" >/dev/null 2>&1
  got=$?
  if [[ "$got" == "$want" ]]; then
    printf 'ok    %-17s %s\n' "$hook" "$label"
  else
    printf 'FAIL  %-17s %s (want exit %s, got %s)\n' "$hook" "$label" "$want" "$got"
    failures=$((failures + 1))
  fi
}

P=protect-files.sh
expect $P file_path "/repo/apps/api/.env"                     2 ".env blocked"
expect $P file_path "/repo/apps/web/.env.local"               2 ".env.local blocked"
expect $P file_path "/repo/apps/api/.env.example"             0 ".env.example allowed"
expect $P file_path "/repo/infra/certs/origin.pem"            2 "*.pem blocked"
expect $P file_path "/repo/secrets/deploy.key"                2 "*.key blocked"
expect $P file_path "/repo/contracts/openapi.json"            2 "openapi.json blocked"
expect $P file_path "/repo/apps/web/src/lib/api/generated.ts" 2 "generated.ts blocked"
expect $P file_path "/repo/apps/api/app/main.py"              0 "source file allowed"
expect $P file_path "/repo/apps/web/src/lib/environment.ts"   0 "env-like name allowed"

G=guard-bash.sh
expect $G command "git push --force origin main"              2 "push --force blocked"
expect $G command "git push -f origin main"                   2 "push -f blocked"
expect $G command "git push --force-with-lease"               2 "push --force-with-lease blocked"
expect $G command "git push -u origin feat/t0-1"              0 "normal push allowed"
expect $G command "git reset --hard HEAD~1"                   2 "reset --hard blocked"
expect $G command "git reset --soft HEAD~1"                   0 "reset --soft allowed"
expect $G command "docker compose -f infra/compose/compose.prod.yml up -d" 2 "prod compose blocked"
expect $G command "docker compose -f infra/compose/compose.dev.yml up"     0 "dev compose allowed"
expect $G command "cat apps/api/.env"                         2 "cat path/.env blocked"
expect $G command "cat .env"                                  2 "cat .env blocked"
expect $G command "ls -la && head -n 5 .env.local"            2 "chained head .env.local blocked"
expect $G command "cat .envrc.sample"                         0 "non-.env file allowed"
expect $G command "grep SECRET .env.production"               2 "grep .env.production blocked"
expect $G command "source .env && make dev"                   2 "source .env blocked"
expect $G command "python app.py < .env"                      2 "redirect from .env blocked"
expect $G command "cat apps/api/.env.example"                 0 "cat .env.example allowed"
expect $G command "cp apps/api/.env.example apps/api/.env"    0 "README setup cp allowed"
expect $G command "git status"                                0 "git status allowed"
expect $G command "make check"                                0 "make check allowed"

# Bypasses found in review (T0.1)
expect $G command "git push origin +main"                     2 "push +refspec blocked"
expect $G command "git push -uf origin x"                     2 "push bundled -uf blocked"
expect $G command "git -C . push -f"                          2 "git -C push -f blocked"
expect $G command "git -c x=y reset --hard"                   2 "git -c reset --hard blocked"
expect $G command "git clean -fdx"                            2 "git clean -x blocked"
expect $G command "git clean -fd"                             0 "git clean without -x allowed"
expect $G command "COMPOSE_FILE=infra/compose/compose.prod.yml docker compose up" 2 "prod via COMPOSE_FILE blocked"
expect $G command "docker compose -f infra/compose/compose.dev.yml config" 2 "compose config blocked"
expect $G command "docker compose -f infra/compose/compose.dev.yml ps"     0 "compose ps allowed"
expect $G command ". ./.env"                                  2 "dot-source .env blocked"
expect $G command "set -a; . apps/api/.env"                   2 "chained dot-source blocked"
expect $G command "cat .env*"                                 2 "glob .env* blocked"
expect $G command "while read l; do echo; done < .env.local"  2 "loop redirect .env.local blocked"
expect $G command "cp .env /tmp/x"                            2 "cp .env out blocked"
expect $G command "dd if=.env of=/tmp/x"                      2 "dd if=.env blocked"
expect $G command "cut -d= -f1 apps/api/.env"                 2 "cut .env blocked"

# False positives found in review (T0.1)
expect $G command 'grep -rn "git reset --hard" docs'          0 "grep for reset text allowed"
expect $G command 'rg "git push --force" CLAUDE.md'           0 "rg for push text allowed"
expect $G command "git push origin main && ls -f"             0 "push then ls -f allowed"
expect $G command 'rg ".env" docs'                            0 "rg pattern .env allowed"
expect $G command "grep -n compose.prod.yml docs/deployment.md" 0 "grep prod compose name allowed"
expect $P file_path "/repo/./contracts/../contracts/openapi.json" 2 "normalised openapi.json blocked"
expect $P file_path "/repo/apps/api/.envrc"                   2 ".envrc blocked"
expect $P file_path "/repo/infra/credentials.json"            2 "credentials.json blocked"

out="$(printf 'not json' | "$hooks/guard-bash.sh" 2>&1 >/dev/null)"; rc=$?
if [[ "$rc" == 2 && "$out" == *"could not parse"* ]]; then
  echo "ok    guard-bash.sh     bad JSON fails closed with clear message"
else
  echo "FAIL  guard-bash.sh     bad JSON (rc=$rc, msg=$out)"
  failures=$((failures + 1))
fi

out="$(CLAUDE_PROJECT_DIR="$hooks/../.." "$hooks/session-context.sh" </dev/null)"
if [[ "$out" == *"**Phase:**"* ]]; then
  echo "ok    session-context   prints Current state"
else
  echo "FAIL  session-context   did not print Current state"
  failures=$((failures + 1))
fi

if echo '{"tool_input":{"file_path":"/nonexistent/x.py"}}' | "$hooks/format-file.sh"; then
  echo "ok    format-file.sh    never blocks"
else
  echo "FAIL  format-file.sh    returned non-zero"
  failures=$((failures + 1))
fi

echo
if (( failures )); then
  echo "$failures failure(s)"
  exit 1
fi
echo "all hook checks passed"
