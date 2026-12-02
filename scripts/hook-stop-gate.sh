#!/usr/bin/env bash
# SPDX-License-Identifier: EUPL-1.2
# Stop hook wrapper: change to the repository root and exec the venv Python. The tested logic is
# src/tolerance_arena/kiro_hooks/stop_gate.py; this file holds none of it.
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 2
exec .venv/bin/python -m tolerance_arena.kiro_hooks.stop_gate