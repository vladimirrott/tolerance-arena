---
name: verify-before-done
description: Use before reporting that a check passed, a gate is green or a task is done. Confirms selected tests, the tree, mutation evidence, written content and fail-closed checks.
---

# Verify before done

Ask these five questions before writing "passed" or "done":

1. Did it run? Count the selected tests. A run with zero selected tests proves nothing.
2. Which tree produced the result? Print `git rev-parse --short HEAD` and name any uncommitted files.
3. Does the guard fail when it should? Run its mutant and name the test that killed it.
4. Did you read back what you wrote? Compare the file, command and observed output.
5. Did a check that could not run refuse instead of pass? Report the blocker and keep the task open.

Only then state the result, with the command and observed count. If a check did not run, say so and make no passing claim.
