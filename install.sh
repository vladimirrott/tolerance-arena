#!/bin/sh
# SPDX-License-Identifier: EUPL-1.2
# Install the ToleranceArena command line tool (`arena`) for the current user.
#
# No sudo, no root, nothing outside your home directory. Safe to run again: a second run
# reinstalls the same ref. It needs `uv`; if uv is missing the script prints what it would
# download and asks first (--yes answers for you).
#
#   sh install.sh [--ref REF] [--yes]
#   sh install.sh --uninstall
set -eu

INSTALLER_VERSION="0.1.0"
DEFAULT_REF="v0.1.0"
PACKAGE="tolerance-arena"
# pyproject.toml requires Python 3.12 only. A source archive carries no metadata until uv builds it,
# so without this pin uv would pick its newest Python and fail to resolve the CAD kernel wheel.
PYTHON_VERSION="3.12"
UV_INSTALLER_URL="https://astral.sh/uv/install.sh"
# Another source (a mirror, or a clone on disk as file:///path/to/clone) is for testing.
SOURCE="${TOLERANCE_ARENA_SOURCE:-https://github.com/vladimirrott/tolerance-arena}"

usage() {
    cat <<EOF
usage: install.sh [--ref REF] [--yes] [--uninstall] [--help] [--version]

Install the ToleranceArena command line tool with uv. No sudo, no root.

  --ref REF     git tag, branch or commit to install (default: $DEFAULT_REF)
  --yes, -y     do not ask before downloading uv when uv is missing
  --uninstall   remove the tool (uv itself stays)
  --help, -h    print this text
  --version, -V print the installer version

If uv is missing, the script prints what it would run and asks first:
it downloads $UV_INSTALLER_URL
to a temporary file and runs it with sh. Then it installs the tool, runs
\`arena doctor\` and prints the first command to try.
EOF
}

say() {
    printf '%s\n' "$*"
}

die() {
    printf '%s\n' "$*" >&2
    exit 1
}

usage_error() {
    printf 'install.sh: %s\n' "$*" >&2
    usage >&2
    exit 2
}

ref="$DEFAULT_REF"
assume_yes=0
uninstall=0
while [ "$#" -gt 0 ]; do
    case "$1" in
        --ref)
            [ "$#" -ge 2 ] || usage_error "--ref needs a value"
            ref="$2"
            shift 2
            ;;
        --ref=*)
            ref="${1#--ref=}"
            shift
            ;;
        --yes | -y)
            assume_yes=1
            shift
            ;;
        --uninstall)
            uninstall=1
            shift
            ;;
        --help | -h)
            usage
            exit 0
            ;;
        --version | -V)
            say "install.sh $INSTALLER_VERSION (installs $PACKAGE $DEFAULT_REF by default)"
            exit 0
            ;;
        *)
            usage_error "unknown option: $1"
            ;;
    esac
done

case "$ref" in
    "" | *[!A-Za-z0-9._/+-]*) usage_error "--ref needs a value made of letters, digits and . _ / + -" ;;
esac

UV=""
find_uv() {
    if command -v uv >/dev/null 2>&1; then
        UV="$(command -v uv)"
        return 0
    fi
    for candidate in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
        if [ -x "$candidate" ]; then
            UV="$candidate"
            return 0
        fi
    done
    return 1
}

if [ "$uninstall" -eq 1 ]; then
    if ! find_uv; then
        say "uv is not installed, so nothing to uninstall."
        exit 0
    fi
    if "$UV" tool uninstall "$PACKAGE"; then
        say "Removed $PACKAGE."
    elif "$UV" tool list 2>/dev/null | grep -q "^$PACKAGE "; then
        die "uv could not remove $PACKAGE. Run: $UV tool uninstall $PACKAGE"
    else
        say "$PACKAGE was not installed."
    fi
    say "uv itself is still installed. To remove it too, run: uv self uninstall"
    exit 0
fi

confirm_uv_download() {
    # Read the answer from the terminal, so the script can ask even when it was piped in.
    if ! (: </dev/tty) 2>/dev/null; then
        return 1
    fi
    printf 'Download and run it? [y/N] ' >/dev/tty
    answer=""
    read -r answer </dev/tty || return 1
    case "$answer" in
        y | Y | yes | YES | Yes) return 0 ;;
    esac
    return 1
}

install_uv() {
    say "uv (https://docs.astral.sh/uv/) is not installed, and this installer needs it."
    say "About to do this:"
    say "  1. download $UV_INSTALLER_URL to a temporary file"
    say "  2. run that file with sh; it puts uv in \$HOME/.local/bin and adds that directory to"
    say "     your shell profile (set UV_NO_MODIFY_PATH=1 first to skip the profile edit)"
    say "It does not use sudo and writes nothing outside your home directory."
    if [ "$assume_yes" -eq 0 ] && ! confirm_uv_download; then
        die "Stopped: I cannot ask you, or you said no. Run again with --yes to allow it, or install uv yourself: $UV_INSTALLER_URL"
    fi
    tmp="$(mktemp "${TMPDIR:-/tmp}/tolerance-arena-uv.XXXXXX")"
    trap 'rm -f "$tmp"' EXIT HUP INT TERM
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL -o "$tmp" "$UV_INSTALLER_URL" || die "could not download $UV_INSTALLER_URL"
    elif command -v wget >/dev/null 2>&1; then
        wget -q -O "$tmp" "$UV_INSTALLER_URL" || die "could not download $UV_INSTALLER_URL"
    else
        die "curl or wget is needed to download uv. Install one of them, or install uv yourself: $UV_INSTALLER_URL"
    fi
    sh "$tmp" || die "the uv installer failed. Install uv yourself: https://docs.astral.sh/uv/getting-started/installation/"
    find_uv || die "uv was installed but I cannot find it. Open a new shell and run this script again."
}

if ! find_uv; then
    install_uv
fi
uv_dir="$(dirname "$UV")"
PATH="$uv_dir:$PATH"
export PATH

if command -v git >/dev/null 2>&1; then
    spec="git+$SOURCE@$ref"
else
    say "git is not installed, so I install the source archive of $ref instead of a git checkout."
    spec="$SOURCE/archive/$ref.tar.gz"
fi

say "Installing $PACKAGE from $spec"
if ! "$UV" tool install --force --python "$PYTHON_VERSION" --from "$spec" "$PACKAGE"; then
    die "install failed. Common causes: no network, the ref $ref does not exist, no wheel of the CAD kernel for this platform.
Troubleshooting: https://github.com/vladimirrott/tolerance-arena/blob/main/docs/install.md#troubleshooting"
fi

bin_dir="$("$UV" tool dir --bin)"
arena_bin="$bin_dir/arena"
[ -x "$arena_bin" ] || die "install failed: uv reported success but $arena_bin does not exist."

say "Checking the install with: arena doctor"
doctor_status=0
"$arena_bin" doctor || doctor_status=$?
if [ "$doctor_status" -ne 0 ]; then
    die "arena doctor failed (exit $doctor_status). The lines above say which capability is missing.
Troubleshooting: https://github.com/vladimirrott/tolerance-arena/blob/main/docs/install.md#troubleshooting"
fi

command_name="arena"
case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *)
        command_name="$arena_bin"
        say ""
        say "$bin_dir is not on your PATH yet. Run: uv tool update-shell"
        say "and open a new shell, or call the tool by its full path: $arena_bin"
        ;;
esac

say ""
say "ToleranceArena $ref is installed. Try it (no key, no network):"
say "  $command_name sweep --angles-deg 0,30,45,60,90 --offsets-mm=-1.2"
say "It ends on campaign_conclusion: failure_found, a 0.8 mm gap at 45 degrees."
say "Remove it with: sh install.sh --uninstall"
