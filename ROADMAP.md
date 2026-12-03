# Roadmap

This roadmap lists open work only, taken from the open GitHub issues and from the known limits in [docs/progress.md](docs/progress.md) on 2026-12-03. It carries no dates, because a prototype that one person maintains cannot promise them. Shipped work lives in [CHANGELOG.md](CHANGELOG.md).

Issue numbers link to the [issue tracker](https://github.com/vladimirrott/tolerance-arena/issues).

## Evidence the project still owes

The analyst features are built and tested offline, and little of them has run against a live model. The README claims nothing about how often a model finds a failure, and this list is why.

- **Fix the analyst's negative offsets, then rerun the evaluation.** Issue [#58](https://github.com/vladimirrott/tolerance-arena/issues/58) reports that Groq drops the minus sign on number fields for `qwen/qwen3.8-27b`, so the analyst cannot write the negative half of the offset range where the fixture fails. The fix changes one tool field. The follow-up evaluation of the fixed analyst gets its own dated record.
- **Publish the evaluation tallies, whatever they show.** Issue [#35](https://github.com/vladimirrott/tolerance-arena/issues/35) holds the 12-cell protocol of `docs/analyst-evaluation-protocol.md`: raw tallies, Wilson intervals and both baselines, with a poor result left standing.
- **Record a failure-analyst run that ends in a `FailureAnalysis`.** Issue [#4](https://github.com/vladimirrott/tolerance-arena/issues/4) stays open for it. The same issue asks for a comparison of two Groq models, and that needs an owner decision because the allowlist holds one model.
- **Run the repair proposal live.** The controller, the paired plan and the offline replay exist. A live Groq proposal, a live paired comparison and a record of both do not (issue [#16](https://github.com/vladimirrott/tolerance-arena/issues/16)).
- **Benchmark the omission analyst and the repair step on planted cases.** Issue [#25](https://github.com/vladimirrott/tolerance-arena/issues/25) asks for cases whose answers are known by construction, baselines, and raw tallies published unchanged.

## Inputs

- **Bring your own STEP.** A worked guide from a STEP file to a verified, searched and replayed result, a reviewed sample set and the limits stated (issue [#55](https://github.com/vladimirrott/tolerance-arena/issues/55)).
- **A dimensioned sketch as input to prose-to-fixture** (issue [#24](https://github.com/vladimirrott/tolerance-arena/issues/24)).

## Viewer and documentation

- **The pieces panel and a gap map of the whole angle-by-offset box** in the evidence viewer, with every element drawn from an exported mesh or a stored result (issue [#47](https://github.com/vladimirrott/tolerance-arena/issues/47)).
- **The remaining README animations.** The first clip, the core story, is recorded and built from committed scripts. Clips 2 to 6 are not recorded, and the build never imitates one (issue [#57](https://github.com/vladimirrott/tolerance-arena/issues/57)).

## Release

- **A hosted demo** at a URL that stays free through judging (issue [#17](https://github.com/vladimirrott/tolerance-arena/issues/17)).
- **The public release itself:** a fresh-clone install check, the license notices, a history audit and the tag (issue [#18](https://github.com/vladimirrott/tolerance-arena/issues/18)).
- **A review of the finished repository in Kiro,** with the findings applied (issue [#38](https://github.com/vladimirrott/tolerance-arena/issues/38)).
- **Kiro hooks on file and task events.** The hook files exist. Their firing in a fresh Kiro session stays `blocked` in `docs/KIRO_USAGE.md` (issue [#6](https://github.com/vladimirrott/tolerance-arena/issues/6)).

## Limits that the roadmap does not close

These stay as stated in `docs/progress.md` until someone measures or builds the missing part:

- The kernel tolerance of 1e-5 mm comes from one kernel build on Ubuntu 26.04.
- No intersection or containment classifier exists. A touching, overlapping or contained pair reports an unknown relation.
- The worker has no process-group supervision, and the analyst runs in the parent process.

## What the project will not claim

It checks the named pair at the poses it is given and nothing else. A search that finds nothing proves nothing about the poses it did not sample. It makes no claim that a model beats numerical search, and no accuracy or speed claim until a recorded run measures one. It does not certify a design.
