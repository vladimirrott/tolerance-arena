#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Read one optional encoding header of a clip file and print its value.
#
#   bash scripts/readme-media/options.sh CLIP_FILE KEY
#
# KEY is colors, fps, width, max-bytes or mp4-max-bytes. A clip file declares one as a comment line such as
# "# colors: 192". An undeclared option prints its default, the value every clip used before the
# options existed. A value that is not a whole number or lies outside its range is refused with
# "!! invalid KEY: VALUE" and status 1.
set -euo pipefail
file="$1"
key="$2"
case "$key" in
    colors) default=64; min=2; max=256 ;;
    fps) default=12; min=1; max=15 ;;
    width) default=960; min=1; max=1600 ;;
    max-bytes) default=3000000; min=1; max=9000000 ;;
    mp4-max-bytes) default=0; min=0; max=6000000 ;;
    *) echo "!! unknown clip option: $key" >&2; exit 1 ;;
esac
value="$(awk -v key="$key" '
    $0 ~ "^#[[:space:]]*" key ":[[:space:]]*" {
        sub("^#[[:space:]]*" key ":[[:space:]]*", "")
        sub("[[:space:]]+$", "")
        print
        exit
    }' "$file")"
[ -n "$value" ] || value="$default"
if ! [[ "$value" =~ ^[0-9]+$ ]] || [ "${#value}" -gt 8 ] || (( 10#$value < min || 10#$value > max )); then
    echo "!! invalid $key: $value" >&2
    exit 1
fi
printf '%s\n' "$((10#$value))"
