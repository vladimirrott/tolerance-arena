#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Build the sdist and the wheel into dist/ (gitignored), write dist/SHA256SUMS and print the
# commands the owner runs on release day. This script uploads nothing and runs no gh command.
# Refuses to build from a dirty tree, from a tag that points elsewhere, or when install.sh names
# another version than pyproject.toml.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2

REPO="vladimirrott/tolerance-arena"

command -v uv >/dev/null 2>&1 || {
    echo "!! uv is required to build: https://docs.astral.sh/uv/getting-started/installation/" >&2
    exit 2
}

version="$(sed -n 's/^version = "\(.*\)"$/\1/p' pyproject.toml | head -1)"
[ -n "$version" ] || { echo "!! no version found in pyproject.toml" >&2; exit 2; }
tag="v$version"

default_ref="$(sed -n 's/^DEFAULT_REF="\(.*\)"$/\1/p' install.sh | head -1)"
installer_version="$(sed -n 's/^INSTALLER_VERSION="\(.*\)"$/\1/p' install.sh | head -1)"
if [ "$default_ref" != "$tag" ]; then
    echo "!! install.sh DEFAULT_REF is '$default_ref' but pyproject.toml says $tag: fix install.sh" >&2
    exit 1
fi
if [ "$installer_version" != "$version" ]; then
    echo "!! install.sh INSTALLER_VERSION is '$installer_version' but pyproject.toml says $version" >&2
    exit 1
fi

if [ -n "$(git status --porcelain)" ]; then
    echo "!! uncommitted changes: commit or stash them, the release builds from a clean tree" >&2
    exit 1
fi
head_sha="$(git rev-parse HEAD)"
tag_sha="$(git rev-parse -q --verify "refs/tags/$tag^{commit}" || true)"
if [ -n "$tag_sha" ] && [ "$tag_sha" != "$head_sha" ]; then
    echo "!! tag $tag points at $tag_sha, not at HEAD $head_sha" >&2
    exit 1
fi

wheel="tolerance_arena-$version-py3-none-any.whl"
sdist="tolerance_arena-$version.tar.gz"

rm -rf dist
uv build --out-dir dist
for name in "$wheel" "$sdist"; do
    [ -f "dist/$name" ] || { echo "!! the build did not produce dist/$name" >&2; exit 1; }
done
(cd dist && sha256sum "$wheel" "$sdist" > SHA256SUMS && sha256sum --check --quiet SHA256SUMS)

echo
echo "Built $tag from commit $head_sha (tree clean). dist/SHA256SUMS:"
cat dist/SHA256SUMS
echo
echo "Release day. Run these yourself; this script uploads nothing."
echo
if [ -z "$tag_sha" ]; then
    echo "  git tag -a $tag -m \"ToleranceArena $version\""
fi
echo "  git push origin $tag"
echo "  gh release create $tag \\"
echo "      dist/$wheel \\"
echo "      dist/$sdist \\"
echo "      dist/SHA256SUMS \\"
echo "      --repo $REPO --title \"ToleranceArena $version\" --generate-notes --verify-tag"
echo
echo "Then check both routes from another machine or a clean container:"
echo "  uvx --from git+https://github.com/$REPO@$tag arena doctor"
echo "  uv tool install https://github.com/$REPO/releases/download/$tag/$wheel"
