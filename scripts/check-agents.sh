#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# The agent-runtime tests (tests/agents), which need the optional dependency group "agents".
# A missing runtime is a failure, never a skip: a gate that skips reads as green.
# Exit 0 only when the runtime imports, pytest exits 0 and at least one agents test ran.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1

PY=.venv/bin/python
[ -x "$PY" ] || { echo "!! $PY missing: run 'uv sync --group agents' first" >&2; exit 2; }
probe="$("$PY" -c 'import strands, strands_harness, openai, httpx2' 2>&1)"; rc=$?
if [ "$rc" -ne 0 ]; then
    printf '%s\n' "$probe" >&2
    echo "!! the agent runtime is not installed: run 'uv sync --group agents'" >&2
    exit 2
fi

echo "== pytest -m agents =="
out="$(timeout --kill-after=10 "${AGENTS_TIMEOUT_S:-600}" "$PY" -m pytest -m agents tests/agents -q -p no:cacheprovider 2>&1)"
rc=$?
printf '%s\n' "$out"
if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
    echo "!! agents tests hit the hard timeout (exit $rc)" >&2
    exit 1
fi
[ "$rc" -eq 0 ] || { echo "!! pytest exited $rc" >&2; exit 1; }
passed="$(sed -n 's/^\([0-9][0-9]*\) passed.*/\1/p' <<<"$out" | tail -1)"
[ "${passed:-0}" -gt 0 ] || { echo "!! pytest selected 0 agents tests: the run proves nothing" >&2; exit 1; }
echo "OK check-agents: ${passed} tests passed"
