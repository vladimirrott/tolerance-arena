#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# length: 12
# needs: node playwright chromium
# caption: playback of a recorded run
# caption: no model call
# caption: page load cut
# caption: driven by a Playwright script
#
# Clip 6, prose to fixture (issue 57). One description in words, the quantities a model read from
# it with the phrase it quoted for each, and the value measured on the fixture the run built from
# them. All of it comes from the committed record of one live run,
# assets/recorded/fixture-2026-12-03-live-completed.json, written by scripts/fixture_live_run.py.
# clips.cjs shows the rows of that record one by one. No model, no network and no CAD call runs
# while the clip is recorded: it plays back a recording of a live run of 2026-12-03. build.sh passes
# RM_ROOT, RM_BROWSER, RM_MASTER and RM_TEXT.
set -euo pipefail

: "${RM_ROOT:?}" "${RM_BROWSER:?}" "${RM_MASTER:?}" "${RM_TEXT:?}"
NODE_PATH="$(npm root -g 2> /dev/null || true)"
export NODE_PATH
node "$RM_ROOT/scripts/readme-media/clips.cjs" prose
