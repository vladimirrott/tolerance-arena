#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# length: 11
# needs: node playwright chromium
# caption: page load cut
# caption: kernel start cut
# caption: driven by a Playwright script
#
# Clip 4, the gap map (issue 57). The real built viewer in web/dist, served by a real
# `arena serve` on a free loopback port with an empty run folder and a fixed PATH, driven by
# clips.cjs: the gap map of the whole measured box, then a click on the marked failing cell, which
# jumps the live scrubber to that pose and the engine measures it. build.sh runs this script in a
# clean working directory and passes RM_ROOT, RM_SHIM (a folder that holds arena), RM_BROWSER,
# RM_MASTER and RM_TEXT.
set -euo pipefail

: "${RM_ROOT:?}" "${RM_SHIM:?}" "${RM_BROWSER:?}" "${RM_MASTER:?}" "${RM_TEXT:?}"
if [ ! -f "$RM_ROOT/web/dist/index.html" ]; then
    echo "!! the viewer is not built: run 'npm ci --prefix web' and 'npm run build --prefix web'" >&2
    exit 1
fi

NODE_PATH="$(npm root -g 2> /dev/null || true)"
export NODE_PATH
port="$(node -e "const s = require('net').createServer(); s.listen(0, '127.0.0.1', () => { console.log(s.address().port); s.close(); })")"
mkdir -p runs
env -i PATH="$RM_SHIM:/usr/bin:/bin" HOME="$PWD" LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1 \
    arena serve --run-dir "$PWD/runs" --port "$port" --web-dir "$RM_ROOT/web/dist" > serve.log 2>&1 &
server=$!
stop_server() {
    kill "$server" 2> /dev/null || true
    wait "$server" 2> /dev/null || true
}
trap stop_server EXIT

for _ in $(seq 1 120); do
    if grep -q 'local API on' serve.log 2> /dev/null; then
        break
    fi
    if ! kill -0 "$server" 2> /dev/null; then
        echo "!! arena serve exited before it was ready; its output follows" >&2
        sed 's/^/   /' serve.log >&2
        exit 1
    fi
    sleep 0.5
done
grep -q 'local API on' serve.log || { echo "!! arena serve was not ready after 60 s" >&2; exit 1; }

RM_URL="http://127.0.0.1:$port/#evidence" node "$RM_ROOT/scripts/readme-media/clips.cjs" gap-map
