#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# PreToolUse guard wrapper: change to the repository root and run the venv Python. The tested logic is
# src/tolerance_arena/kiro_hooks/tool_guard.py; this file holds none of it. A guard that cannot start
# refuses the call: exit 2 with a deny reason on stderr and the deny JSON on stdout.
set -u

refuse() {
    echo "guard_unavailable: $1" >&2
    printf '%s\n' '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "guard_unavailable: '"$1"'"}}'
    exit 2
}

cd "$(dirname "${BASH_SOURCE[0]}")/.." || refuse "the tool guard cannot change to the repository root; refusing the call"
if [ ! -x .venv/bin/python ]; then
    refuse ".venv/bin/python is missing; refusing the call"
fi

.venv/bin/python -m tolerance_arena.kiro_hooks.tool_guard
rc=$?
if [ "$rc" -eq 0 ] || [ "$rc" -eq 2 ]; then
    exit "$rc"
fi
refuse "the tool guard exited $rc without a decision; refusing the call"
