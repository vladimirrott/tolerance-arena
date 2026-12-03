# SPDX-License-Identifier: EUPL-1.2
"""Run the walk of ``docs/bring-your-own-step.md`` through the command line (issue 55).

``run_walk`` copies the sample folder into an empty directory and runs every command of the page
there as ``python -m tolerance_arena.cli ...`` in its own process, the way a reader runs ``arena``
from a clean checkout. It returns the exit status and the printed lines of each command.

``python tests/assembly/byos_walk.py --record`` runs the walk and writes the transcript that the
fast test compares with the page (``tests/data/byos_walk.json``). The native test runs the walk
again and compares it with that transcript, so the page cannot drift from the runs.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
GOLDEN = ROOT / "tests" / "data" / "byos_walk.json"
DOC = ROOT / "docs" / "bring-your-own-step.md"
SAMPLE_DIR = "assets/step-samples"
NAMES = ("latch-hook", "drawer-carriage")
RUN_DIR = "runs/byos"
REFUSAL_DIR = f"{RUN_DIR}/refusals"
AGREEMENT_MM = 0.02  # kernel against the sampled truth of issue 56, as in the pipeline test
SEARCH_TIMEOUT_S = 1200
STEP_TIMEOUT_S = 600
SCHEMA_VERSION = 1

# What changes from one run to the next. The page names each of these.
VARYING = {
    "latency_s": "the wall time of a search",
    "glb sha256": "the digest of each exported glTF file",
}

_FINDING = re.compile(r"^  q=(\S+) delta_mm=(\S+) native_gap_mm=(\S+) verdict=violated$")


@dataclass(frozen=True)
class Step:
    """One command: the program (``arena`` or ``python``), its arguments, its status and lines."""

    name: str
    program: str
    argv: tuple[str, ...]
    exit_code: int
    stdout: tuple[str, ...]
    stderr: tuple[str, ...]

    @property
    def command(self) -> str:
        """The command line as the page shows it after the ``$``."""
        return " ".join((self.program, *self.argv))

    def printed(self) -> tuple[str, ...]:
        """What a terminal shows: the standard output lines, then the standard error lines."""
        return self.stdout + self.stderr

    def document(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "program": self.program,
            "argv": list(self.argv),
            "exit_code": self.exit_code,
            "stdout": list(self.stdout),
            "stderr": list(self.stderr),
        }

    @staticmethod
    def from_document(document: dict[str, Any]) -> Step:
        return Step(
            document["name"],
            document["program"],
            tuple(document["argv"]),
            document["exit_code"],
            tuple(document["stdout"]),
            tuple(document["stderr"]),
        )


@dataclass(frozen=True)
class Edit:
    """A change to a copy of a sidecar: replace one text, or append one line."""

    kind: str
    old: str
    new: str


@dataclass(frozen=True)
class Refusal:
    """A sidecar that ``arena assembly validate`` refuses, made by one edit of a sample copy."""

    name: str
    edit: Edit

    def path(self) -> str:
        return f"{REFUSAL_DIR}/{self.name}.assembly.yaml"


def sample_sidecar(name: str) -> str:
    return f"{SAMPLE_DIR}/{name}.assembly.yaml"


def sample_step(name: str) -> str:
    return f"{SAMPLE_DIR}/{name}.step"


def step_digest(root: Path, name: str) -> str:
    return hashlib.sha256((root / sample_step(name)).read_bytes()).hexdigest()


def refusals(root: Path = ROOT) -> tuple[Refusal, ...]:
    """The edits of the latch-hook sidecar that the page shows being refused."""
    short = step_digest(root, "latch-hook")[:8]
    return (
        Refusal("bad-hash", Edit("replace", f"sha256: {short}", "sha256: 00000000")),
        Refusal("bad-solid", Edit("replace", "solid: striker", "solid: gear")),
        Refusal("datums", Edit("append", "", "datums: []")),
        Refusal("flatness", Edit("replace", "type: minimum_clearance", "type: flatness")),
        Refusal(
            "three-parts",
            Edit("replace", "parts: [arm, striker]", "parts: [arm, striker, striker]"),
        ),
    )


EDITED_SIDECAR = f"{REFUSAL_DIR}/edited.assembly.yaml"
EDITED_LINE = "# edited"

NESTED_FILE = "nested.py"
NESTED_STEP = f"{RUN_DIR}/nested.step"
NESTED_SNIPPET = f"""from pathlib import Path

from build123d import Box, Compound, Location, export_step, import_step

Path("{RUN_DIR}").mkdir(parents=True, exist_ok=True)
inner = Box(10, 10, 10)
inner.label = "inner"
sub = Compound(children=[inner], label="sub")
sub.location = Location((100, 0, 0))
export_step(Compound(children=[sub], label="top"), "{NESTED_STEP}", timestamp="2026-01-01T00:00:00")
box = import_step("{NESTED_STEP}").bounding_box()
print(f"build123d import_step, x from {{box.min.X:g}} to {{box.max.X:g}}")
"""


def apply_edit(text: str, edit: Edit) -> str:
    if edit.kind == "append":
        return text + edit.new + "\n"
    assert edit.old in text, f"{edit.old!r} is not in the sidecar"
    return text.replace(edit.old, edit.new)


def truth(root: Path, name: str) -> dict[str, Any]:
    document = json.loads((root / SAMPLE_DIR / f"{name}.truth.json").read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def environment_for(home: Path) -> dict[str, str]:
    """A small environment: no credential, no user configuration."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "PYTHONPATH": str(SRC),
        "PYTHONDONTWRITEBYTECODE": "1",
        "LANG": "C.UTF-8",
    }


def run_program(
    work: Path, name: str, program: str, argv: tuple[str, ...], timeout_s: int = STEP_TIMEOUT_S
) -> Step:
    """Run ``arena`` or ``python`` with ``argv`` inside ``work``; keep the status and the lines.

    ``arena`` runs as ``python -m tolerance_arena.cli``, the function the console script calls.
    """
    home = work / ".home"
    home.mkdir(exist_ok=True)
    launch = ["-m", "tolerance_arena.cli"] if program == "arena" else []
    done = subprocess.run(
        [sys.executable, *launch, *argv],
        cwd=work,
        env=environment_for(home),
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    return Step(
        name,
        program,
        argv,
        done.returncode,
        tuple(done.stdout.splitlines()),
        tuple(done.stderr.splitlines()),
    )


def run_arena(
    work: Path, name: str, argv: tuple[str, ...], timeout_s: int = STEP_TIMEOUT_S
) -> Step:
    return run_program(work, name, "arena", argv, timeout_s)


def finding_pose(search: Step) -> tuple[str, str]:
    """The ``q`` and ``delta_mm`` text of the lowest finding a search printed."""
    found = [m.groups() for line in search.stdout if (m := _FINDING.match(line))]
    assert found, f"the search printed no violated finding: {search.stdout}"
    q, delta, _ = min(found, key=lambda item: float(item[2]))
    return q, delta


def sample_steps(work: Path, name: str) -> list[Step]:
    """The walk of one sample: inspect to export, in the order of the page."""
    document = truth(work, name)
    sidecar = sample_sidecar(name)
    planted = document["planted"]
    low, _ = document["joint"]["range"]
    adverse = repr(float(planted["delta_mm"]))
    bundle = f"{RUN_DIR}/{name}"
    steps = [
        run_arena(work, "inspect", ("assembly", "inspect", sample_step(name))),
        run_arena(work, "validate", ("assembly", "validate", sidecar)),
        run_arena(
            work,
            "verify-nominal",
            ("assembly", "verify", "--sidecar", sidecar, "--q", repr(float(low)), "--delta-mm=0"),
        ),
        run_arena(
            work,
            "verify-planted",
            (
                "assembly",
                "verify",
                "--sidecar",
                sidecar,
                "--q",
                repr(float(planted["joint_value"])),
                f"--delta-mm={adverse}",
            ),
        ),  # fmt: skip
        run_arena(
            work,
            "sweep",
            (
                "assembly",
                "sweep",
                "--sidecar",
                sidecar,
                "--four-point",
                f"--delta-values={adverse}",
            ),
        ),
    ]
    search = run_arena(
        work,
        "search",
        ("assembly", "search", "--sidecar", sidecar, "--output", bundle),
        SEARCH_TIMEOUT_S,
    )
    steps.append(search)
    q, delta = finding_pose(search)
    steps += [
        run_arena(work, "replay", ("assembly", "replay", bundle)),
        run_arena(work, "report", ("assembly", "report", bundle)),
        run_arena(
            work,
            "export",
            (
                "assembly",
                "export-meshes",
                "--sidecar",
                sidecar,
                "--q",
                q,
                f"--delta-mm={delta}",
                "--output",
                f"{bundle}-pose",
            ),
        ),  # fmt: skip
    ]
    return steps


def refusal_steps(work: Path) -> list[Step]:
    """The commands the page lists as refused, each on a copy or with an out-of-range value."""
    folder = work / REFUSAL_DIR
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(work / sample_step("latch-hook"), folder / "latch-hook.step")
    original = (work / sample_sidecar("latch-hook")).read_text(encoding="utf-8")
    steps: list[Step] = []
    for case in refusals(work):
        target = work / case.path()
        target.write_text(apply_edit(original, case.edit), encoding="utf-8")
        steps.append(run_arena(work, case.name, ("assembly", "validate", case.path())))
    sidecar = sample_sidecar("latch-hook")
    steps.append(
        run_arena(
            work,
            "pose-out-of-range",
            ("assembly", "verify", "--sidecar", sidecar, "--q", "45", "--delta-mm=0"),
        )
    )
    steps.append(run_arena(work, "sweep-without-grid", ("assembly", "sweep", "--sidecar", sidecar)))
    (work / EDITED_SIDECAR).write_text(original + EDITED_LINE + "\n", encoding="utf-8")
    steps.append(
        run_arena(
            work,
            "replay-edited-sidecar",
            ("assembly", "replay", f"{RUN_DIR}/latch-hook", "--sidecar", EDITED_SIDECAR),
        )
    )
    return steps


def limit_steps(work: Path) -> list[Step]:
    """A STEP file with one placed sub-assembly: what ``inspect`` reports for it."""
    (work / NESTED_FILE).write_text(NESTED_SNIPPET, encoding="utf-8")
    return [
        run_program(work, "nested-write", "python", (NESTED_FILE,)),
        run_arena(work, "nested-inspect", ("assembly", "inspect", NESTED_STEP)),
    ]


def run_walk(work: Path) -> dict[str, list[Step]]:
    """Copy the sample folder into ``work``, run the whole walk there and return every step."""
    target = work / SAMPLE_DIR
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(ROOT / SAMPLE_DIR, target)
    walk = {name: sample_steps(work, name) for name in NAMES}
    walk["refusals"] = refusal_steps(work)
    walk["limits"] = limit_steps(work)
    return walk


def recorded_with() -> dict[str, str]:
    packages = ("build123d", "cadquery-ocp-novtk", "tolerance-arena")
    return {
        "python": ".".join(str(part) for part in sys.version_info[:3]),
        **{name: importlib.metadata.version(name) for name in packages},
    }


def transcript(walk: dict[str, list[Step]], recorded_on: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "recorded_on": recorded_on,
        "recorded_with": recorded_with(),
        "varying": VARYING,
        "walk": {key: [step.document() for step in steps] for key, steps in walk.items()},
    }


def load_transcript() -> dict[str, Any]:
    document = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def recorded_steps(document: dict[str, Any] | None = None) -> dict[str, list[Step]]:
    document = document if document is not None else load_transcript()
    return {
        key: [Step.from_document(item) for item in steps] for key, steps in document["walk"].items()
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help=f"write {GOLDEN.relative_to(ROOT)}")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory(prefix="byos-") as scratch:
        walk = run_walk(Path(scratch))
    document = transcript(walk, date.today().isoformat())
    text = json.dumps(document, indent=2) + "\n"
    if args.record:
        GOLDEN.write_text(text, encoding="utf-8")
        print(f"wrote {GOLDEN.relative_to(ROOT)}")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
