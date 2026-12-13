#!/usr/bin/env bash
# CI mirror of the pre-commit file guards (hooks can be skipped with --no-verify; this cannot).
# Fails if the tree (or, given a base ref, any commit since it) contains:
#   .env files other than .env.example, keys (pem/key/p12/pfx), private eval documents,
#   files over 500 KB, or merge-conflict markers.
# Usage: infra/scripts/check_forbidden_files.sh [BASE_REF]   (run from the repo root)
set -euo pipefail

readonly MAX_BYTES=$((500 * 1024))
readonly FORBIDDEN_RE='(^|/)\.env(\..+)?$|\.(pem|key|p12|pfx)$|^apps/api/evals/dataset/private/'
readonly ALLOWED_RE='(^|/)\.env\.example$'
base_ref="${1:-}"
failed=0

forbidden() { grep -E "$FORBIDDEN_RE" | grep -Ev "$ALLOWED_RE" || true; }

report() { # title, newline-separated paths
  if [[ -n "$2" ]]; then
    printf '::error::%s\n%s\n' "$1" "$2"
    failed=1
  fi
}

report "Forbidden files tracked (secrets/keys/private data):" "$(git ls-files | forbidden)"

if [[ -n "$base_ref" ]]; then
  # A file added and deleted again within the PR is gone from the tree but stays in history.
  added="$(git log --diff-filter=A --name-only --format= "${base_ref}..HEAD" | sort -u)"
  report "Forbidden files added in commits since ${base_ref}:" "$(forbidden <<<"$added")"
fi

# Tracked-but-deleted working-tree files have nothing to measure: skip them.
large="$({ git ls-files -z | xargs -0 stat -c '%s %n' -- 2>/dev/null || true; } \
  | awk -v max="$MAX_BYTES" '$1 > max { $1 = ""; sub(/^ /, ""); print }')"
report "Files over $((MAX_BYTES / 1024)) KB (stray documents/exports?):" "$large"

markers="$(git grep -nE '^(<<<<<<< |>>>>>>> |=======$)' -- ':!*.md' || true)"
report "Merge-conflict markers:" "$markers"

if [[ "$failed" -eq 0 ]]; then
  echo "No forbidden, oversized or conflicted files."
fi
exit "$failed"
