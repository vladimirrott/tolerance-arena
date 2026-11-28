#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# The tests that run the real OCCT kernel (marker "native"), under a hard timeout.
# Exit 0 only when pytest exits 0 and at least one native test ran.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

PY=.venv/bin/python
[ -x "$PY" ] || { echo "!! $PY missing: run 'uv sync' first" >&2; exit 2; }

echo "== pytest -m native =="
out="$(timeout --kill-after=10 "${GEOMETRY_TIMEOUT_S:-900}" "$PY" -m pytest -m native -q -p no:cacheprovider 2>&1)"
rc=$?
printf '%s\n' "$out"
if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
    echo "!! native tests hit the hard timeout (exit $rc)" >&2
    exit 1
fi
[ "$rc" -eq 0 ] || { echo "!! pytest exited $rc" >&2; exit 1; }
passed="$(sed -n 's/^\([0-9][0-9]*\) passed.*/\1/p' <<<"$out" | tail -1)"
[ "${passed:-0}" -gt 0 ] || { echo "!! pytest selected 0 native tests: the run proves nothing" >&2; exit 1; }
echo "OK check-geometry: ${passed} native tests passed"
