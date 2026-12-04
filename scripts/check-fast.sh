#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Lint, format check, and every test that needs neither the native kernel, the agent runtime nor
# the network (the install tests have their own script, scripts/check-install.sh).
# Exit 0 only when ruff is clean, pytest exits 0, and at least MIN_TESTS tests ran.
# Lower MIN_TESTS only with a recorded reason: it is the guard against a silent drop in coverage.
MIN_TESTS=5015
set -uo pipefail
export TOLERANCE_ARENA_GATE=1  # planted_benchmark.py refuses live mode inside a gate
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

PY=.venv/bin/python
RUFF=.venv/bin/ruff
for tool in "$PY" "$RUFF"; do
    [ -x "$tool" ] || { echo "!! $tool missing: run 'uv sync' first" >&2; exit 2; }
done

echo "== ruff check =="
"$RUFF" check . || { echo "!! ruff check failed" >&2; exit 1; }
echo "== ruff format --check =="
"$RUFF" format --check . || { echo "!! ruff format check failed" >&2; exit 1; }
echo "== mypy --strict (src) =="
[ -x .venv/bin/mypy ] || { echo "!! .venv/bin/mypy missing: run uv sync --locked" >&2; exit 1; }
.venv/bin/mypy || { echo "!! mypy failed" >&2; exit 1; }

# tests/agents needs the optional Strands runtime and has its own gate (check-agents.sh), so it is
# ignored here: a collection error from a missing optional package must not look like a red suite.
echo "== pytest -m 'not native and not agents and not install' =="
out="$(timeout --kill-after=10 "${FAST_TIMEOUT_S:-600}" "$PY" -m pytest -m 'not native and not agents and not install' --ignore=tests/agents -q -p no:cacheprovider 2>&1)"
rc=$?
printf '%s\n' "$out"
[ "$rc" -eq 0 ] || { echo "!! pytest exited $rc" >&2; exit 1; }
passed="$(sed -n 's/^\([0-9][0-9]*\) passed.*/\1/p' <<<"$out" | tail -1)"
[ "${passed:-0}" -gt 0 ] || { echo "!! pytest selected 0 tests: the run proves nothing" >&2; exit 1; }
[ "$passed" -ge "$MIN_TESTS" ] || { echo "!! only $passed tests passed; the floor is $MIN_TESTS" >&2; exit 1; }
echo "OK check-fast: ${passed} tests passed, no native query issued"
