#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# length: 19.907
# colors: 192
# fps: 15
# width: 960
# max-bytes: 9000000
# mp4-max-bytes: 6000000
# needs: node playwright chromium vhs ttyd
# caption: waiting cut
# caption: frame by frame
# caption: real runs
#
# The hero clip: the terminal and the 3D viewer side by side in one 1600 by 720 master. The left
# side is a real shell (vhs) that types the arena commands of hero.timeline.json against a clean
# working directory; the right side is the built demo page, which hero-frames.cjs draws frame by
# frame from its recorded data. One shared timeline, hero.timeline.json, makes the tape and the
# frame schedule, so each printed result moves the viewer to the matching pose (hero_timeline.py).
# build.sh runs this script in a clean working directory and passes RM_NAME, RM_MASTER (the mp4 it
# must write), RM_TEXT (the terminal text), RM_ROOT, RM_SHIM and RM_BROWSER. It makes the GIF, the
# poster and the MP4 from the master. HERO_KEEP_FRAMES=DIR keeps the viewer frames in DIR.
set -euo pipefail

: "${RM_ROOT:?}" "${RM_SHIM:?}" "${RM_BROWSER:?}" "${RM_MASTER:?}" "${RM_TEXT:?}"
SRC="$RM_ROOT/scripts/readme-media"
TIMELINE="$SRC/hero.timeline.json"
PY="$RM_ROOT/.venv/bin/python"
WORK="$PWD"
NODE_PATH="$(npm root -g 2> /dev/null || true)"
export NODE_PATH

fail() {
    echo "!! $*" >&2
    exit 1
}

fps="$("$PY" - "$TIMELINE" << 'PYEOF'
import json, sys
print(json.load(open(sys.argv[1]))["fps"])
PYEOF
)"
"$PY" "$SRC/hero_timeline.py" tape "$TIMELINE" > hero.tape || fail "the timeline is not valid"
length="$("$PY" "$SRC/hero_timeline.py" length "$TIMELINE")"
declared="$(sed -n 's/^# length: *//p' "$SRC/hero.record.sh" | head -1)"
awk -v a="$length" -v b="$declared" 'BEGIN { d = a - b; exit !(d < 0.05 && d > -0.05) }' \
    || fail "the timeline adds up to $length s but hero.record.sh declares '# length: $declared'"

# --- the terminal: vhs in a shell with a fixed PATH and the prompt "$ " ------------------------
mkdir -p bin term
ln -s "$(command -v ttyd)" bin/ttyd
ln -s "$RM_BROWSER" "bin/$(basename "$RM_BROWSER")"
ln -s "$RM_SHIM/arena" bin/arena
VHS="$(command -v vhs)"
mkdir -p term/run
(cd term/run && env -i PATH="$WORK/bin:/usr/bin:/bin" HOME="$WORK/term" TERM=xterm-256color LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 "$WORK/bin/arena" fixture rotating-pin --output . > /dev/null 2>&1) \
    || fail "arena fixture rotating-pin failed"
cp hero.tape term/run/hero.tape
(cd term/run && env -i PATH="$WORK/bin:/usr/bin:/bin" HOME="$WORK/term" TERM=xterm-256color LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 PROMPT_COMMAND='PS1="$ "' \
    timeout --kill-after=10 900 "$VHS" -q hero.tape) > vhs.log 2>&1 \
    || { sed 's/^/   /' vhs.log >&2; fail "vhs failed"; }
[ -s term/run/master.mp4 ] && [ -s term/run/master.txt ] || fail "vhs wrote no master.mp4 and master.txt"
cp term/run/master.txt "$RM_TEXT"
recorded="$(ffprobe -v error -show_entries format=duration -of csv=p=0 term/run/master.mp4)"
awk -v a="$recorded" -v b="$length" 'BEGIN { d = a - b; exit !(d < 1.5 && d > -1.5) }' \
    || fail "the terminal recording is $recorded s long, the timeline says $length s: the shell ran at another speed"
# vhs keeps no exact clock, so the viewer follows the times at which the results really appeared.
results="$("$PY" "$SRC/hero_timeline.py" measure "$TIMELINE" term/run/master.mp4)" || fail "could not time the results in the terminal recording"
echo "results appeared at $results ms"
"$PY" "$SRC/hero_timeline.py" schedule "$TIMELINE" --results-ms "$results" > schedule.json || fail "the viewer schedule is not valid for these result times"

# --- the viewer: the demo built from the current tree, one PNG per frame ------------------------
(cd "$RM_ROOT/web" && npx --no-install vite build --config vite.demo.config.ts --outDir "$WORK/demo" --emptyOutDir > "$WORK/vite.log" 2>&1) \
    || { sed 's/^/   /' vite.log >&2; fail "the demo build failed"; }
CHROMIUM_PATH="$RM_BROWSER" node "$SRC/hero-frames.cjs" --dist demo --schedule schedule.json --out frames > frames.log 2>&1 \
    || { sed 's/^/   /' frames.log >&2; fail "the frame recorder failed"; }
count="$(find frames -name 'frame_*.png' | wc -l)"
want="$("$PY" -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["frames"]))' schedule.json)"
[ "$count" -eq "$want" ] || fail "the recorder wrote $count frames, the schedule lists $want"
last="$(printf 'frames/frame_%05d.png' $((want - 1)))"
"$PY" "$SRC/hero_pixels.py" violation "$last" frames/frame_00000.png || fail "the viewer frame at the final time lacks the violation colour"
if [ -n "${HERO_KEEP_FRAMES:-}" ]; then
    mkdir -p "$HERO_KEEP_FRAMES"
    cp frames/*.png "$HERO_KEEP_FRAMES/"
fi

# --- the master: terminal left (760 px), viewer right (840 px), a 32 px title bar over each -----
font="font='DejaVu Sans Mono'"
ffmpeg -v error -y -i term/run/master.mp4 -framerate "$fps" -i frames/frame_%05d.png \
    -filter_complex "[0:v]fps=$fps,tpad=stop_mode=clone:stop_duration=60,setsar=1,format=rgb24[l];\
[1:v]fps=$fps,tpad=stop_mode=clone:stop_duration=60,setsar=1,format=rgb24[r];\
[l][r]hstack=inputs=2,pad=1600:720:0:32:color=0x101418,\
drawbox=x=0:y=0:w=1600:h=32:color=0x1a2027:t=fill,\
drawbox=x=759:y=0:w=2:h=720:color=0x2b333d:t=fill,\
drawtext=text='arena':x=16:y=7:fontsize=18:fontcolor=0xa7b0ba:$font,\
drawtext=text='viewer':x=776:y=7:fontsize=18:fontcolor=0xa7b0ba:$font" \
    -t "$length" -r "$fps" -c:v libx264 -preset medium -crf 12 -pix_fmt yuv420p -an "$RM_MASTER"
[ -s "$RM_MASTER" ] || fail "ffmpeg wrote no master"
