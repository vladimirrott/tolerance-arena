---
inclusion: fileMatch
fileMatchPattern: ["tests/**/*", "scripts/mutation_check.py"]
---

# Testing rules

These rules apply to `tests/**` and `scripts/mutation_check.py`.

- Write the failing test first. Run it and watch it fail for the right reason before writing the implementation.
- Count the tests a run selected. Zero selected tests reads as a pass in pytest and proves nothing.
- Give every guard a mutant. Run that mutant and watch the named test go red.
- Stub every layer that spends: credits, the kernel and the network. Tests never make a paid provider call.
- Run `scripts/mutation_check.py` with an absolute `--python` path and an empty work directory under `runs/`.
- Use `.venv/bin/python` for test and mutation commands.
- Name the gates and floors before reporting a result:
  - `bash scripts/check-fast.sh`: floor 751.
  - `bash scripts/check-geometry.sh`: floor 161.
  - `bash scripts/check-agents.sh`: floor 332.
- Read each floor from the `MIN_TESTS=` line in its script. Raise the floor when new tests join a gate.
- A missing runtime, a timeout or a test that ran nowhere fails closed. Never convert it to a skip.
