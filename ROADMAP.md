# Roadmap

This roadmap lists open work only, taken from the open GitHub issues, from the limits sections of the evaluation pages and from the known limits in [docs/progress.md](docs/progress.md) on 2026-12-04. It carries no dates, because a prototype that one person maintains cannot promise them. Shipped work lives in [CHANGELOG.md](CHANGELOG.md).

Issue numbers link to the [issue tracker](https://github.com/vladimirrott/tolerance-arena/issues).

## Evidence the project still owes

The analyst features are built, tested offline and recorded on one model. The [adversarial mechanism page](docs/adversarial-mechanism.md) states what the records show. This list holds what they leave open.

- **Rerun the loop ablation at equal poses.** Rung v6 removed the verifier's results in one arm, and that arm measured about 8 poses where the others measured about 20, so the comparison mixes missing results with missing poses ([pose-matched analysis](docs/analyst-v6-pose-matched.md)). A registered arm that forces the same number of poses would separate the two.
- **Evaluate a second model, other reasoning efforts or another mechanism family.** Every registered v4 and v5 run used `qwen/qwen3.8-27b` at effort `low` on the `rotating_pin_v1` fixture. The page lists each of the three as a limit, and a result on one says nothing about the others.
- **Test the omission analyst and the repair step on cases the author did not plant.** In every planted omission variant coating is the single contributor that flips a verdict, and the repair prompt was tuned on the six cases that runs 2 and 3 score. A held-out set, drawn by someone else or by a script with a fresh seed, would remove both limits.
- **Run `arena fixture-from-sketch` live, end to end.** The recorded gate ran the two model steps on seven sketches. The shipped command had no live run with a key, and issue [#24](https://github.com/vladimirrott/tolerance-arena/issues/24) is still open for that run.
- **Record more than one prose-to-fixture description.** One live request is recorded, for one description, and it supports no claim about other descriptions.

## Viewer and media

- **A README clip of the gap map.** [docs/readme-media.md](docs/readme-media.md) lists the clip as not recorded. The pieces panel and the gap map are in the viewer, so the clip can be built from a real run of it.

## Release and submission

- **The public release:** a fresh-clone install check, the license notices, a history audit and the tag (issue [#18](https://github.com/vladimirrott/tolerance-arena/issues/18)). The owner approves the visibility change. The README install block names the tag `v0.1.0`, which does not exist yet.
- **GitHub Discussions.** The issue form config links to Discussions, and the repository had them switched off on 2026-12-03. The owner switches them on before the release, or the link leads to a missing page.
- **Kiro hooks on file and task events.** The hook files exist. Their firing in a fresh Kiro session stays `blocked` in `docs/KIRO_USAGE.md`, because Kiro does not show the hook output to the agent (issue [#6](https://github.com/vladimirrott/tolerance-arena/issues/6)).
- **Kiroween eligibility and credits** in `docs/progress.md`: the amount of credit and the features available in the owner's region are not recorded (issue [#1](https://github.com/vladimirrott/tolerance-arena/issues/1)).
- **The Devpost entry, the blog post and the social post,** all written and published by the owner (issues [#19](https://github.com/vladimirrott/tolerance-arena/issues/19), [#20](https://github.com/vladimirrott/tolerance-arena/issues/20) and [#21](https://github.com/vladimirrott/tolerance-arena/issues/21)).

## Limits that the roadmap does not close

These stay as stated in `docs/progress.md` and on the evaluation pages until someone measures or builds the missing part:

- The kernel tolerance of 1e-5 mm comes from one kernel build on Ubuntu 26.04.
- No intersection or containment classifier exists. A touching, overlapping or contained pair reports an unknown relation.
- The worker has no process-group supervision, and the analyst runs in the parent process with its budget ledger in memory.
- The install routes were checked on Linux x86_64 only.
- The evaluation compares run-level hit rates of the analyst with box-level rates of the one-pass baselines, and its Wilson intervals treat the runs on one box as independent.
- The boxes come from a script that the repository author wrote, and the repository's analytic oracle labels them. No outside source checks the labels.

## What the project will not claim

It checks the named pair at the poses it is given and nothing else. A search that finds nothing proves nothing about the poses it did not sample. It makes no claim that a model beats numerical search in general: the records show where the analyst's hit rate lies above, level with or below named baselines on named boxes, and a sequential Bayesian optimiser shows no detected difference from it on the needle boxes. It makes no accuracy or speed claim beyond those boxes, that model, that effort and that date. It does not certify a design.
