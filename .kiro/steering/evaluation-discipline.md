---
inclusion: fileMatch
fileMatchPattern: "{scripts/analyst_*.py,docs/analyst-evaluation*.md}"
---

# Evaluation discipline

These rules apply to the analyst evaluation runner and its reports. The protocol is the contract for every recorded run.

- Commit `docs/analyst-evaluation-protocol.md` before the first recorded run. The runner compares each record's `started_at` with the first commit of that file and refuses an earlier record.
- The tallies are published unchanged: the runner's k of n, Wilson 95 percent intervals, not-scored counts by cause, requests and tokens appear as printed. No rounding past the runner's three decimals, no rewording and no removed cell.
- A run with zero model calls, a provider error or a rate limit is not scored. It is counted by cause and replaced within the protocol's limit. A not-scored run never counts as a miss and never reads as `no_failure_found`.
- A claim of a difference needs two Wilson intervals that do not overlap. Where they overlap, the report says that no difference was detected.
- The declared grid baseline and the seeded uniform random baseline go through the same verifier as the agent. The random baseline is reproducible from its seed.
- Live calls need the owner's authorization and a stated budget. The provider key comes from the server-side environment and never appears in argv, output, logs or records. No live call belongs in a test or a hook.
- The full box cannot support a capability claim: any method that samples its edge midpoints finds the planted pose by construction. The off-lattice box tests refinement. A poor result stands as measured.