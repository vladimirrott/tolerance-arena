# ToleranceArena verification

This Power packages the verification setup of ToleranceArena, a deterministic clearance
verifier for a moving mechanism. It gives any Kiro workspace two files from that repository:

- `skills/verify-before-done/SKILL.md`: the `verify-before-done` skill. Activate it before
  reporting that a check passed, a gate is green or a task is done.
- `dev.kiro/steering/testing.md`: the testing steering. It applies to `tests/**` and
  `scripts/mutation_check.py`, and it carries the test-first, mutation and fail-closed rules.

## The five questions

The skill asks these before a passing claim:

1. Did the check run, and how many tests did it select? Zero selected tests proves nothing.
2. Which tree produced the result? Name the commit and any uncommitted files.
3. Does each guard fail when it should? Run its mutant and name the test that killed it.
4. Did you read back what you wrote? Compare the file, the command and the observed output.
5. Did a check that could not run refuse instead of pass? Report the blocker and keep the
   task open.

A result names its command and observed count. A check that did not run makes no passing
claim.

## Testing rules

The testing steering asks for the failing test first, a counted test run, one mutant per
guard, stubs for every layer that spends, `.venv/bin/python` for test and mutation commands,
and a raised `MIN_TESTS` floor when tests join a gate. A missing runtime, a timeout or a test
that ran nowhere fails closed. It never becomes a skip.

## MCP server

This Power ships no `mcp.json`. The installer copies this directory into
`~/.kiro/powers/installed/tolerance-arena-verification` and resolves `${PLUGIN_ROOT}` to that
copy. The copy holds no ToleranceArena checkout and no virtual environment, so a Power-level
server entry cannot find the verifier. The repository has no MCP server yet.

To enable one for a checkout, register it in that workspace's `.kiro/settings/mcp.json` with
the absolute path to the checkout's `.venv/bin/python` and the server module of that checkout.
Do not point a workspace at a copy of the verifier outside its checkout.

## Source and license

The two packaged files are byte-for-byte copies of `.kiro/skills/verify-before-done/SKILL.md`
and `.kiro/steering/testing.md` in the ToleranceArena repository. A test there fails when a
copy drifts. First-party content is `EUPL-1.2`.