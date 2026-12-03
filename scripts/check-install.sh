#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Prove every install route with real tools, not fakes. Needs uv, git, podman and a network, and takes
# minutes. The pre-push hook does not run it, and neither do the three gates.
#   lint        shellcheck on install.sh as sh and the release scripts as bash (not run when absent)
#   pytest      pytest -m install: wheel contents, a clean virtualenv, uvx and uv tool install from
#               a git tag, install.sh with the real uv
#   image       the Containerfile: build, doctor, the offline demo, a non-root user
#   containers  install.sh inside plain ubuntu:24.04 (no git), ubuntu:22.04 and fedora:latest
# A missing tool or an unreachable network is a failure, never a skip. Exit 0 only when every
# selected step passed and the install tests ran at least MIN_TESTS tests.
# Override the container list with INSTALL_IMAGES="docker.io/library/ubuntu:24.04 ..." and the steps
# with CHECK_INSTALL_STEPS="lint pytest image containers" (any subset; the last line names
# the steps that ran).
# LIBS_FIRST=1 installs the kernel libraries before the clock starts, as on a desktop system.
# Lower MIN_TESTS only with a recorded reason: it is the guard against a silent drop in coverage.
MIN_TESTS=11
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
export PYTHONDONTWRITEBYTECODE=1
export SUPPRESS_BOLTDB_WARNING=1

need() {
    command -v "$1" >/dev/null 2>&1 || {
        echo "!! $1 is required and missing: this check fails instead of skipping" >&2
        exit 2
    }
}
need uv
need podman
need git
need tar

PY=.venv/bin/python
[ -x "$PY" ] || { echo "!! $PY missing: run 'uv sync' first" >&2; exit 2; }

STEPS="${CHECK_INSTALL_STEPS:-lint pytest image containers}"
TAG="v0.0.0-install-check"
IMAGE="localhost/ta-inst-check-image:1"
IMAGES="${INSTALL_IMAGES:-docker.io/library/ubuntu:24.04 docker.io/library/ubuntu:22.04 docker.io/library/fedora:latest}"
work="$(mktemp -d "${TMPDIR:-/tmp}/ta-install-check.XXXXXX")"
pulled=()
passed=0

cleanup() {
    podman rmi --force "$IMAGE" >/dev/null 2>&1
    for image in "${pulled[@]}"; do
        podman rmi "$image" >/dev/null 2>&1
    done
    rm -rf "$work"
}
trap cleanup EXIT

fail() {
    echo "!! $*" >&2
    exit 1
}

wants() {
    case " $STEPS " in
        *" $1 "*) return 0 ;;
    esac
    return 1
}

run_lint() {
    echo "== shellcheck =="
    if ! command -v shellcheck >/dev/null 2>&1; then
        echo "shellcheck is not installed: not run, nothing is claimed about it"
        return 0
    fi
    shellcheck -s sh install.sh || fail "shellcheck found problems in install.sh"
    shellcheck -s bash scripts/build-release.sh scripts/check-install.sh \
        || fail "shellcheck found problems in the scripts"
    echo "shellcheck: clean (install.sh as sh, the scripts as bash)"
}

run_pytest() {
    echo "== pytest -m install =="
    local out rc
    out="$(timeout --kill-after=10 "${INSTALL_TIMEOUT_S:-1800}" "$PY" -m pytest -m install -q -p no:cacheprovider 2>&1)"
    rc=$?
    printf '%s\n' "$out"
    [ "$rc" -eq 0 ] || fail "pytest exited $rc"
    passed="$(sed -n 's/^\([0-9][0-9]*\) passed.*/\1/p' <<<"$out" | tail -1)"
    [ "${passed:-0}" -gt 0 ] || fail "pytest selected 0 install tests: the run proves nothing"
    [ "$passed" -ge "$MIN_TESTS" ] || fail "only $passed install tests passed; the floor is $MIN_TESTS"
}

run_image() {
    echo "== Containerfile =="
    local start doctor sweep rc uid
    start="$(date +%s)"
    podman build -q -t "$IMAGE" -f Containerfile . >/dev/null || fail "podman build failed"
    echo "built in $(($(date +%s) - start)) s, size $(podman image inspect "$IMAGE" --format '{{.Size}}') bytes"
    doctor="$(podman run --rm "$IMAGE" 2>&1)"
    rc=$?
    printf '%s\n' "$doctor"
    [ "$rc" -eq 0 ] || fail "arena doctor in the image exited $rc"
    grep -q '^doctor: ok$' <<<"$doctor" || fail "the image doctor did not print 'doctor: ok'"
    sweep="$(podman run --rm "$IMAGE" sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2 2>&1)"
    rc=$?
    printf '%s\n' "$sweep"
    [ "$rc" -eq 1 ] || fail "the image sweep exited $rc, expected 1 (failure_found)"
    grep -q 'campaign_conclusion: failure_found' <<<"$sweep" || fail "the image sweep found no failure"
    uid="$(podman run --rm --entrypoint id "$IMAGE" -u)"
    [ "$uid" = "10001" ] || fail "the image runs as uid $uid, expected 10001"
    echo "image: ok, runs as uid $uid"
}

# What a stranger's machine already has: curl and certificates. The script inside the container
# then runs install.sh as a stranger would. On a minimal image the first run is expected to stop at
# `arena doctor` with the fix for the missing system libraries; the script applies that fix and
# runs install.sh again, which also proves a second run works.
container_script() {
    cat <<'EOS'
set -eu
if ! command -v curl >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
    apt-get update -qq >/dev/null
    apt-get install -y -qq curl ca-certificates >/dev/null
fi
if [ "$MODE" = git ]; then
    if command -v apt-get >/dev/null 2>&1; then apt-get install -y -qq git >/dev/null; else dnf install -y -q git >/dev/null; fi
    git config --global --add safe.directory '*'
fi
if [ "${LIBS_FIRST:-0}" = 1 ]; then
    # A desktop system already has the kernel libraries: install them before the clock starts.
    if command -v apt-get >/dev/null 2>&1; then
        apt-get install -y -qq libgl1 libx11-6 libexpat1 >/dev/null
    else
        dnf install -y -q mesa-libGL libX11 expat >/dev/null
    fi
fi
t0=$(date +%s)
set +e
sh /mirror/install.sh --yes --ref "$REF" > /tmp/first.log 2>&1
first=$?
set -e
cat /tmp/first.log
first_s=$(($(date +%s) - t0))
if [ "$first" -ne 0 ]; then
    echo "FIRST_RUN=stopped exit=$first"
    grep -q 'sudo apt-get install -y libgl1 libx11-6 libexpat1' /tmp/first.log || { echo "NO_FIX_HINT"; exit 1; }
    if command -v apt-get >/dev/null 2>&1; then
        apt-get install -y -qq libgl1 libx11-6 libexpat1 >/dev/null
    else
        dnf install -y -q mesa-libGL libX11 expat >/dev/null
    fi
    sh /mirror/install.sh --yes --ref "$REF"
else
    echo "FIRST_RUN=ok"
fi
t1=$(date +%s)
PATH="$HOME/.local/bin:$PATH"
set +e
arena sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2
rc=$?
set -e
t2=$(date +%s)
if [ "$MODE" = git ]; then
    # Route a: the zero-install try, straight from the tag, with no --python and no install step.
    uvx --from "git+$TOLERANCE_ARENA_SOURCE@$REF" arena doctor | tail -1
fi
echo "DISK_MIB tool=$(du -sm "$HOME/.local/share/uv/tools/tolerance-arena" | cut -f1) uv_cache=$(du -sm "$HOME/.cache/uv" | cut -f1) python=$(du -sm "$HOME/.local/share/uv/python" | cut -f1)"
echo "SWEEP_EXIT=$rc FIRST_RUN_S=$first_s INSTALL_S=$((t1 - t0)) DEMO_S=$((t2 - t1)) TOTAL_S=$((t2 - t0))"
EOS
}

snapshot() {
    echo "== snapshot of the working tree, tagged $TAG =="
    mkdir -p "$work/tree" "$work/mirror/archive"
    git ls-files -z --cached --others --exclude-standard \
        | while IFS= read -r -d '' file; do [ -f "$file" ] && printf '%s\0' "$file"; done \
        > "$work/files.list"
    tar --null --files-from="$work/files.list" -cf - | tar -x -C "$work/tree"
    (
        cd "$work/tree" || exit 1
        git init -q -b main
        git add -A
        git -c user.name=check -c user.email=check@example.invalid commit -q -m snapshot
        git tag "$TAG"
        git archive --format=tar.gz --prefix="tolerance-arena-$TAG/" -o "$work/mirror/archive/$TAG.tar.gz" "$TAG"
    ) || fail "could not snapshot the working tree"
    cp install.sh "$work/mirror/install.sh"
    echo "snapshot: $(git -C "$work/tree" rev-parse --short HEAD)"
}

run_containers() {
    snapshot
    local mode=archive image source log rc
    # The first image gets no git, so install.sh must take the source archive. The others get git.
    for image in $IMAGES; do
        echo "== install.sh in $image ($mode) =="
        if ! podman image exists "$image"; then
            pulled+=("$image")
        fi
        source="file:///repo"
        [ "$mode" = archive ] && source="file:///mirror"
        log="$work/container.log"
        podman run --rm \
            -v "$work/mirror:/mirror:ro,Z" -v "$work/tree:/repo:ro,Z" \
            -e MODE="$mode" -e REF="$TAG" -e TOLERANCE_ARENA_SOURCE="$source" -e LIBS_FIRST="${LIBS_FIRST:-0}" \
            "$image" sh -c "$(container_script)" >"$log" 2>&1
        rc=$?
        sed -n '/^arena: the CAD kernel could not load/,/^Details:/p' "$log" | head -12
        tail -30 "$log"
        [ "$rc" -eq 0 ] || fail "$image: the container run exited $rc"
        grep -q '^doctor: ok$' "$log" || fail "$image: no 'doctor: ok' in the output"
        grep -q 'campaign_conclusion: failure_found' "$log" || fail "$image: the demo found no failure"
        grep -q 'SWEEP_EXIT=1 ' "$log" || fail "$image: the demo did not exit 1"
        if [ "$mode" = git ]; then
            [ "$(grep -c '^doctor: ok$' "$log")" -ge 2 ] || fail "$image: uvx from the tag did not print 'doctor: ok'"
        fi
        echo "RESULT $image ($mode): $(grep -o 'FIRST_RUN=[a-z]*' "$log" | head -1) $(grep -o 'SWEEP_EXIT=.*' "$log")"
        mode=git
    done
}

for step in $STEPS; do
    case "$step" in
        lint | pytest | image | containers) ;;
        *) fail "unknown step '$step' in CHECK_INSTALL_STEPS" ;;
    esac
done
wants lint && run_lint
wants pytest && run_pytest
wants image && run_image
wants containers && run_containers

echo "OK check-install: steps run: ${STEPS}; install tests passed: ${passed}"
