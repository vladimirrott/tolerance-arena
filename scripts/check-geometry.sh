#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# The tests that run the real OCCT kernel (marker "native"), under a hard timeout.
# Exit 0 only when pytest exits 0 and at least MIN_TESTS native tests ran.
# tests/agents is ignored: it needs the optional agent runtime and has its own gate, and a
# collection error from a missing optional package must not look like a red kernel suite.
# Lower MIN_TESTS only with a recorded reason: it is the guard against a silent drop in coverage.
MIN_TESTS=383
set -uo pipefail
export TOLERANCE_ARENA_GATE=1  # planted_benchmark.py refuses live mode inside a gate
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

PY=.venv/bin/python
[ -x "$PY" ] || { echo "!! $PY missing: run 'uv sync' first" >&2; exit 2; }

echo "== pytest -m native =="
out="$(timeout --kill-after=10 "${GEOMETRY_TIMEOUT_S:-900}" "$PY" -m pytest -m native --ignore=tests/agents -q -p no:cacheprovider 2>&1)"
rc=$?
printf '%s\n' "$out"
if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
    echo "!! native tests hit the hard timeout (exit $rc)" >&2
    exit 1
fi
[ "$rc" -eq 0 ] || { echo "!! pytest exited $rc" >&2; exit 1; }
passed="$(sed -n 's/^\([0-9][0-9]*\) passed.*/\1/p' <<<"$out" | tail -1)"
[ "${passed:-0}" -gt 0 ] || { echo "!! pytest selected 0 native tests: the run proves nothing" >&2; exit 1; }
[ "$passed" -ge "$MIN_TESTS" ] || { echo "!! only $passed native tests passed; the floor is $MIN_TESTS" >&2; exit 1; }
echo "OK check-geometry: ${passed} native tests passed"
