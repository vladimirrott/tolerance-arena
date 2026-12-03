#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Build the public demo (issue 17) into a temporary folder and check it: no request to another
# origin, every recorded data file present, the notice text and the 0.8 mm recording there.
# Run it by hand; no workflow calls it. A missing tool or missing data is a failure, never a skip.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
root="$PWD"

[ -x .venv/bin/python ] || { echo "!! .venv/bin/python missing: run 'uv sync' first" >&2; exit 2; }
command -v npm >/dev/null 2>&1 || { echo "!! npm is not installed" >&2; exit 2; }
[ -d web/node_modules ] || { echo "!! web/node_modules missing: run 'npm ci --prefix web'" >&2; exit 2; }
[ -d web/public-demo/recorded ] || { echo "!! web/public-demo/recorded is missing: the demo has no data" >&2; exit 1; }

tmp="$(mktemp -d "${TMPDIR:-/tmp}/check-demo.XXXXXX")" || exit 2
trap 'rm -rf "$tmp"' EXIT
case "$tmp" in
    "$root"/*) echo "!! the build folder $tmp is inside the repository: set TMPDIR elsewhere" >&2; exit 2 ;;
esac

echo "== npm run build:demo =="
(cd web && npm run build:demo -- --outDir "$tmp/demo" --emptyOutDir) || { echo "!! the demo build failed" >&2; exit 1; }

echo "== check_demo =="
out="$(.venv/bin/python scripts/check_demo.py --dist "$tmp/demo" 2>&1)"
rc=$?
printf '%s\n' "$out"
[ "$rc" -eq 0 ] || { echo "!! the demo check exited $rc" >&2; exit 1; }
files="$(sed -n 's/^OK check_demo: \([0-9][0-9]*\) files.*/\1/p' <<<"$out" | tail -n 1)"
[ "${files:-0}" -gt 0 ] || { echo "!! no file count in the check output: the run proves nothing" >&2; exit 1; }
echo "OK check-demo: ${files} files built, one origin, every data file present"
