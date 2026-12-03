## Summary

Describe the change and why it is needed.

## Related issue

Link the issue this pull request addresses, and name its number in each commit message.

## Validation

- [ ] The failing test came first and I watched it fail
- [ ] New or changed guards have a mutant in `scripts/mutation_check.py`
- [ ] `bash scripts/check-fast.sh` passed (paste its last line below)
- [ ] `bash scripts/check-geometry.sh` and `bash scripts/check-agents.sh` passed, or the change touches neither the kernel path nor `agents/`
- [ ] `bash scripts/check-web.sh` and `bash scripts/check-design.sh` passed, or the change leaves `web/` alone
- [ ] Every number in a document comes from command output that I name
- [ ] The engineering invariants hold (`.kiro/steering/engineering-invariants.md`)
- [ ] A new dependency has a row in `THIRD_PARTY_NOTICES.md` and a stated reason
- [ ] No secret, key or private file is in the diff

## Gate output

```text
OK check-fast: ... tests passed
```

## Notes for reviewers

Call out tradeoffs, follow-up work and anything you could not test.
