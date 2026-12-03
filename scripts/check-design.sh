#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Scan the web source for the design patterns the steering file refuses.
set -uo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
[ -x .venv/bin/python ] || { echo "!! .venv/bin/python missing: run 'uv sync' first" >&2; exit 2; }
exec .venv/bin/python scripts/check_design.py "$@"