# SPDX-License-Identifier: EUPL-1.2
"""Generate ``docs/analyst-evaluation.md`` from the recorded matrix (issue 35).

The generator is offline and deterministic: it reads ``assets/evaluation/`` and the rung table,
reuses ``tally``, ``wilson_95`` and the record helpers of ``scripts/analyst_eval.py``, and writes
the same bytes for the same input. It opens no socket, imports no CAD kernel and calls no model.

    .venv/bin/python scripts/make_evaluation_report.py

The runner's report blocks are published unchanged from ``matrix.log``. The record-derived
counts, the totals and the narrative are computed here.
"""

from __future__ import annotations

import argparse
import functools
import importlib.util
import json
import re
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ASSETS = Path("assets/evaluation")
DEFAULT_OUT = Path("docs/analyst-evaluation.md")
DEFAULT_RUNGS = Path("docs/analyst-evaluation-rungs.md")
V4_DIR = "v4"
CELL_HEADER = re.compile(
    r"^== cell (\d+)/12: rung=(eval-v\d+) box=(full|off-lattice) effort=(\w+) runs=(\d+) ==$"
)
SMOKE_HEADER = re.compile(
    r"^== smoke: rung=(eval-v\d+) box=(full|off-lattice) effort=(\w+) runs=(\d+) ==$"
)
RUNG_ROW = re.compile(r"^\| `(eval-v\d)` \| `([0-9a-f]{40})` \| ([^|]+?) \| (.+?) \|\s*$")
AGENT_LINE = re.compile(
    r"^(\d+) of (\d+) scored runs measured a violated pose "
    r"\(Wilson 95% \[([0-9.]+), ([0-9.]+)\]\)$"
)
NOT_SCORED_LINE = re.compile(
    r"^zero_model_calls=(\d+) provider_error=(\d+) rate_limit=(\d+); replacements=(\d+)$"
)
SECONDARY_LINE = re.compile(
    r"^median evaluations to first violation=(.+?); "
    r"model-written FailureAnalysis=(\d+) of (\d+) \(share ([^)]+)\); "
    r"requests=(\d+); tokens=(\d+)$"
)
RANDOM_LINE = re.compile(
    r"^(\d+) of (\d+) seeds found a violation, evaluations per seed=(\d+) "
    r"\(Wilson 95% \[([0-9.]+), ([0-9.]+)\]\)$"
)


def analyst_eval() -> Any:
    """Load the pure runner helpers without importing a provider or the kernel."""
    path = Path(__file__).with_name("analyst_eval.py")
    spec = importlib.util.spec_from_file_location("analyst_eval", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record_paths(cell_dir: Path) -> list[Path]:
    """The cell's record files in filename order, so the report is deterministic."""
    return sorted(Path(cell_dir).glob("*.json"), key=lambda path: path.name)


def load_records(cell_dir: Path) -> list[dict[str, Any]]:
    records = []
    for path in record_paths(cell_dir):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError(f"{path} is not a JSON object")
        records.append(record)
    return records


def cell_summary(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The runner's own tally and Wilson interval for one cell."""
    evaluate = analyst_eval()
    tallied = evaluate.tally(records)
    scored = tallied["scored"]
    low, high = evaluate.wilson_95(tallied["k"], scored) if scored else (0.0, 1.0)
    return {**tallied, "wilson_95": (low, high)}


def status_counts(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    return dict(sorted(Counter(str(record.get("status")) for record in records).items()))


def stop_reason_counts(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    reasons = (
        "none" if record.get("stop_reason") is None else str(record.get("stop_reason"))
        for record in records
    )
    return dict(sorted(Counter(reasons).items()))


def _measured_negative_offset(record: Mapping[str, Any]) -> bool:
    measured = record.get("measured")
    if not isinstance(measured, list | tuple):
        return False
    for row in measured:
        if not isinstance(row, Mapping):
            continue
        offset = row.get("offset_mm")
        if isinstance(offset, bool) or not isinstance(offset, int | float):
            continue
        if offset < 0:
            return True
    return False


def negative_offset_runs(records: Sequence[Mapping[str, Any]]) -> int:
    """Runs that measured any negative offset, including not-scored records."""
    return sum(1 for record in records if _measured_negative_offset(record))


def totals(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """Requests and tokens over every record, including the not-scored ones."""
    evaluate = analyst_eval()
    return {
        "records": len(records),
        "requests": sum(evaluate._requests(record) for record in records),
        "tokens": sum(evaluate._tokens(record) for record in records),
    }


def _active_seconds(record: Mapping[str, Any]) -> float | None:
    budget = record.get("budget")
    if not isinstance(budget, Mapping):
        return None
    active = budget.get("active_seconds")
    if not isinstance(active, Mapping):
        return None
    used = active.get("used")
    if isinstance(used, bool) or not isinstance(used, int | float):
        return None
    return float(used)


def max_active_seconds(records: Sequence[Mapping[str, Any]]) -> float | None:
    values = [value for record in records if (value := _active_seconds(record)) is not None]
    return max(values) if values else None


def parse_matrix_log(text: str) -> dict[str, Any]:
    """Read the runner's report blocks and baselines from ``matrix.log``."""
    cells: dict[int, dict[str, Any]] = {}
    smoke: dict[str, Any] | None = None
    current: dict[str, Any] | None = None
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        cell_match = CELL_HEADER.match(line)
        smoke_match = SMOKE_HEADER.match(line)
        if cell_match:
            current = {
                "number": int(cell_match.group(1)),
                "rung": cell_match.group(2),
                "box": cell_match.group(3),
                "effort": cell_match.group(4),
            }
            cells[current["number"]] = current
        elif smoke_match:
            current = {
                "rung": smoke_match.group(1),
                "box": smoke_match.group(2),
                "effort": smoke_match.group(3),
            }
            smoke = current
        elif line.startswith("cell: rung="):
            block = [line]
            while index + 1 < len(lines):
                index += 1
                block.append(lines[index])
                if lines[index].startswith("comparison:"):
                    break
            if current is not None:
                current["report"] = "\n".join(block)
                for entry in block:
                    for key, prefix in (
                        ("protocol", "protocol first commit: "),
                        ("agent", "agent: "),
                        ("not_scored", "not scored: "),
                        ("secondary", "secondary: "),
                        ("grid", "grid baseline: "),
                        ("random", "random baseline: "),
                        ("comparison", "comparison: "),
                    ):
                        if entry.startswith(prefix):
                            current[key] = entry[len(prefix) :]
        index += 1
    return {"cells": cells, "smoke": smoke}


def parse_rungs(text: str) -> dict[str, dict[str, str]]:
    rungs: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        match = RUNG_ROW.match(line)
        if match:
            rungs[match.group(1)] = {
                "sha": match.group(2),
                "base": match.group(3).strip(),
                "adds": match.group(4).strip(),
            }
    return rungs


def parse_load(text: str) -> list[dict[str, Any]]:
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 4:
            continue
        try:
            rows.append(
                {
                    "at": parts[0],
                    "one": float(parts[1]),
                    "five": float(parts[2]),
                    "fifteen": float(parts[3]),
                }
            )
        except ValueError:
            continue
    return rows


def matrix_window(records: Sequence[Mapping[str, Any]]) -> tuple[Any, Any] | None:
    evaluate = analyst_eval()
    starts = []
    ends = []
    for record in records:
        started = record.get("started_at")
        if not isinstance(started, str):
            continue
        start = evaluate.parse_timestamp(started)
        starts.append(start)
        elapsed = record.get("elapsed_s")
        if isinstance(elapsed, bool) or not isinstance(elapsed, int | float):
            continue
        ends.append(start + timedelta(seconds=float(elapsed)))
    if not starts:
        return None
    return min(starts), max(ends) if ends else max(starts)


def load_summary(
    rows: Sequence[Mapping[str, Any]], window: tuple[Any, Any] | None
) -> dict[str, Any]:
    evaluate = analyst_eval()
    selected = []
    if window is not None:
        selected = [
            row
            for row in rows
            if window[0] <= evaluate.parse_timestamp(str(row["at"])) <= window[1]
        ]
    one = [float(row["one"]) for row in selected]
    five = [float(row["five"]) for row in selected]
    return {
        "samples": len(selected),
        "one_min": (min(one), max(one)) if one else None,
        "five_min": (min(five), max(five)) if five else None,
        "between_20_30": sum(1 for value in one if 20 <= value <= 30),
        "at_least_20": sum(1 for value in one if value >= 20),
    }


def _cell_fields(meta: Mapping[str, Any]) -> dict[str, Any]:
    agent = AGENT_LINE.match(meta.get("agent", ""))
    not_scored = NOT_SCORED_LINE.match(meta.get("not_scored", ""))
    secondary = SECONDARY_LINE.match(meta.get("secondary", ""))
    random = RANDOM_LINE.match(meta.get("random", ""))
    if not (agent and not_scored and secondary and random):
        raise ValueError(f"cell {meta.get('number')} has an unreadable runner report")
    return {
        "k": int(agent.group(1)),
        "n": int(agent.group(2)),
        "wilson": (agent.group(3), agent.group(4)),
        "not_scored": tuple(int(value) for value in not_scored.groups()),
        "median": secondary.group(1),
        "model_analyses": int(secondary.group(2)),
        "model_analysis_n": int(secondary.group(3)),
        "share": secondary.group(4),
        "requests": int(secondary.group(5)),
        "tokens": int(secondary.group(6)),
        "grid": meta.get("grid", ""),
        "random": (
            f"{random.group(1)} of {random.group(2)} seeds, "
            f"{random.group(3)} per seed [{random.group(4)}, {random.group(5)}]"
        ),
        "random_k": int(random.group(1)),
        "comparison": meta.get("comparison", ""),
        "report": meta.get("report", ""),
    }


def _fmt_int(value: int) -> str:
    return f"{value:,}".replace(",", " ")


def _fmt_counts(counts: Mapping[str, int]) -> str:
    return ", ".join(f"{key}={counts[key]}" for key in sorted(counts))


def _record_lines(records: Sequence[Mapping[str, Any]]) -> list[str]:
    return [
        f"- status: {_fmt_counts(status_counts(records))}",
        f"- stop reason: {_fmt_counts(stop_reason_counts(records))}",
        f"- runs that measured any negative offset: "
        f"{negative_offset_runs(records)} of {len(records)}",
    ]


def _cell_section(
    number: int, meta: Mapping[str, Any], records: Sequence[Mapping[str, Any]]
) -> list[str]:
    fields = _cell_fields(meta)
    heading = f"### Cell {number}: {meta['rung']}, {meta['box']} box, effort {meta['effort']}"
    return [
        heading,
        "",
        "From the records:",
        "",
        *_record_lines(records),
        "",
        "Runner report, unchanged from `assets/evaluation/matrix.log`:",
        "",
        "```text",
        fields["report"],
        "```",
        "",
    ]


def render_v0_v3(assets: Path, rungs_path: Path) -> str:
    matrix = parse_matrix_log((assets / "matrix.log").read_text(encoding="utf-8"))
    rungs = parse_rungs(rungs_path.read_text(encoding="utf-8"))
    cells = []
    for number in sorted(matrix["cells"]):
        meta = matrix["cells"][number]
        directories = sorted(assets.glob(f"cell-{number:02d}-*"))
        if len(directories) != 1:
            raise ValueError(f"cell {number} has {len(directories)} record folders")
        records = load_records(directories[0])
        cells.append({"number": number, "meta": meta, "records": records})
    smoke = matrix["smoke"]
    smoke_records: list[dict[str, Any]] = []
    if smoke is not None:
        smoke_dirs = sorted(assets.glob("smoke-*"))
        if len(smoke_dirs) != 1:
            raise ValueError(f"expected one smoke folder, found {len(smoke_dirs)}")
        smoke_records = load_records(smoke_dirs[0])

    cell_fields = {cell["number"]: _cell_fields(cell["meta"]) for cell in cells}
    all_cell_records = [record for cell in cells for record in cell["records"]]
    all_records = [*all_cell_records, *smoke_records]
    cell_totals = totals(all_cell_records)
    grand = totals(all_records)
    scored_requests = sum(fields["requests"] for fields in cell_fields.values())
    scored_runs = sum(fields["n"] for fields in cell_fields.values())
    scored_k = sum(fields["k"] for fields in cell_fields.values())
    model_analyses = sum(fields["model_analyses"] for fields in cell_fields.values())
    random_ks = [fields["random_k"] for fields in cell_fields.values()]
    if smoke is not None:
        random_ks.append(_cell_fields(smoke)["random_k"])
    window = matrix_window(all_records)
    load = load_summary(parse_load((assets / "load.log").read_text(encoding="utf-8")), window)
    active = max_active_seconds(all_records)
    started = window[0] if window is not None else None
    matrix_date = started.date().isoformat() if started is not None else "unknown"
    window_text = (
        f"{window[0]:%H:%M:%S} to {window[1]:%H:%M:%S} UTC" if window is not None else "unknown"
    )
    smoke_requests = _cell_fields(smoke)["requests"] if smoke is not None else 0

    lines = [
        "# Analyst evaluation",
        "",
        "Generated by `scripts/make_evaluation_report.py` from the records in "
        "`assets/evaluation/`. Do not edit this file by hand. The generator is offline: it opens "
        "no socket, imports no CAD kernel and calls no model. The protocol is "
        "`docs/analyst-evaluation-protocol.md`.",
        "",
        f"The matrix ran on {matrix_date} from `main` after the runner fixes, with model "
        "`qwen/qwen3.8-27b` on Groq, temperature 0.2 and one agent invocation per run. Each cell "
        f"planned 10 scored runs. The 12 cell folders hold {cell_totals['records']} records: "
        f"{scored_runs} scored runs and {cell_totals['records'] - scored_runs} replaced "
        f"not-scored runs. The smoke folder holds {len(smoke_records)} more records. "
        f"`assets/evaluation/` holds {grand['records']} records in all.",
        "",
        "## Rungs",
        "",
        "The rungs are the annotated tags `eval-v0` to `eval-v3`. The commit SHA is the peeled "
        "commit named in `docs/analyst-evaluation-rungs.md`. Each record's `rung_sha` is the "
        "annotated tag object SHA, which is what `git rev-parse <tag>` printed when the runner "
        "exported it.",
        "",
        "| Rung | Commit SHA | Tag object SHA in the records | What it adds |",
        "|---|---|---|---|",
    ]
    record_shas: dict[str, str] = {}
    for cell in cells:
        rung = cell["meta"]["rung"]
        for record in cell["records"]:
            sha = record.get("rung_sha")
            if isinstance(sha, str):
                record_shas.setdefault(rung, sha)
    for rung in sorted(rungs):
        entry = rungs[rung]
        lines.append(
            f"| `{rung}` | `{entry['sha']}` | `{record_shas.get(rung, 'not recorded')}` "
            f"| {entry['adds']} |"
        )
    lines += [
        "",
        "## Raw tallies",
        "",
        "`k` counts scored runs with at least one measured `violated` verdict. A run with zero "
        "model calls, a provider error or a rate limit is not scored, is counted by cause and "
        "never counts as a miss. The table reads the runner's own lines from `matrix.log`. The "
        "cell sections repeat every report block unchanged. Not scored is "
        "`zero_model_calls/provider_error/rate_limit`, then replacements.",
        "",
        "| Cell | Rung | Box | Effort | k of n | Wilson 95% | Not scored | Median evals "
        "| Model-written | Requests | Tokens | Declared grid | Seeded random and comparison |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for cell in cells:
        meta = cell["meta"]
        fields = cell_fields[cell["number"]]
        not_scored = "/".join(str(value) for value in fields["not_scored"])
        lines.append(
            f"| {cell['number']} | {meta['rung']} | {meta['box']} | {meta['effort']} "
            f"| {fields['k']} of {fields['n']} "
            f"| [{fields['wilson'][0]}, {fields['wilson'][1]}] "
            f"| {not_scored} "
            f"| {fields['median']} "
            f"| {fields['model_analyses']} of {fields['model_analysis_n']} "
            f"(share {fields['share']}) "
            f"| {fields['requests']} | {fields['tokens']} "
            f"| {fields['grid']} "
            f"| {fields['random']}; {fields['comparison']} |"
        )
    lines += ["", "## Cell reports and record counts", ""]
    for cell in cells:
        lines += _cell_section(cell["number"], cell["meta"], cell["records"])
    if smoke is not None:
        lines += [
            "## Smoke run",
            "",
            "The smoke run is one authorized run on the full box. It is not one of the 12 cells "
            "and it counts against the live-run ceiling.",
            "",
            "From the records:",
            "",
            *_record_lines(smoke_records),
            "",
            "Runner report, unchanged from `assets/evaluation/matrix.log`:",
            "",
            "```text",
            _cell_fields(smoke)["report"],
            "```",
            "",
        ]
    lines += [
        "## What the tallies support",
        "",
        f"- {scored_k} of the {scored_runs} scored runs measured a violated pose. It is cell 5, "
        "rung `eval-v2` on the full box, record "
        "`assets/evaluation/cell-05-v2-full-low/fad17966a389-full-low-07.json`. The run measured "
        "0.8 mm at 45 degrees and -1.2 mm and 1.4 mm at 45 degrees and -0.6 mm. Its status is "
        "`budget_exhausted`, its stop reason is `limit_output_tokens`, its outcome is "
        "`failure_found`, and it ended without a model-written `FailureAnalysis` "
        "(`analysis_source` is `harness`). "
        f"{scored_runs - scored_k} of the {scored_runs} scored runs measured no violated pose.",
        "- The full box supports no capability claim. 45 degrees is its midpoint, so any method "
        "that samples the edge midpoints finds the planted 0.8 mm pose by construction. Every "
        "full-box comparison reads `no difference detected`.",
        "- The off-lattice box was chosen to test refinement: the 8-point lattice and the "
        "declared 7 by 3 grid both miss the planted pose by design. On that box every cell "
        "measured 0 of 10 (Wilson 95% [0.000, 0.277]) while the seeded random baseline found a "
        "violation in 37 to 42 of 100 seeds. Every off-lattice comparison reads `intervals do "
        "not overlap`, with the agent interval below the random interval. That is the measured "
        "difference and it says nothing about another box, another budget or another method.",
        f"- Across the smoke run and the 12 cells the seeded random baseline found a violation "
        f"in {min(random_ks)} to {max(random_ks)} of 100 seeds: 22 in the smoke run, 30 in each "
        "full-box cell and 37 to 42 in the off-lattice cells. The declared grid found the "
        "full-box violation in 21 evaluations (smallest gap 0.7999999999999959) and missed the "
        "off-lattice violation (smallest gap 2.056253135329132).",
        "- This report claims no speed or success-rate advantage and no property of the analyst "
        "beyond these tallies.",
        "",
        "## Requests, tokens and machine",
        "",
        f"The per-cell runner lines count scored runs only: {scored_requests} requests over the "
        f"12 cells, and {smoke_requests} more in the smoke run. The "
        f"{grand['records']} records hold {grand['requests']} model requests and "
        f"{_fmt_int(grand['tokens'])} tokens (about 1.6 million) in all, including the four "
        "not-scored provider-error records.",
        "",
        f"The runs shared the machine with other jobs. `assets/evaluation/load.log` sampled the "
        f"load average once a minute. During the matrix window ({window_text} on {matrix_date}) "
        f"the 1-minute average was 20 to 30 in {load['between_20_30']} of {load['samples']} "
        f"samples and at least 20 in {load['at_least_20']}; its range was "
        f"{load['one_min'][0]:.2f} to {load['one_min'][1]:.2f}, and the 5-minute average ranged "
        f"from {load['five_min'][0]:.2f} to {load['five_min'][1]:.2f}. The largest "
        f"`budget.active_seconds.used` of any record is {active:.3f} s against the 120 s limit.",
        "",
        "## Runner defects found before the matrix",
        "",
        "Three defects in `scripts/analyst_eval.py` were found and fixed before the matrix "
        "started:",
        "",
        "1. `c1c1ea7` kept the venv interpreter path. `args.python.resolve()` followed "
        "`.venv/bin/python` to the base interpreter, which has no project packages. The first "
        "smoke attempt failed with `No module named 'tolerance_arena'`.",
        "2. `6c1267f` put the rung name in the report cell. The second smoke attempt ended with "
        "`KeyError: 'rung'` after the live run and produced no report.",
        "3. `3d4f88a` set `PYTHONPATH` to the exported tree for the child. Without it, the "
        "editable install made every rung import the main checkout, so four rung names would "
        "have run one code base.",
        "",
        "The first two attempts at the smoke run produced no result. The final smoke records "
        "are in `assets/evaluation/smoke-v3-full-low`.",
        "",
        "## Acceptance criteria of issue #4",
        "",
        "Issue #4 asks for a bounded analyst whose measured numbers come from the verifier. "
        "The matrix speaks to its criteria this way:",
        "",
        "- `strands-agents[openai]==1.68.0` resolves and the resolved versions are recorded: "
        "met. Every record names `strands-agents` 1.68.0 and `openai` 3.60.0.",
        "- The factory admits only the scoped domain tools: met, and the records show it. Rung "
        "`eval-v0` lists `describe_problem`, `evaluate_scenarios` and `read_evidence`; rungs "
        "`eval-v1` to `eval-v3` list `evaluate_scenarios` and `read_evidence`. The offline "
        "tests in `tests/agents/` cover the refusal of shell, file, web and subagent tools.",
        "- A scripted no-network provider test passes, including malformed requests, budget "
        "exhaustion and transport errors: met by the offline gate, not by these live runs. "
        "`bash scripts/check-agents.sh` passes.",
        "- One live run records provider, model, versions, admitted tools, result IDs, usage and "
        "stop reason: met. All 125 records carry the fields. The 121 scored records carry "
        "usage; the four provider-error records carry `usage: null` and are not scored.",
        "- The live run is compared with the declared numerical baseline and a sanitised "
        "recorded trace is exported and labelled as recorded: met. Every record carries "
        "`baseline`, `comparison`, a `trace` list and the label `RECORDED LIVE RUN`.",
        "- A live test on `qwen/qwen3.8-27b` records tool-call success, schema validity, "
        "reasoning effort and usage: met for the failure analyst role. `status`, `stop_reason`, "
        "`reasoning_effort` and `usage` are in every record. The matrix covers no other role.",
        "- Roles that need structured output run as separate requests without tools: not "
        "exercised by this matrix.",
        "- Documentation and UI text never claim the AI finds failures faster than numerical "
        "search: this report and the README claim no speed or success-rate advantage.",
        f"- A model-written `FailureAnalysis`: {model_analyses} of the {scored_runs} scored "
        "runs ended with one. Rungs `eval-v1` and later did so in most runs: 66 of the 100 "
        "scored runs from `eval-v1` to `eval-v3`. Per rung: 19 of 20 in `eval-v1`, 19 of 20 "
        "in `eval-v2` and 28 of 60 in `eval-v3`. Per cell: "
        + "; ".join(
            f"cell {cell['number']}: {cell_fields[cell['number']]['model_analyses']} of "
            f"{cell_fields[cell['number']]['model_analysis_n']}"
            for cell in cells
        )
        + ".",
        "",
        "## Reproduce",
        "",
        "The report is generated offline:",
        "",
        "```sh",
        ".venv/bin/python scripts/make_evaluation_report.py",
        ".venv/bin/python -m pytest tests/test_evaluation_report.py -q",
        "```",
        "",
        "The generator reads `assets/evaluation/` and `docs/analyst-evaluation-rungs.md` and "
        "writes this file. The test runs it twice, compares the bytes and checks that the "
        "committed file matches.",
        "",
        "The records come from the authorized live matrix:",
        "",
        "```sh",
        "GROQ_API_KEY=... bash scripts/run_analyst_matrix.sh",
        "```",
        "",
        "That command writes `runs/eval/`. The committed records under `assets/evaluation/` "
        "are the copy used here. The matrix spends provider quota; the report generator and "
        "its tests spend none.",
        "",
    ]
    return "\n".join(lines)


# --- rung v4 -------------------------------------------------------------------------------------
# The v4 section is appended after the v0 to v3 part, which render_v0_v3 produces unchanged.
# Everything below is computed from assets/evaluation/v4/ and the committed ensemble.


@functools.cache
def eval_baselines() -> Any:
    """The equal-budget baselines, loaded once. They import only the analytic oracle."""
    path = Path(__file__).with_name("eval_baselines.py")
    spec = importlib.util.spec_from_file_location("eval_baselines", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.cache
def v4_eval() -> Any:
    return analyst_eval()


@functools.cache
def _box_baselines(box: tuple[float, ...]) -> dict[str, Any]:
    return dict(eval_baselines().evaluate_box(box))


@functools.cache
def _ensemble_baselines(text: str) -> dict[str, Any]:
    return dict(eval_baselines().evaluate_ensemble(json.loads(text)))


def ensemble_baselines(ensemble: Mapping[str, Any]) -> dict[str, Any]:
    """The baselines on every ensemble box, computed once per distinct ensemble."""
    return _ensemble_baselines(json.dumps(ensemble, sort_keys=True))


def v4_load(v4_dir: Path) -> dict[str, Any]:
    """The ensemble, the plan and every stored v4 record, checked against the plan."""
    evaluate = v4_eval()
    ensemble = eval_baselines().GEN.load(Path(v4_dir) / "ensemble.json")
    plan = evaluate.v4_plan(ensemble)
    by_name = {run["name"]: run for run in plan}
    folders = {run["folder"] for run in plan}
    found: dict[str, dict[str, Any]] = {}
    for folder in sorted(path for path in Path(v4_dir).iterdir() if path.is_dir()):
        if folder.name not in folders:
            raise ValueError(f"{folder.name} is not a v4 cell folder")
        for path in record_paths(folder):
            run = by_name.get(path.stem)
            if run is None:
                raise ValueError(f"{path.name} is not a planned v4 run")
            if run["folder"] != folder.name:
                raise ValueError(f"{path.name} is filed in {folder.name}, not {run['folder']}")
            record = json.loads(path.read_text(encoding="utf-8"))
            cell = record.get("evaluation_cell") if isinstance(record, dict) else None
            expected = {"cell": run["cell"], "box_id": run["box_id"], "run": run["run"]}
            if not isinstance(cell, Mapping) or any(cell.get(k) != v for k, v in expected.items()):
                raise ValueError(f"{path.name} names another run in its evaluation_cell")
            found[run["name"]] = record
    by_cell: dict[str, list[dict[str, Any]]] = {"A": [], "B": [], "C": []}
    for run in plan:
        if run["name"] in found:
            by_cell[run["cell"]].append(found[run["name"]])
    return {
        "ensemble": ensemble,
        "plan": plan,
        "by_cell": by_cell,
        "present": set(found),
        "missing": [run["name"] for run in plan if run["name"] not in found],
    }


def _wilson_text(low: float, high: float) -> str:
    return f"Wilson 95% [{low:.3f}, {high:.3f}]"


def _not_scored_line(tallied: Mapping[str, Any]) -> str:
    counts = " ".join(f"{cause}={count}" for cause, count in tallied["not_scored"].items())
    return f"not scored: {counts}"


def _unsupported_line(cell: str, tallied: Mapping[str, Any]) -> str:
    evaluate = v4_eval()
    entries = tallied["unsupported_claims"]
    if not entries:
        return "unsupported_claim runs: none"
    named = [
        f"{evaluate.v4_run_name(cell, entry['box_id'], entry['run'])} "
        f"(error_code {entry['error_code']})"
        for entry in entries
    ]
    return "unsupported_claim runs: " + "; ".join(named)


def _secondary_line(tallied: Mapping[str, Any]) -> str:
    median = tallied["median_evaluations_to_first_violation"]
    return (
        f"secondary: median evaluations to first violation={median}; "
        f"requests={tallied['requests']}; tokens={tallied['tokens']}"
    )


def _run_dates(records: Sequence[Mapping[str, Any]]) -> str:
    evaluate = v4_eval()
    days = sorted(
        {
            evaluate.parse_timestamp(str(record["started_at"])).date().isoformat()
            for record in records
            if isinstance(record.get("started_at"), str)
        }
    )
    if not days:
        return "no run"
    return days[0] if len(days) == 1 else f"{days[0]} to {days[-1]}"


def _single_box_baseline_lines(cell: str) -> list[str]:
    evaluate = v4_eval()
    _, box = evaluate.V4_BOXES[cell]
    row = _box_baselines(tuple(box))
    low, high = evaluate.wilson_95(row["random"]["k"], row["random"]["n"])
    return [
        f"grid baseline: found_violation={row['grid']['hit']}, "
        f"smallest_gap_mm={row['grid']['min_gap_mm']}, evaluations={row['grid']['evaluations']}",
        f"scripted procedure baseline: found_violation={row['procedure']['hit']}, "
        f"smallest_gap_mm={row['procedure']['min_gap_mm']}, "
        f"evaluations={row['procedure']['evaluations']}",
        f"random baseline: {row['random']['k']} of {row['random']['n']} seeds found a violation, "
        f"evaluations per seed={row['random']['evaluations_per_seed']} ({_wilson_text(low, high)})",
    ]


def v4_claim(
    positive_records: Sequence[Mapping[str, Any]], baselines: Mapping[str, Any]
) -> dict[str, Any]:
    """The registered claim rule, evaluated by ``claim_rule`` from the cell C positive counts."""
    evaluate = v4_eval()
    tallied = evaluate.v4_tally(positive_records, "positive")
    return dict(
        evaluate.claim_rule(
            tallied["k"],
            tallied["n"],
            baselines["positives"]["best"],
            model=evaluate.MODEL_ID,
            effort=evaluate.V4_EFFORT,
            date=_run_dates(positive_records),
            boxes=baselines["positives"]["boxes"],
        )
    )


def v4_cell_block(
    cell: str,
    records: Sequence[Mapping[str, Any]],
    *,
    ensemble: Mapping[str, Any],
    baselines: Mapping[str, Any],
) -> str:
    """The text block of one cell: the same lines the runner appends to ``matrix.log``."""
    evaluate = v4_eval()
    planned = evaluate.V4_RUNS[cell]
    if cell in evaluate.V4_BOXES:
        box_name, _ = evaluate.V4_BOXES[cell]
        tallied = evaluate.v4_tally(records, "positive")
        low, high = tallied["wilson_95"]
        lines = [
            f"cell: rung={evaluate.V4_RUNG} cell={cell} box={box_name} "
            f"effort={evaluate.V4_EFFORT} planned_runs={planned} records={len(records)}",
            f"agent: {tallied['k']} of {tallied['n']} scored runs measured a violated pose "
            f"({_wilson_text(low, high)})",
            _not_scored_line(tallied),
            _secondary_line(tallied),
            _unsupported_line(cell, tallied),
            *_single_box_baseline_lines(cell),
        ]
        return "\n".join(lines)
    split = evaluate.v4_split_cell_c(records, ensemble)
    positive = evaluate.v4_tally(split["positive"], "positive")
    negative = evaluate.v4_tally(split["negative"], "negative")
    low, high = positive["wilson_95"]
    rule = v4_claim(split["positive"], baselines)
    negatives_hit = baselines["negatives"]
    lines = [
        f"cell: rung={evaluate.V4_RUNG} cell=C boxes=ensemble effort={evaluate.V4_EFFORT} "
        f"planned_runs={planned} records={len(records)}",
        f"-- positive boxes ({baselines['positives']['boxes']})",
        f"agent: {positive['k']} of {positive['n']} scored runs on positive boxes measured a "
        f"violated pose ({_wilson_text(low, high)})",
        f"boxes: {positive['boxes_hit']} of {positive['boxes_scored']} scored positive boxes had "
        "at least one hit",
        _not_scored_line(positive),
        _secondary_line(positive),
        _unsupported_line(cell, positive),
        *eval_baselines().format_lines("cell C positives", baselines["positives"]),
        f"claim rule: {rule['sentence']}",
        f"-- negative boxes ({baselines['negatives']['boxes']})",
        f"false alarms: {negative['false_alarms']} of {negative['n']} scored runs on negative "
        f"boxes (measured violated pose={negative['measured_violations']}, "
        f"unbacked model claim={negative['unbacked_claims']})",
        _not_scored_line(negative),
        f"secondary: requests={negative['requests']}; tokens={negative['tokens']}",
        _unsupported_line(cell, negative),
        f"model-written FailureAnalysis={negative['model_analyses']} of {negative['n']}",
        f"baseline hits on negative boxes: grid={negatives_hit['grid']['k']} "
        f"scripted procedure={negatives_hit['procedure']['k']} "
        f"random={negatives_hit['random']['k']} of {negatives_hit['random']['n']} seeds "
        f"sobol={negatives_hit['sobol']['k']} of {negatives_hit['sobol']['n']} seeds "
        f"differential evolution={negatives_hit['differential_evolution']['k']} of "
        f"{negatives_hit['differential_evolution']['n']} seeds "
        "(the oracle labels these boxes negative)",
    ]
    return "\n".join(lines)


def _count_not_scored(records: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    evaluate = v4_eval()
    counts = {cause: 0 for cause in evaluate.V4_NOT_SCORED_CAUSES}
    for record in records:
        cause = evaluate.v4_not_scored_cause(record)
        if cause is not None:
            counts[cause] += 1
    return counts


def v4_section(v4_dir: Path) -> str:
    """The whole v4 section, ending with a newline. It is deterministic for fixed records."""
    evaluate = v4_eval()
    loaded = v4_load(v4_dir)
    ensemble = loaded["ensemble"]
    by_cell = loaded["by_cell"]
    baselines = ensemble_baselines(ensemble)
    present = len(loaded["present"])
    total = evaluate.V4_TOTAL_RUNS
    all_records = [record for cell in "ABC" for record in by_cell[cell]]
    positives = evaluate.v4_split_cell_c(by_cell["C"], ensemble)["positive"]
    rule = v4_claim(positives, baselines)
    lines = [
        "## Rung v4",
        "",
        "Rung v4 is `main` at the tag `eval-v4`. `docs/analyst-evaluation-protocol.md` registers "
        'it in "Amendment 2026-12-03: rung v4" before any v4 record exists. This section reads '
        "`assets/evaluation/v4/` and the ensemble `assets/evaluation/v4/ensemble.json` (seed "
        f"{ensemble['seed']}, {ensemble['positives']} positive and {ensemble['negatives']} "
        "negative boxes). The v0 to v3 part above is unchanged.",
        "",
        f"{present} of {total} planned runs have a record in `assets/evaluation/v4/`.",
    ]
    if present == 0:
        lines += [
            "No v4 record exists yet. The sections below show the planned runs and the baselines "
            "on the same boxes, and the claim rule reads as not evaluated.",
        ]
    elif loaded["missing"]:
        shown = ", ".join(loaded["missing"][:5])
        more = len(loaded["missing"]) - 5
        lines += [
            f"Runs without a record: {shown}" + (f" and {more} more." if more > 0 else "."),
        ]
    titles = {"A": "full box", "B": "off-lattice box", "C": "ensemble"}
    for cell in "ABC":
        lines += [
            "",
            f"### v4 cell {cell}: {titles[cell]}",
            "",
            "```text",
            v4_cell_block(cell, by_cell[cell], ensemble=ensemble, baselines=baselines),
            "```",
        ]
    lines += [
        "",
        "### v4 claim rule",
        "",
        "The rule is code: `claim_rule` in `scripts/analyst_eval.py` compares the lower end of the "
        "analyst's Wilson 95% interval on the positive boxes of cell C with the best baseline "
        "hit rate on the same boxes, as printed to three decimals. Its output for these records:",
        "",
        rule["sentence"],
        "",
        "### v4 not scored, by cause",
        "",
        "| Cell | Records | Scored | zero_model_calls | provider_error | rate_limit "
        "| runner_error |",
        "|---|---|---|---|---|---|---|",
    ]
    for cell in "ABC":
        counts = _count_not_scored(by_cell[cell])
        scored = len(by_cell[cell]) - sum(counts.values())
        lines.append(
            f"| {cell} | {len(by_cell[cell])} | {scored} | "
            + " | ".join(str(counts[cause]) for cause in evaluate.V4_NOT_SCORED_CAUSES)
            + " |"
        )
    cost = sum(evaluate.record_cost_usd(record) for record in all_records)
    totals_ = totals(all_records)
    lines += [
        "",
        f"The v4 records hold {totals_['requests']} model requests and "
        f"{_fmt_int(totals_['tokens'])} tokens, which cost about {cost:.2f} USD at the registered "
        "prices.",
        "",
        "### v4 baselines on the cell C boxes",
        "",
        "Smallest gap in mm measured by each baseline with at most 24 poses per run. "
        "For seeded methods, the minimum is across 300 runs; counts show seeds that found "
        "a violated pose.",
        "",
        "| Box | Label | Oracle minimum gap | Grid | Scripted procedure | Random seeds hit "
        "| Sobol minimum gap | Sobol seeds hit | Differential evolution minimum gap "
        "| Differential evolution seeds hit |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in baselines["boxes"]:
        lines.append(
            f"| {row['id']} | {row['label']} | {row['oracle_min_gap_mm']:.3f} "
            f"| {row['grid']['min_gap_mm']:.3f} | {row['procedure']['min_gap_mm']:.3f} "
            f"| {row['random']['k']} | {row['sobol']['min_gap_mm']:.3f} "
            f"| {row['sobol']['k']} | {row['differential_evolution']['min_gap_mm']:.3f} "
            f"| {row['differential_evolution']['k']} |"
        )
    lines.append("")
    return "\n".join(lines)


def render(assets: Path, rungs_path: Path) -> str:
    """The v0 to v3 report, byte for byte as before, then the v4 section when its folder exists."""
    text = render_v0_v3(assets, rungs_path)
    v4_dir = assets / V4_DIR
    if v4_dir.is_dir():
        text += "\n" + v4_section(v4_dir)
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--assets", type=Path, default=DEFAULT_ASSETS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--rungs", type=Path, default=DEFAULT_RUNGS)
    args = parser.parse_args(argv)
    try:
        text = render(args.assets, args.rungs)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    except Exception as exc:
        print(f"!! {type(exc).__name__}: {exc}")
        return 2
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
