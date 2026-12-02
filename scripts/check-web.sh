#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Typecheck, build and test the static web viewer. Exit 0 only when all three
# pass and Vitest ran at least one test. The count is printed so a silent drop
# in coverage cannot read as success.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../web" || exit 2

echo "== npm run typecheck =="
npm run typecheck || { echo "!! web typecheck failed" >&2; exit 1; }

echo "== npm run build =="
npm run build || { echo "!! web build failed" >&2; exit 1; }

echo "== npm test =="
out="$(npm test 2>&1)"
rc=$?
printf '%s\n' "$out"
[ "$rc" -eq 0 ] || { echo "!! web tests exited $rc" >&2; exit 1; }
passed="$(sed -n 's/^[[:space:]]*Tests[[:space:]]\{1,\}\([0-9]\{1,\}\) passed.*/\1/p' <<<"$out" | tail -1)"
[ -n "${passed:-}" ] && [ "$passed" -gt 0 ] || {
    echo "!! vitest selected 0 tests: the run proves nothing" >&2
    exit 1
}
echo "OK check-web: ${passed} tests passed, typecheck and build clean"