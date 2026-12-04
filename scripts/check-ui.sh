#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Drive the fifteen user stories of docs/user-stories.md in a real browser against a real
# `arena serve` (the real CAD kernel, no stub, no model call). The script starts the server on a
# free loopback port with a temporary run folder, runs scripts/ui-stories/check.cjs, and stops the
# server by its pid. Exit 0 only when all fifteen stories ran and passed.
#
# Run it by hand; no workflow calls it. A missing tool, a missing build or a server that does not
# answer is a failure, never a skip.
#
#   scripts/check-ui.sh                       run all fifteen
#   UI_ONLY=S01,S05 scripts/check-ui.sh       run a subset (the exit status is then 3 on success)
#   UI_SHOTS=assets/media scripts/check-ui.sh also write the proof screenshots there
#   UI_RECORD=1 scripts/check-ui.sh           after a full run, write the result line of each story into
#                                             docs/user-stories.md (refused together with UI_ONLY)
#   ARENA_PYTHON=/path/to/python              the interpreter that has tolerance-arena installed
#   CHROMIUM_PATH=/path/to/chromium           a browser binary when the Playwright download differs
#
# Playwright is not a repository dependency: it is read from the global npm folder.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
root="$PWD"

if [ "${UI_RECORD:-0}" = "1" ] && [ -n "${UI_ONLY:-}" ]; then
    echo "!! UI_RECORD=1 needs a full run: a subset would mark the other stories 'not run'" >&2
    exit 2
fi

python="${ARENA_PYTHON:-$root/.venv/bin/python}"
[ -x "$python" ] || { echo "!! $python is missing: run 'uv sync' or set ARENA_PYTHON" >&2; exit 2; }
command -v node >/dev/null 2>&1 || { echo "!! node is not installed" >&2; exit 2; }
command -v npm >/dev/null 2>&1 || { echo "!! npm is not installed" >&2; exit 2; }
[ -f web/dist/index.html ] || { echo "!! web/dist is missing: run 'npm ci --prefix web && npm run build --prefix web'" >&2; exit 2; }
node_path="$(npm root -g 2>/dev/null)"
NODE_PATH="$node_path" node -e "require('playwright')" >/dev/null 2>&1 \
    || { echo "!! the node module 'playwright' is not installed globally: run 'npm install -g playwright'" >&2; exit 2; }

tmp="$(mktemp -d "${TMPDIR:-/tmp}/check-ui.XXXXXX")" || exit 2
case "$tmp" in
    "$root"/*) echo "!! the run folder $tmp is inside the repository: set TMPDIR elsewhere" >&2; exit 2 ;;
esac
server_pid=""
trap 'if [ -n "$server_pid" ] && kill -0 "$server_pid" 2>/dev/null; then kill "$server_pid" 2>/dev/null; wait "$server_pid" 2>/dev/null; fi; rm -rf "$tmp"' EXIT

port="$("$python" - <<'PY'
import socket

with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    print(probe.getsockname()[1])
PY
)" || { echo "!! no free loopback port" >&2; exit 2; }
[ -n "$port" ] || { echo "!! no free loopback port" >&2; exit 2; }

echo "== arena serve on 127.0.0.1:$port (real kernel, run folder $tmp/runs) =="
PYTHONPATH="$root/src" PYTHONDONTWRITEBYTECODE=1 \
    "$python" -m tolerance_arena.cli serve --port "$port" --run-dir "$tmp/runs" --web-dir "$root/web/dist" \
    >"$tmp/server.log" 2>&1 &
server_pid=$!

ready=0
for _ in $(seq 1 100); do
    kill -0 "$server_pid" 2>/dev/null || break
    if curl -fsS "http://127.0.0.1:$port/api/v1/mechanisms" >/dev/null 2>&1; then ready=1; break; fi
    sleep 0.3
done
if [ "$ready" -ne 1 ]; then
    echo "!! the server did not answer on port $port; its log follows" >&2
    cat "$tmp/server.log" >&2
    exit 1
fi

results="${UI_RESULTS:-$tmp/results.jsonl}"
echo "== the stories =="
UI_URL="http://127.0.0.1:$port/" UI_RESULTS="$results" NODE_PATH="$node_path" \
    node scripts/ui-stories/check.cjs
rc=$?
if [ "$rc" -eq 0 ]; then
    lines="$(wc -l <"$results")"
    [ "$lines" -eq 15 ] || { echo "!! the result file holds $lines stories, not 15" >&2; exit 1; }
    echo "OK check-ui: 15 of 15 stories passed against the real kernel"
fi
if [ "${UI_RECORD:-0}" = "1" ]; then
    [ -s "$results" ] || { echo "!! UI_RECORD=1 but the run wrote no results file" >&2; exit 1; }
    PYTHONDONTWRITEBYTECODE=1 "$python" scripts/ui-stories/record_results.py docs/user-stories.md "$results" \
        || exit 1
fi
exit "$rc"
