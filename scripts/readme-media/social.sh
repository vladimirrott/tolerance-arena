#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Regenerate assets/social-preview.png (1280 by 640) and assets/devpost-thumbnail.png (1500 by 1000)
# from one frame of the viewer capture of the hero clip: the demo page built from the current tree,
# drawn by hero-frames.cjs at the final tour time (the failing pose inside the clearance shell).
#
#   bash scripts/readme-media/social.sh [--tour-ms MS] [--out DIR]
#
# --tour-ms  the tour time of the frame (default 12000, the last frame of the tour)
# --out      where the two images go (default assets/)
#
# Needs node, the playwright module (global npm folder) and a Chromium browser, none of them a
# repository dependency. It makes no network call: the page is served from a loopback port.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
ROOT="$PWD"
tour_ms=12000
out=assets
while [ $# -gt 0 ]; do
    case "$1" in
        --tour-ms)
            [ $# -ge 2 ] || { echo "!! --tour-ms needs a number" >&2; exit 2; }
            tour_ms="$2"
            shift
            ;;
        --out)
            [ $# -ge 2 ] || { echo "!! --out needs a folder" >&2; exit 2; }
            out="$2"
            shift
            ;;
        *)
            echo "!! unknown argument: $1" >&2
            exit 2
            ;;
    esac
    shift
done
[[ "$tour_ms" =~ ^[0-9]+$ ]] && [ "$tour_ms" -le 12000 ] || { echo "!! --tour-ms must be a whole number up to 12000" >&2; exit 2; }

browser=""
for candidate in "${CHROMIUM_PATH:-}" google-chrome chromium chromium-browser chrome; do
    [ -n "$candidate" ] || continue
    if browser="$(command -v "$candidate")"; then break; fi
    browser=""
done
[ -n "$browser" ] || { echo "!! missing tool: a Chromium browser" >&2; exit 3; }
command -v node > /dev/null || { echo "!! missing tool: node" >&2; exit 3; }
NODE_PATH="$(npm root -g 2> /dev/null || true)"
export NODE_PATH
node -e "require('playwright')" 2> /dev/null || { echo "!! missing tool: playwright" >&2; exit 3; }

work="$ROOT/runs/readme-media/social"
rm -rf "$work"
mkdir -p "$work" "$out"
(cd web && npx --no-install vite build --config vite.demo.config.ts --outDir "$work/demo" --emptyOutDir > "$work/vite.log" 2>&1) \
    || { sed 's/^/   /' "$work/vite.log" >&2; echo "!! the demo build failed" >&2; exit 1; }

capture() {
    local size="$1" name="$2"
    CHROMIUM_PATH="$browser" node scripts/readme-media/hero-frames.cjs --dist "$work/demo" \
        --only-tour-ms "$tour_ms" --size "$size" --out "$work/$name" > "$work/$name.log" 2>&1 \
        || { sed 's/^/   /' "$work/$name.log" >&2; echo "!! the frame recorder failed for $name" >&2; exit 1; }
    mv -f "$work/$name/viewer.png" "$out/$name.png"
    echo "wrote $out/$name.png ($size)"
}
capture 1280x640 social-preview
capture 1500x1000 devpost-thumbnail
rm -rf "$work"
