#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# The tests marked "agents" (all of tests/agents and any other file that needs the runtime), which need
# the optional dependency group "agents".
# A missing runtime is a failure, never a skip: a gate that skips reads as green.
# Exit 0 only when the runtime imports, pytest exits 0, at least MIN_TESTS agents tests ran, and every
# collected test belongs to exactly one gate (fast, geometry, agents or install; the install tests
# run only through scripts/check-install.sh, which the pre-push hook leaves out).
# Lower MIN_TESTS only with a recorded reason: it is the guard against a silent drop in coverage.
MIN_TESTS=539
set -uo pipefail
export TOLERANCE_ARENA_GATE=1  # planted_benchmark.py refuses live mode inside a gate
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

PY=.venv/bin/python
[ -x "$PY" ] || { echo "!! $PY missing: run 'uv sync --group agents' first" >&2; exit 2; }
probe="$("$PY" -c 'import strands, openai, httpx2' 2>&1)"; rc=$?
if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$probe" >&2
    echo "!! the agent runtime is not installed: run 'uv sync --group agents'" >&2
    exit 2
fi

echo "== pytest -m agents =="
out="$(timeout --kill-after=10 "${AGENTS_TIMEOUT_S:-600}" "$PY" -m pytest -m agents -q -p no:cacheprovider 2>&1)"
rc=$?
printf '%s\n' "$out"
if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
    echo "!! agents tests hit the hard timeout (exit $rc)" >&2
    exit 1
fi
[ "$rc" -eq 0 ] || { echo "!! pytest exited $rc" >&2; exit 1; }
passed="$(sed -n 's/^\([0-9][0-9]*\) passed.*/\1/p' <<<"$out" | tail -1)"
[ "${passed:-0}" -gt 0 ] || { echo "!! pytest selected 0 agents tests: the run proves nothing" >&2; exit 1; }
[ "$passed" -ge "$MIN_TESTS" ] || { echo "!! only $passed agents tests passed; the floor is $MIN_TESTS" >&2; exit 1; }

# A test that no gate selects can be red and nobody learns it. Count what each gate selects and
# compare the sum with everything pytest collects (this needs the runtime, which is why it lives here).
collected() {
    local line
    line="$("$PY" -m pytest --collect-only -q -p no:cacheprovider "$@" 2>&1 | /usr/bin/grep -E 'tests? collected' | tail -1)"
    line="${line%% *}"
    printf '%s' "${line%%/*}"
}
all="$(collected)"
fast="$(collected -m 'not native and not agents and not install' --ignore=tests/agents)"
native="$(collected -m native --ignore=tests/agents)"
agents="$(collected -m agents)"
install="$(collected -m install)"
if [ -z "$all" ] || [ -z "$fast" ] || [ -z "$native" ] || [ -z "$agents" ] || [ -z "$install" ]; then
    echo "!! could not count the collected tests (all='$all' fast='$fast' native='$native' agents='$agents' install='$install')" >&2
    exit 1
fi
if [ $((fast + native + agents + install)) -ne "$all" ]; then
    echo "!! $all tests are collected but the gates select $((fast + native + agents + install)) (fast $fast, geometry $native, agents $agents, install $install): a test belongs to no gate" >&2
    exit 1
fi
echo "OK check-agents: ${passed} tests passed; all ${all} collected tests belong to a gate"
