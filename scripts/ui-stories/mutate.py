#!/usr/bin/env python3
# SPDX-License-Identifier: EUPL-1.2
"""Prove that the user-story checks can go red.

    scripts/ui-stories/mutate.py [--only S02,S06] [--python PATH]

First the unmutated page must pass every story that has a mutant (exit 3, the status of a passing
subset), so a red run cannot come from a broken baseline. Then, for each mutant, the script copies
the one web source file it changes, rewrites a single line of it, reads the file back, rebuilds
web/dist, runs the matching story through scripts/check-ui.sh, then restores the file and compares
its sha256 with the one taken before. A mutant is killed when the run exits 1 and prints
`!! FAIL <story>`. A mutant that survives, a missing anchor, a failed build or a restore whose hash
differs is a failure of this script, never a skip. The web/dist folder is rebuilt from the restored
source at the end.

The wrapper needs a browser, Playwright in the global npm folder, the real CAD kernel and a built
web/dist; see scripts/check-ui.sh. Exit 0 when every mutant was killed, 1 when one survived, 2 when
the run could not be set up. Run it by hand after a change to the web source; no workflow calls it.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

REPO = Path(__file__).resolve().parents[2]
WEB = REPO / "web"
WRAPPER = REPO / "scripts" / "check-ui.sh"
STORY_TIMEOUT_S = 900
BUILD_TIMEOUT_S = 900
# S09 finds the runs that earlier stories left in the run folder, so S02 (which leaves two) runs
# before it.
NEEDS = {"S09": ["S02"]}


@dataclass(frozen=True)
class Mutant:
    """One-line change of one file. `old` None appends `new` to the end of the file.

    `count` is how many times `old` occurs in the file, and the change replaces all of them.
    """

    story: str
    name: str
    path: str
    old: str | None
    new: str
    count: int = 1


MUTANTS = [
    Mutant(
        "S01",
        "requirement text",
        "src/analyze/NewAnalysis.tsx",
        "<dd>{requirement.text}</dd>",
        "<dd>gap &gt;= 1.5 mm</dd>",
    ),
    Mutant(
        "S02",
        "scope sentence",
        "src/analyze/Results.tsx",
        "<strong>{RESULT_LABELS.scopeTitle}.</strong> {outcome.scope}",
        "<strong>{RESULT_LABELS.scopeTitle}.</strong> Everything was checked.",
    ),
    Mutant(
        "S02",
        "verdict heading takes no focus",
        "src/analyze/Results.tsx",
        "    headingRef.current?.focus({ preventScroll: true });\n",
        "    void headingRef;\n",
    ),
    Mutant(
        "S02",
        "run announcement",
        "src/analyze/RunAnnouncer.tsx",
        '["Run finished.", ',
        '["Done.", ',
    ),
    Mutant(
        "S03",
        "sweep cell gap",
        "src/analyze/SweepMap.tsx",
        "formatGap(cell.distance_mm)",
        "formatGap(5)",
    ),
    Mutant(
        "S04",
        "finding gap",
        "src/analyze/Results.tsx",
        '{valueText(finding.distance_mm, "mm")} (threshold',
        '{valueText(0.5, "mm")} (threshold',
    ),
    Mutant(
        "S04",
        "headline counts credits as poses",
        "src/lib/outcome.ts",
        "formatPoses(summary.measured ?? summary.poses)",
        "formatPoses(summary.poses)",
    ),
    Mutant(
        "S05",
        "cancel button does nothing",
        "src/analyze/RunPanel.tsx",
        "<Button onClick={onCancel} disabled",
        "<Button onClick={() => undefined} disabled",
    ),
    Mutant(
        "S05",
        "one failed poll ends the session",
        "src/session/useRunSession.ts",
        "return error instanceof ApiError && "
        '(error.code === "network_error" || error.status >= 500);',
        "return false;",
    ),
    Mutant(
        "S05",
        "a run that is still going is not found again",
        "src/analyze/AnalyzePanel.tsx",
        "    if (going) open(going.run_id);\n",
        "    void going;\n",
    ),
    Mutant(
        "S05",
        "elapsed time of a found run reads zero",
        "src/session/useRunSession.ts",
        "      setElapsed(Math.max(0, (Date.now() - startedAt.current) / 1000));\n",
        "",
    ),
    Mutant(
        "S05",
        "badge under a verdict that does not exist",
        "src/analyze/Results.tsx",
        "        {hasVerdict && (",
        "        {true && (",
    ),
    Mutant(
        "S06",
        "part visibility",
        "src/analyze/Results.tsx",
        "    sceneApi?.setPieceVisibility(visibility, isolated);\n",
        "    void isolated;\n",
    ),
    Mutant(
        "S06",
        "no redraw after a resize",
        "src/scene/createScene.ts",
        "    // setSize clears the canvas, so the frame is drawn again or it stays blank until "
        "the next orbit.\n    draw();\n",
        "",
    ),
    Mutant(
        "S06",
        "gap label constant",
        "src/scene/gapLabel.ts",
        "    value.textContent = `${formatNumber(result.distanceMm)} mm`;",
        '    value.textContent = "5 mm";',
    ),
    Mutant(
        "S06",
        "isolate keeps the opaque program",
        "src/scene/pieceVisibility.ts",
        "        material.needsUpdate = true;\n",
        "",
    ),
    Mutant(
        "S07",
        "replayed gap",
        "src/analyze/Results.tsx",
        'valueText(replay.replayed_distance_mm, "mm")',
        'valueText((replay.stored_distance_mm ?? 0) + 1, "mm")',
    ),
    Mutant(
        "S07",
        "replay scope left out",
        "src/analyze/Results.tsx",
        "          {replay.scope && (",
        '          {replay.scope === "never" && (',
    ),
    Mutant(
        "S08",
        "artifact list drops one file",
        "src/analyze/Results.tsx",
        "{status.artifacts.map((name) => (",
        "{status.artifacts.slice(1).map((name) => (",
    ),
    Mutant(
        "S09",
        "run list order",
        "src/analyze/RunList.tsx",
        "const shown = all ? rows : rows.slice(0, VISIBLE_RUNS);",
        "const shown = all ? rows : [...rows].reverse().slice(0, VISIBLE_RUNS);",
    ),
    Mutant(
        "S10",
        "invalid fields not marked",
        "src/analyze/NewAnalysis.tsx",
        "aria-invalid={problem !== null}",
        "aria-invalid={false}",
        count=6,
    ),
    Mutant(
        "S10",
        "refusal message outlives its cause",
        "src/analyze/NewAnalysis.tsx",
        "  }, [analysis, q, delta, qCount, deltaCount, budget, seed, strategy]);",
        "  }, []);",
    ),
    Mutant(
        "S11",
        "focus ring removed",
        "src/styles/workbench.css",
        None,
        "\n*:focus, *:focus-visible { outline: none !important; box-shadow: none !important; }\n",
    ),
    Mutant(
        "S12",
        "panel wider than a phone",
        "src/styles/workbench.css",
        None,
        "\n.panel { min-width: 700px; }\n",
    ),
    Mutant(
        "S13",
        "guide choice not stored",
        "src/guide/GuideProvider.tsx",
        'window.localStorage.setItem(STORAGE_KEY, value ? "on" : "off");',
        "void value;",
    ),
    Mutant(
        "S14",
        "determinism word",
        "src/guide/copy.ts",
        'deterministic: "Deterministic",',
        'deterministic: "Fixed result",',
    ),
    Mutant(
        "S15",
        "fixed line",
        "src/guide/copy.ts",
        "the model does no better than a grid.",
        "the model does better than a grid.",
    ),
    Mutant(
        "S15",
        "pose map ring",
        "src/adversary/PoseMap.tsx",
        '{ringAt && <circle className="pose-ring" data-first-violated',
        '{false && ringAt && <circle className="pose-ring" data-first-violated',
    ),
    Mutant(
        "S15",
        "recorded run after the bounds",
        "src/adversary/AdversaryPanel.tsx",
        "      {doc && <RecordedRun run={doc.recorded} />}\n"
        "      {doc && <BoundsSection doc={doc} />}\n",
        "      {doc && <BoundsSection doc={doc} />}\n"
        "      {doc && <RecordedRun run={doc.recorded} />}\n",
    ),
]


def refuse(message: str) -> NoReturn:
    """Print the reason and exit 2: the run could not be set up or judged, which is not a pass."""
    print(message, file=sys.stderr)
    sys.exit(2)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build() -> None:
    done = subprocess.run(
        ["npm", "run", "build"], cwd=WEB, capture_output=True, text=True, timeout=BUILD_TIMEOUT_S
    )
    if done.returncode != 0:
        refuse(
            f"!! npm run build failed (exit {done.returncode}):\n{done.stdout[-800:]}"
            f"\n{done.stderr[-800:]}"
        )


def run_story(story: str, python: str | None) -> tuple[int, str]:
    """Run one story, after the stories it needs, through the wrapper."""
    env = dict(os.environ, UI_ONLY=",".join([*NEEDS.get(story, []), story]))
    env.pop("UI_RECORD", None)
    if python:
        env["ARENA_PYTHON"] = python
    done = subprocess.run(
        [str(WRAPPER)],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        timeout=STORY_TIMEOUT_S,
    )
    return done.returncode, done.stdout + done.stderr


def failure_line(output: str, story: str) -> str | None:
    for line in output.splitlines():
        if line.startswith(f"!! FAIL {story} "):
            return line
    return None


def apply(mutant: Mutant, text: str) -> str:
    """The mutated text, or a SystemExit(2) when the anchor is not there exactly once."""
    label = f"{mutant.story} {mutant.name}"
    if mutant.old is None:
        mutated = text + mutant.new
    else:
        if text.count(mutant.old) != mutant.count:
            refuse(
                f"!! {label}: the anchor occurs {text.count(mutant.old)} times in "
                f"{mutant.path}, not {mutant.count}"
            )
        mutated = text.replace(mutant.old, mutant.new)
    if mutated == text:
        refuse(f"!! {label}: the mutation changes nothing")
    return mutated


def judge(mutant: Mutant, python: str | None, keep: Path) -> str:
    """Mutate, build, run the story, restore. Returns 'KILLED ...' or 'SURVIVED ...'."""
    label = f"{mutant.story} {mutant.name}"
    target = WEB / mutant.path
    shutil.copy2(target, keep)
    before = sha256(target)
    text = target.read_text(encoding="utf-8")
    mutated = apply(mutant, text)
    try:
        target.write_text(mutated, encoding="utf-8")
        if target.read_text(encoding="utf-8") != mutated:
            refuse(f"!! {label}: the file read back differs from the mutation")
        build()
        rc, out = run_story(mutant.story, python)
    finally:
        shutil.copy2(keep, target)
    if sha256(target) != before:
        refuse(f"!! {label}: the restored file differs from the original")
    line = failure_line(out, mutant.story)
    if rc == 1 and line:
        return f"KILLED   {label} :: {line[:200]}"
    if rc == 3:
        return f"SURVIVED {label}"
    refuse(f"!! {label}: the run could not be judged (exit {rc}):\n{out[-1500:]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--only", help="comma separated story ids, for example S02,S06")
    parser.add_argument("--python", help="the interpreter that has tolerance-arena installed")
    args = parser.parse_args()
    only = {item.strip() for item in args.only.split(",")} if args.only else set()
    unknown = only - {m.story for m in MUTANTS}
    if unknown:
        print(f"!! unknown story in --only: {sorted(unknown)}", file=sys.stderr)
        return 2
    chosen = [m for m in MUTANTS if not only or m.story in only]

    keep_dir = Path(tempfile.mkdtemp(prefix="ui-mutants."))
    results: list[str] = []
    try:
        # The unmutated page must pass every story first, so a red run never comes from a broken
        # baseline.
        build()
        for story in dict.fromkeys(m.story for m in chosen):
            rc, out = run_story(story, args.python)
            if rc != 3:
                refuse(f"!! baseline of {story} is not green (exit {rc}):\n{out[-1500:]}")
            print(f"baseline {story} green", flush=True)
        for index, mutant in enumerate(chosen):
            result = judge(mutant, args.python, keep_dir / f"{index}.pristine")
            results.append(result)
            print(result, flush=True)
    finally:
        shutil.rmtree(keep_dir, ignore_errors=True)
        build()
    killed = [r for r in results if r.startswith("KILLED")]
    print(
        f"{len(killed)} of {len(chosen)} mutants killed; web/dist rebuilt from the restored source"
    )
    for result in results:
        if result.startswith("SURVIVED"):
            print(f"!! {result}", file=sys.stderr)
    return 0 if len(killed) == len(chosen) else 1


if __name__ == "__main__":
    sys.exit(main())
