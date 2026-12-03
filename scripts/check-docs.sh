#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Build the mdBook site into a temporary folder outside the repository, then check every internal
# link and asset reference in the generated HTML (scripts/check-mdbook-links.sh).
# A missing mdbook is a failure, never a skip: a gate that skips reads as green.
# The mdbook version must equal the one .github/workflows/docs.yml pins, so this check and the
# deploy build the same site.
# Exit 0 only when the build is clean (no warning, no error) and at least one page was checked.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
root="$PWD"

workflow=.github/workflows/docs.yml
command -v mdbook >/dev/null 2>&1 || {
    echo "!! mdbook is not installed: install the version that $workflow pins" >&2
    exit 2
}
pinned="$(sed -n 's/^ *MDBOOK_VERSION: *"\([0-9][0-9.]*\)".*/\1/p' "$workflow" 2>/dev/null | head -n 1)"
[ -n "$pinned" ] || { echo "!! no MDBOOK_VERSION found in $workflow" >&2; exit 2; }
have="$(mdbook --version 2>&1)"
if [ "$have" != "mdbook v$pinned" ]; then
    echo "!! this machine has '$have' but $workflow pins v$pinned: install the pinned version" >&2
    exit 2
fi

tmp="$(mktemp -d "${TMPDIR:-/tmp}/check-docs.XXXXXX")" || exit 2
trap 'rm -rf "$tmp"' EXIT
case "$tmp" in
    "$root"/*) echo "!! the build folder $tmp is inside the repository: set TMPDIR elsewhere" >&2; exit 2 ;;
esac

echo "== mdbook build ($have) =="
out="$(mdbook build -d "$tmp/book" 2>&1)"
rc=$?
printf '%s\n' "$out"
[ "$rc" -eq 0 ] || { echo "!! mdbook build exited $rc" >&2; exit 1; }
if /usr/bin/grep -qE '\[(WARN|ERROR)\]' <<<"$out"; then
    echo "!! mdbook build printed a warning or an error" >&2
    exit 1
fi

echo "== link check =="
links="$(bash scripts/check-mdbook-links.sh "$tmp/book" 2>&1)"
rc=$?
printf '%s\n' "$links"
[ "$rc" -eq 0 ] || { echo "!! the link check exited $rc" >&2; exit 1; }
pages="$(sed -n 's/^mdbook-links: checked [0-9][0-9]* internal links in \([0-9][0-9]*\) pages$/\1/p' <<<"$links" | tail -n 1)"
[ "${pages:-0}" -gt 0 ] || { echo "!! could not read a page count from the link check: the run proves nothing" >&2; exit 1; }
echo "OK check-docs: ${pages} pages, 0 broken links"
