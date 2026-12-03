#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# length: 13.5
# needs: node playwright chromium
# caption: playback of a recorded run
# caption: no model call
# caption: page load cut
#
# Clip 5, the analyst (issue 57). The coverage map of one recorded analyst run: the committed
# assets/coverage-...-dark.svg, drawn by scripts/make_coverage_plot.py from the committed record
# assets/recorded/analyst-2026-12-02-none-failure-found-14-poses.json. clips.cjs shows the points
# of that map in the order the run requested them and reads each row from the record. No model, no
# network and no CAD call runs while the clip is recorded: it plays back a recording of a live run
# of 2026-12-02. build.sh passes RM_ROOT, RM_BROWSER, RM_MASTER and RM_TEXT.
set -euo pipefail

: "${RM_ROOT:?}" "${RM_BROWSER:?}" "${RM_MASTER:?}" "${RM_TEXT:?}"
NODE_PATH="$(npm root -g 2> /dev/null || true)"
export NODE_PATH
node "$RM_ROOT/scripts/readme-media/clips.cjs" analyst
