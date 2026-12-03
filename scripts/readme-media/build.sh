#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Build the README animations from the committed recorders in scripts/readme-media/.
#
#   bash scripts/readme-media/build.sh [--mp4] [--only NAME]
#
# A clip is NAME.tape (recorded with vhs) or NAME.record.sh (any program that writes the master
# recording itself, for example a Playwright script). Every clip ends in the same two files,
# assets/media/NAME.gif and assets/media/NAME.png (a poster of the last frame), made with ffmpeg
# palettegen and paletteuse. --mp4 also keeps the full-resolution master of each clip under
# runs/readme-media/masters/ (runs/ is not committed). --only builds one clip.
#
# A clip file may declare how its GIF is encoded, one comment line each (options.sh reads and
# validates them; an undeclared option keeps the value of the first clips):
#   # colors: N      palette size, 2 to 256 (default 64; above 64 the dither is Bayer)
#   # fps: N         frames per second, 1 to 15 (default 12)
#   # width: N       GIF width in pixels, 1 to 1600 (default 960)
#   # max-bytes: N   the build refuses a GIF over N bytes, 1 to 9000000 (default 3000000)
#   # mp4-max-bytes: N   also keep assets/media/NAME.mp4, an H.264 copy of the clip of at most N
#                      bytes, 0 to 6000000 (default 0: no MP4)
# A value out of range makes the build refuse the clip before it records anything.
#
# Every GIF is also read for flashing (scripts/readme-media/flashes.awk): the build refuses a clip
# with more than three flashes in any second.
#
# Every clip file has a line "# length: SECONDS" (at most 20). The GIF is exactly that long, so two
# builds give the same frame count and duration although a busy machine records the keystrokes at
# slightly different speeds. A shorter recording gets its last frame held; a longer one loses the
# end of its final hold. The build refuses the clip unless the picture is the same from 1.5 s
# before the cut to the end of the recording, so a cut never removes anything that moved.
#
# NAME.tape clips: the tape declares "Output master.mp4" and "Output master.txt" (the mp4 and a
# text dump of the terminal, written to the clean working directory).
#   NAME.setup   optional, one line per step, run in the clean working directory before the
#                recording and never shown on screen: an allowlisted arena command, or
#                "copy assets/step-samples/FILE" to put one committed STEP sample there.
#   NAME.expect  required, one string per line; each must appear in the terminal text of the
#                recording, so a clip cannot claim a result the run did not print.
#
# NAME.record.sh clips: the script runs in a clean working directory with RM_NAME, RM_MASTER (the
# mp4 it must write), RM_TEXT (the text of what was on screen, checked against NAME.expect and
# scanned like a terminal text), RM_ROOT (the repository), RM_SHIM (a folder holding arena) and
# RM_BROWSER (the browser to drive). A line "# needs: tool tool" in its first 20 lines names the
# tools the build must find before anything is recorded, for example "node playwright chromium"
# (playwright is the node module of that name). A line "# caption: words" in the script obliges the
# README caption of the clip to say those words, for example "page load cut".
#
# The tools are not repository dependencies. The build looks for each one up front and names every
# missing tool. It makes no network call of its own and needs a browser that is already installed:
# it refuses to start without one instead of leaving vhs to look for one.
#
# Exit status: 0 built, 1 a clip failed, 2 bad arguments, 3 a tool is missing.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.." || exit 2
ROOT="$PWD"
SRC=scripts/readme-media
OUT=assets/media
STATE=runs/readme-media
# Defaults for every GIF; a clip file overrides them with the header lines read by options.sh.
GIF_MAX_WIDTH=960
GIF_FPS=12
GIF_COLORS=64
GIF_MAX_BYTES=3000000
MP4_MAX_BYTES=0
BROWSERS=(google-chrome chromium chromium-browser chrome)

keep_master=0
only=""
while [ $# -gt 0 ]; do
    case "$1" in
        --mp4) keep_master=1 ;;
        --only)
            [ $# -ge 2 ] || { echo "!! --only needs a clip name" >&2; exit 2; }
            only="$2"
            shift
            ;;
        -h | --help)
            sed -n '2,/^set -uo/p' "${BASH_SOURCE[0]}" | sed -n 's/^# \{0,1\}//p' | sed '$d'
            exit 0
            ;;
        *)
            echo "!! unknown argument: $1 (see --help)" >&2
            exit 2
            ;;
    esac
    shift
done

# --- the clips ---------------------------------------------------------------------------------

clips=()
for file in "$SRC"/*.tape "$SRC"/*.record.sh; do
    [ -e "$file" ] || continue
    name="$(basename "$file")"
    name="${name%.tape}"
    name="${name%.record.sh}"
    if [ -n "$only" ] && [ "$name" != "$only" ]; then
        continue
    fi
    clips+=("$name")
done
if [ "${#clips[@]}" -eq 0 ]; then
    echo "!! no clip to build under $SRC${only:+ named $only}" >&2
    exit 2
fi

# --- the tools ---------------------------------------------------------------------------------

missing=()
browser=""
find_browser() {
    local candidate
    for candidate in "${BROWSERS[@]}"; do
        if command -v "$candidate" > /dev/null 2>&1; then
            browser="$candidate"
            return 0
        fi
    done
    return 1
}
# One tool of a "# needs:" line. "chromium" is any browser of BROWSERS and "playwright" is the node
# module of that name, which may sit in the global npm folder. Playwright runs on node, so a
# missing node is named in its place.
need() {
    case "$1" in
        chromium)
            find_browser || missing+=("a Chromium browser (one of: ${BROWSERS[*]})")
            ;;
        playwright)
            if ! command -v node > /dev/null 2>&1; then
                missing+=(node)
            elif ! NODE_PATH="$(npm root -g 2> /dev/null)" node -e "require('playwright')" > /dev/null 2>&1; then
                missing+=(playwright)
            fi
            ;;
        *)
            command -v "$1" > /dev/null 2>&1 || missing+=("$1")
            ;;
    esac
}
need ffmpeg
need ffprobe
uses_vhs=0
for name in "${clips[@]}"; do
    if [ -f "$SRC/$name.tape" ]; then
        uses_vhs=1
        need vhs
        need ttyd
        need chromium
    else
        for tool in $(sed -n '1,20s/^#[[:space:]]*needs:[[:space:]]*//p' "$SRC/$name.record.sh"); do
            need "$tool"
        done
    fi
done
if [ "${#missing[@]}" -gt 0 ]; then
    printf '!! missing tool: %s\n' "${missing[@]}" | sort -u >&2
    echo "!! install the tools above (none is a repository dependency) and run the build again" >&2
    exit 3
fi
[ -x .venv/bin/arena ] || { echo "!! .venv/bin/arena is missing: run 'uv sync --locked'" >&2; exit 2; }

# --- the recording environment -----------------------------------------------------------------
# The shell inside a recording gets a fixed PATH (a folder holding arena, ttyd and the browser,
# then /usr/bin and /bin), a working directory with nothing else in it, no inherited variables and the prompt
# "$ ". Nothing from the caller's environment, home folder or key files reaches the terminal.

SHIM="$ROOT/$STATE/bin"
rm -rf "$SHIM"
mkdir -p "$SHIM" "$ROOT/$STATE/work" "$ROOT/$STATE/tmp"
ln -s "$ROOT/.venv/bin/arena" "$SHIM/arena"
if [ "$uses_vhs" -eq 1 ]; then
    ln -s "$(command -v ttyd)" "$SHIM/ttyd"
    ln -s "$(command -v "$browser")" "$SHIM/$browser"
    VHS="$(command -v vhs)"
fi
# A script clip that names chromium gets the browser it should drive in RM_BROWSER.
BROWSER_PATH=""
[ -n "$browser" ] && BROWSER_PATH="$(command -v "$browser")"

WORK=""
clean_env() {
    env -i PATH="$SHIM:/usr/bin:/bin" HOME="$WORK" TERM=xterm-256color LANG=C.UTF-8 \
        PYTHONDONTWRITEBYTECODE=1 "$@"
}

fail() {
    echo "!! $*" >&2
}

# --- checks on what the recording showed -------------------------------------------------------

screen_leaks() {
    local file="$1" label needle found=0 pair
    local pairs=("a home path=/home/" "a home path=/Users/" "the repository path=$ROOT" \
        "the working directory=$WORK" "the user name=$(id -un)" "the host name=$(uname -n)" \
        "a PATH assignment=PATH=" "a HOME assignment=HOME=" "an API key name=API_KEY")
    for pair in "${pairs[@]}"; do
        label="${pair%%=*}"
        needle="${pair#*=}"
        [ "${#needle}" -ge 3 ] || continue
        if grep -F -q -e "$needle" "$file"; then
            fail "the terminal text shows $label: a recording must not show it"
            found=1
        fi
    done
    if grep -E -q '(gsk_[A-Za-z0-9]{10,}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|xox[abp]-[0-9A-Za-z-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY)' "$file"; then
        fail "the terminal text holds something shaped like a secret"
        found=1
    fi
    return "$found"
}

screen_expects() {
    local file="$1" expect="$2" line missing=0 count=0
    while IFS= read -r line; do
        case "$line" in '' | '#'*) continue ;; esac
        count=$((count + 1))
        if ! grep -F -q -e "$line" "$file"; then
            fail "expected on screen but not in the terminal text: $line"
            missing=1
        fi
    done < "$expect"
    [ "$count" -gt 0 ] || { fail "$expect holds no expectation"; return 1; }
    return "$missing"
}

# --- recording ---------------------------------------------------------------------------------

record_tape() {
    local name="$1" tmp="$2" setup="$SRC/$1.setup" line log
    local -a argv
    if [ -f "$setup" ]; then
        while IFS= read -r line; do
            case "$line" in '' | '#'*) continue ;; esac
            read -r -a argv <<< "$line"
            if [ "${argv[0]}" = copy ]; then
                # "copy assets/step-samples/FILE": one committed sample file, nothing else.
                if [ "${#argv[@]}" -ne 2 ] || ! [[ "${argv[1]}" =~ ^assets/step-samples/[A-Za-z0-9][A-Za-z0-9._-]*$ ]] \
                    || [ ! -f "$ROOT/${argv[1]}" ]; then
                    fail "$setup may copy one file of assets/step-samples only: $line"
                    return 1
                fi
                cp "$ROOT/${argv[1]}" "$WORK/" || { fail "setup command failed: $line"; return 1; }
                continue
            fi
            if [ "${argv[0]}" != arena ]; then
                fail "$setup runs only arena commands and copy lines: $line"
                return 1
            fi
            (cd "$WORK" && clean_env "${argv[@]}" > /dev/null 2>&1) || {
                fail "setup command failed: $line"
                return 1
            }
        done < "$setup"
    fi
    log="$tmp/vhs.log"
    (
        cd "$WORK" && clean_env PROMPT_COMMAND='PS1="$ "' \
            timeout --kill-after=10 900 "$VHS" -q "$ROOT/$SRC/$name.tape"
    ) > "$log" 2>&1
    local status=$?
    if [ "$status" -ne 0 ]; then
        fail "vhs exited $status for $name.tape; its output follows"
        sed 's/^/   /' "$log" >&2
        return 1
    fi
    # The tape declares "Output master.mp4" and "Output master.txt", relative to the working directory.
    [ -s "$WORK/master.mp4" ] && [ -s "$WORK/master.txt" ] || {
        fail "vhs wrote no master.mp4 and master.txt for $name.tape"
        return 1
    }
    mv "$WORK/master.mp4" "$WORK/master.txt" "$tmp/"
}

record_script() {
    local name="$1" tmp="$2"
    (
        cd "$WORK" && RM_NAME="$name" RM_MASTER="$tmp/master.mp4" RM_TEXT="$tmp/master.txt" \
            RM_ROOT="$ROOT" RM_SHIM="$SHIM" RM_BROWSER="$BROWSER_PATH" \
            timeout --kill-after=10 900 bash "$ROOT/$SRC/$name.record.sh"
    ) || {
        fail "$name.record.sh failed"
        return 1
    }
    [ -s "$tmp/master.mp4" ] || {
        fail "$name.record.sh wrote no RM_MASTER recording"
        return 1
    }
}

# --- the GIF and the poster --------------------------------------------------------------------

clip_length() {
    local file
    for file in "$SRC/$1.tape" "$SRC/$1.record.sh"; do
        [ -f "$file" ] && sed -n 's/^# length: *//p' "$file" | head -1
    done
}

# The final picture must hold still for the last HOLD_S seconds that the GIF keeps. Video frames of
# one still screen differ by compression noise (a peak of 1 of 255 was measured) while a changed
# glyph differs by about 230, so "still" means a peak pixel difference of at most HOLD_PEAK.
HOLD_S=1.5
HOLD_PEAK=64

final_hold_is_static() {
    local master="$1" cut="$2" probe="$3" peak
    ffmpeg -v error -y -ss "$(awk -v t="$cut" -v h="$HOLD_S" 'BEGIN { printf "%.3f", t - h }')" -i "$master" \
        -an -frames:v 1 "$probe.a.png" || return 1
    ffmpeg -v error -y -sseof -0.1 -i "$master" -an -frames:v 1 "$probe.b.png" || return 1
    peak="$(ffmpeg -v error -i "$probe.a.png" -i "$probe.b.png" \
        -filter_complex '[0:v][1:v]blend=all_mode=difference,format=gray,signalstats,metadata=print:key=lavfi.signalstats.YMAX:file=-' \
        -f null - | sed -n 's/^lavfi.signalstats.YMAX=//p')"
    awk -v peak="$peak" -v max="$HOLD_PEAK" 'BEGIN { exit !(peak != "" && peak <= max) }'
}

make_gif() {
    local master="$1" gif="$2" poster="$3" length="$4" recorded cut scale dither
    scale="scale='min($GIF_MAX_WIDTH,iw)':-1:flags=lanczos"
    # 64 colours keep the flat dither of the first clips; a larger palette gets an ordered (Bayer)
    # dither, which hides the banding of a lit 3D scene.
    dither=none
    [ "$GIF_COLORS" -gt 64 ] && dither=bayer
    if ! awk -v want="$length" 'BEGIN { exit !(want > 0 && want <= 20) }'; then
        fail "the clip declares '# length: ${length}': it must be a number above 0 and at most 20"
        return 1
    fi
    recorded="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$master")"
    cut="$(awk -v have="$recorded" -v want="$length" 'BEGIN { print (have < want ? have : want) }')"
    final_hold_is_static "$master" "$cut" "$gif" || {
        fail "the picture still changes in the last ${HOLD_S} s before the ${cut} s cut (recording ${recorded} s, length ${length} s): lengthen the final hold or raise the length"
        return 1
    }
    rm -f "$gif.a.png" "$gif.b.png"
    ffmpeg -v error -y -i "$master" -an \
        -vf "fps=$GIF_FPS,tpad=stop_mode=clone:stop_duration=$length,$scale,split[a][b];[a]palettegen=max_colors=$GIF_COLORS:stats_mode=full[p];[b][p]paletteuse=dither=$dither:diff_mode=rectangle" \
        -t "$length" -loop 0 -f gif "$gif" || return 1
    ffmpeg -v error -y -sseof -0.5 -i "$master" -an -frames:v 1 -vf "$scale" -update 1 "$poster" || return 1
}

# A crisp copy of the master for the README link under the GIF: H.264, the GIF's width and length,
# yuv420p so every player reads it. The build refuses it over the limit the clip declares.
make_mp4() {
    local master="$1" mp4="$2" length="$3" max="$4" crf
    # Raise the CRF until the file fits: the first size that fits is the best quality that fits.
    for crf in 20 22 24 26 28 30; do
        ffmpeg -v error -y -i "$master" -an -t "$length" -vf "scale='min($GIF_MAX_WIDTH*2,iw)':-2:flags=lanczos" \
            -c:v libx264 -preset slow -crf "$crf" -pix_fmt yuv420p -movflags +faststart "$mp4" || return 1
        [ "$(wc -c < "$mp4")" -le "$max" ] && return 0
    done
    fail "$(basename "$mp4") is $(wc -c < "$mp4") bytes at CRF 30, over the $max this clip allows ('# mp4-max-bytes: N')"
    return 1
}

# No flashing faster than 3 Hz: flashes.awk reads the mean luma of every frame of the finished GIF.
flash_check() {
    local gif="$1" out rc
    out="$(ffmpeg -v error -i "$gif" -vf 'signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-' -f null - 2>&1 \
        | awk -f "$ROOT/$SRC/flashes.awk")"
    rc=$?
    echo "$out"
    return "$rc"
}

describe() {
    local gif="$1" frames seconds
    frames="$(ffprobe -v error -count_frames -select_streams v:0 -show_entries stream=nb_read_frames -of csv=p=0 "$gif")"
    seconds="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$gif")"
    printf 'built %s: %s frames, %s s, %s bytes\n' "$gif" "$frames" "$seconds" "$(wc -c < "$gif")"
}

failed=0
mkdir -p "$OUT"
for name in "${clips[@]}"; do
    echo "== $name =="
    clip_file="$SRC/$name.tape"
    [ -f "$clip_file" ] || clip_file="$SRC/$name.record.sh"
    GIF_COLORS="$(bash "$ROOT/$SRC/options.sh" "$clip_file" colors)" || { failed=1; continue; }
    GIF_FPS="$(bash "$ROOT/$SRC/options.sh" "$clip_file" fps)" || { failed=1; continue; }
    GIF_MAX_WIDTH="$(bash "$ROOT/$SRC/options.sh" "$clip_file" width)" || { failed=1; continue; }
    GIF_MAX_BYTES="$(bash "$ROOT/$SRC/options.sh" "$clip_file" max-bytes)" || { failed=1; continue; }
    MP4_MAX_BYTES="$(bash "$ROOT/$SRC/options.sh" "$clip_file" mp4-max-bytes)" || { failed=1; continue; }
    WORK="$ROOT/$STATE/work/$name"
    tmp="$ROOT/$STATE/tmp/$name"
    rm -rf "$WORK" "$tmp"
    mkdir -p "$WORK" "$tmp"
    if [ -f "$SRC/$name.tape" ]; then
        record_tape "$name" "$tmp" || { failed=1; continue; }
    else
        record_script "$name" "$tmp" || { failed=1; continue; }
    fi
    if [ -f "$SRC/$name.expect" ]; then
        [ -s "$tmp/master.txt" ] || { fail "$name has an expectation file but no terminal text"; failed=1; continue; }
        # The text dump of vhs breaks a long line at 80 columns, so an expectation is also looked
        # for in the dump with its line breaks removed.
        tr -d '\n' < "$tmp/master.txt" > "$tmp/master.flat.txt"
        screen_expects "$tmp/master.flat.txt" "$SRC/$name.expect" || { failed=1; continue; }
    else
        fail "$SRC/$name.expect is missing: nothing proves what the recording shows"
        failed=1
        continue
    fi
    if [ -s "$tmp/master.txt" ]; then
        screen_leaks "$tmp/master.txt" || { failed=1; continue; }
        screen_leaks "$tmp/master.flat.txt" || { failed=1; continue; }
    fi
    make_gif "$tmp/master.mp4" "$tmp/$name.gif" "$tmp/$name.png" "$(clip_length "$name")" || { fail "no GIF for $name"; failed=1; continue; }
    gif_bytes="$(wc -c < "$tmp/$name.gif")"
    if [ "$gif_bytes" -gt "$GIF_MAX_BYTES" ]; then
        fail "$name.gif is $gif_bytes bytes, over the $GIF_MAX_BYTES this clip allows ('# max-bytes: N')"
        failed=1
        continue
    fi
    flash_check "$tmp/$name.gif" || { fail "$name flashes faster than 3 Hz, or the flash check read no frame"; failed=1; continue; }
    if [ "$MP4_MAX_BYTES" -gt 0 ]; then
        make_mp4 "$tmp/master.mp4" "$tmp/$name.mp4" "$(clip_length "$name")" "$MP4_MAX_BYTES" || { fail "no MP4 for $name"; failed=1; continue; }
        mv -f "$tmp/$name.mp4" "$OUT/$name.mp4"
    fi
    mv -f "$tmp/$name.gif" "$OUT/$name.gif"
    mv -f "$tmp/$name.png" "$OUT/$name.png"
    if [ "$keep_master" -eq 1 ]; then
        mkdir -p "$ROOT/$STATE/masters"
        cp -f "$tmp/master.mp4" "$ROOT/$STATE/masters/$name.mp4"
        [ -s "$tmp/master.txt" ] && cp -f "$tmp/master.txt" "$ROOT/$STATE/masters/$name.txt"
        echo "master $STATE/masters/$name.mp4"
    fi
    describe "$OUT/$name.gif"
    rm -rf "$WORK" "$tmp"
done

exit "$failed"
