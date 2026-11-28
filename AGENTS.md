# ToleranceArena contributor instructions

Read docs/community-spec.md and .kiro/steering/product.md, tech.md,
structure.md, engineering-invariants.md, development-workflow.md, and
security-and-license.md before changing implementation. Read the active
feature's requirements.md, design.md and tasks.md under .kiro/specs/.
Use docs/progress.md to locate the active milestone. These files are the
shared project contract for Codex, Claude Code, Kiro and humans.
During B0, read the minimal steering files that have been created and the
clearance-verifier spec; add later steering only when its scope starts.
Finish B0 or hand off an earlier coherent checkpoint, then stop.
Do not implement runtime Strands, the viewer or repair during B0.

Implement the smallest unmet acceptance criterion. Preserve the frozen
engineering requirement, bounds, units, result semantics, public scope
and EUPL-1.2 licensing. Do not add unnecessary dependencies or fabricate
results. Execute the applicable scripts/check-fast.sh and
scripts/check-geometry.sh once implemented. A completed task needs actual
passing evidence. Update the active tasks.md, progress and development
log. Identify which tool actually did the work. If a Kiro-only feature
cannot be run in this environment, mark it pending Kiro validation.
Never claim that preparing configuration is Kiro execution.
Do not create or rely on CLAUDE.md, CLAUDE.local.md or a separate
Claude-specific project instruction tree. Load the canonical .kiro
files explicitly if your tool does not discover them natively.

Do not expose secrets or private material, publish externally, or run
paid provider calls without appropriate authorization. If an instruction
conflicts with the engineering invariants, stop that change and record it.
