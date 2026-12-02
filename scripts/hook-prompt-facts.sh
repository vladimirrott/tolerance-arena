#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# UserPromptSubmit facts hook: change to the repository root and run the tested Python module.
# Facts are optional, so every failure stays silent and exits 0.
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 0
if [ -x .venv/bin/python ]; then
    .venv/bin/python -m tolerance_arena.kiro_hooks.prompt_facts 2>/dev/null
fi
exit 0
