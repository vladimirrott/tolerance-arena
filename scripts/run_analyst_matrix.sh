#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Run the smoke run and the 12 registered analyst evaluation cells (issue 35).
#
# The protocol in docs/analyst-evaluation-protocol.md fixes the order: the smoke run on the full
# box first, then v0 to v3 on the full and off-lattice boxes at low effort, then v3 on both boxes
# at none and medium effort. Each cell gets its own folder under runs/eval/. The runner exports
# the rung with git archive, so the tags eval-v0 to eval-v3 must exist in this checkout.
#
# GROQ_API_KEY is read from the environment by the child runner and never appears in argv or in
# this script's output. A missing key stops before any call. A cell that cannot reach ten scored
# runs within the protocol's three replacements stops the matrix before the next cell.
#
#   GROQ_API_KEY=... bash scripts/run_analyst_matrix.sh
#
# The matrix spends real provider quota. Do not run it without the owner's authorization.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2

PY=.venv/bin/python
RUNS=10
OUT_ROOT="$PWD/runs/eval"

if [ -z "${GROQ_API_KEY:-}" ]; then
    echo "!! GROQ_API_KEY is not set: no live call was made. Export it in the server environment." >&2
    exit 2
fi
if [ ! -x "$PY" ]; then
    echo "!! $PY missing: run 'uv sync --group agents' first" >&2
    exit 2
fi
mkdir -p "$OUT_ROOT" || { echo "!! cannot create $OUT_ROOT" >&2; exit 2; }

run_one() {
    local label=$1 rung=$2 box=$3 effort=$4 runs=$5 out=$6
    echo "== $label: rung=$rung box=$box effort=$effort runs=$runs =="
    "$PY" scripts/analyst_eval.py \
        --rung "$rung" \
        --box "$box" \
        --effort "$effort" \
        --runs "$runs" \
        --out-dir "$out"
}

smoke_out="$OUT_ROOT/smoke-v3-full-low"
run_one "smoke" eval-v3 full low 1 "$smoke_out"
rc=$?
if [ "$rc" -ne 0 ]; then
    echo "!! smoke run failed (exit $rc): no matrix cell ran" >&2
    exit "$rc"
fi

run_cell() {
    local number=$1 rung=$2 box=$3 effort=$4
    local name out rc
    name=$(printf 'cell-%02d-%s-%s-%s' "$number" "${rung#eval-}" "$box" "$effort")
    out="$OUT_ROOT/$name"
    echo "== cell $number/12: rung=$rung box=$box effort=$effort runs=$RUNS =="
    "$PY" scripts/analyst_eval.py \
        --rung "$rung" \
        --box "$box" \
        --effort "$effort" \
        --runs "$RUNS" \
        --out-dir "$out"
    rc=$?
    if [ "$rc" -ne 0 ]; then
        echo "!! cell $number/12 ($rung $box $effort) stopped: analyst_eval.py exited $rc" >&2
        if [ "$rc" -eq 1 ]; then
            echo "!! the cell did not reach $RUNS scored runs within 3 replacements; the matrix stops before the next cell" >&2
        else
            echo "!! the runner failed; the matrix stops before the next cell" >&2
        fi
        return "$rc"
    fi
    return 0
}

cell=0
for rung in eval-v0 eval-v1 eval-v2 eval-v3; do
    for box in full off-lattice; do
        cell=$((cell + 1))
        run_cell "$cell" "$rung" "$box" low
        rc=$?
        if [ "$rc" -ne 0 ]; then
            exit "$rc"
        fi
    done
done
for effort in none medium; do
    for box in full off-lattice; do
        cell=$((cell + 1))
        run_cell "$cell" eval-v3 "$box" "$effort"
        rc=$?
        if [ "$rc" -ne 0 ]; then
            exit "$rc"
        fi
    done
done
echo "OK: smoke run and 12 cells completed under $OUT_ROOT"