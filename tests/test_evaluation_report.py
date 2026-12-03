# SPDX-License-Identifier: EUPL-1.2
"""The offline analyst evaluation report (issue 35).

The generator reads the recorded matrix and writes ``docs/analyst-evaluation.md``. It makes no
provider call, opens no socket and imports no CAD kernel. The tests run it on small fixture
records and on the committed ``assets/evaluation/`` tree.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CELL_BLOCK = (
    "cell: rung=eval-v0 box=full effort=low planned_runs=10\n"
    "protocol first commit: 2026-12-02T19:01:19+00:00\n"
    "agent: 0 of 10 scored runs measured a violated pose (Wilson 95% [0.000, 0.277])\n"
    "not scored: zero_model_calls=0 provider_error=0 rate_limit=0; replacements=0\n"
    "secondary: median evaluations to first violation=None; model-written "
    "FailureAnalysis=2 of 10 (share 0.200); requests=40; tokens=114089\n"
    "grid baseline: 21 evaluations, found_violation=True, "
    "smallest_gap_mm=0.7999999999999959\n"
    "random baseline: 30 of 100 seeds found a violation, evaluations per seed=24 "
    "(Wilson 95% [0.219, 0.395])\n"
    "comparison: no difference detected"
)

RUNGS = """# Analyst evaluation rungs

| Rung | Full SHA | Base | What it adds |
|---|---|---|---|
| `eval-v0` | `2eb89505b3af535ccf22a3261e645f6aa85ba5cd` | main at issue #29 | \
 The declared narrower parameter box. |
"""


def load_report():
    spec = importlib.util.spec_from_file_location(
        "make_evaluation_report", ROOT / "scripts" / "make_evaluation_report.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _record(
    *,
    status="completed",
    stop_reason="tool_use",
    model_requests=4,
    tokens=100,
    verdicts=("satisfied",),
    offsets=(0.0,),
    analysis=True,
    active_s=1.0,
    started_at="2026-12-03T03:00:00Z",
):
    if len(verdicts) == 1 and len(offsets) > 1:
        verdicts = verdicts * len(offsets)
    if len(offsets) == 1 and len(verdicts) > 1:
        offsets = offsets * len(verdicts)
    measured = [
        {
            "result_id": f"res-{index}",
            "angle_deg": 45.0,
            "offset_mm": offset,
            "verdict": verdict,
            "gap_mm": 0.8 if verdict == "violated" else 2.0,
        }
        for index, (verdict, offset) in enumerate(zip(verdicts, offsets, strict=True))
    ]
    return {
        "status": status,
        "stop_reason": stop_reason,
        "outcome": "failure_found" if "violated" in verdicts else "no_failure_found",
        "started_at": started_at,
        "elapsed_s": active_s + 0.5,
        "budget": {
            "model_requests": {"used": model_requests, "limit": 4},
            "active_seconds": {"used": active_s, "limit": 120.0},
        },
        "measured": measured,
        "usage": {"inputTokens": tokens // 2, "outputTokens": tokens // 2, "totalTokens": tokens},
        "analysis": {"summary": "measured"} if analysis else None,
        "analysis_source": "model" if analysis else "harness",
        "comparison": {"agent_evaluations_requested": len(measured)},
    }


def _fixture_tree(tmp_path: Path, records: list[dict], *, matrix: str = CELL_BLOCK) -> Path:
    assets = tmp_path / "assets" / "evaluation"
    cell = assets / "cell-01-v0-full-low"
    cell.mkdir(parents=True)
    for index, record in enumerate(records, start=1):
        (cell / f"r{index:02d}.json").write_text(json.dumps(record), encoding="utf-8")
    (assets / "matrix.log").write_text(
        "== cell 1/12: rung=eval-v0 box=full effort=low runs=10 ==\n" + matrix + "\n",
        encoding="utf-8",
    )
    (assets / "load.log").write_text(
        "2026-12-03T03:00:00Z 25.0 24.0 23.0\n2026-12-03T03:01:00Z 21.0 24.0 23.0\n",
        encoding="utf-8",
    )
    rungs = tmp_path / "rungs.md"
    rungs.write_text(RUNGS, encoding="utf-8")
    return assets


def _run(report, assets: Path, out: Path) -> str:
    assert (
        report.main(
            [
                "--assets",
                str(assets),
                "--out",
                str(out),
                "--rungs",
                str(assets.parent.parent / "rungs.md"),
            ]
        )
        == 0
    )
    return out.read_text(encoding="utf-8")


def test_the_report_is_byte_identical_on_two_runs_and_matches_the_committed_file(tmp_path):
    report = load_report()
    assets = ROOT / "assets" / "evaluation"
    first = tmp_path / "first.md"
    second = tmp_path / "second.md"
    for out in (first, second):
        assert (
            report.main(
                [
                    "--assets",
                    str(assets),
                    "--out",
                    str(out),
                    "--rungs",
                    str(ROOT / "docs" / "analyst-evaluation-rungs.md"),
                ]
            )
            == 0
        )
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes() == (ROOT / "docs" / "analyst-evaluation.md").read_bytes()


def test_records_load_in_filename_order(tmp_path):
    report = load_report()
    cell = tmp_path / "assets" / "cell-01-v0-full-low"
    cell.mkdir(parents=True)
    for name in ("b.json", "a.json", "c.json"):
        (cell / name).write_text(json.dumps(_record()), encoding="utf-8")
    assert [path.name for path in report.record_paths(cell)] == ["a.json", "b.json", "c.json"]


def test_the_runner_block_is_published_unchanged(tmp_path):
    report = load_report()
    assets = _fixture_tree(tmp_path, [_record() for _ in range(10)])
    text = _run(report, assets, tmp_path / "report.md")
    assert CELL_BLOCK in text


def test_baselines_come_from_matrix_log_not_from_the_records(tmp_path):
    report = load_report()
    record = _record()
    record["baseline"] = {"smallest_gap_mm": 9.99, "found_violation": False}
    assets = _fixture_tree(tmp_path, [record])
    text = _run(report, assets, tmp_path / "report.md")
    assert "21 evaluations, found_violation=True, smallest_gap_mm=0.7999999999999959" in text
    assert "30 of 100 seeds found a violation, evaluations per seed=24" in text
    assert "9.99" not in text


def test_status_stop_reason_and_negative_offset_counts_come_from_records(tmp_path):
    report = load_report()
    records = [
        _record(status="completed", stop_reason="tool_use", offsets=(0.0, -0.5)),
        _record(
            status="provider_error",
            stop_reason=None,
            model_requests=3,
            tokens=0,
            offsets=(-1.2,),
            analysis=False,
        ),
        _record(status="budget_exhausted", stop_reason="limit_turns", offsets=(0.0,)),
    ]
    assets = _fixture_tree(tmp_path, records)
    text = _run(report, assets, tmp_path / "report.md")
    assert "status: budget_exhausted=1, completed=1, provider_error=1" in text
    assert "stop reason: limit_turns=1, none=1, tool_use=1" in text
    assert "runs that measured any negative offset: 2 of 3" in text


def test_totals_include_not_scored_records(tmp_path):
    report = load_report()
    records = [
        _record(model_requests=4, tokens=100),
        _record(
            status="provider_error",
            stop_reason=None,
            model_requests=3,
            tokens=0,
            analysis=False,
        ),
    ]
    assets = _fixture_tree(tmp_path, records)
    text = _run(report, assets, tmp_path / "report.md")
    assert "2 records hold 7 model requests and 100 tokens" in text
    assert "| 40 | 114089 |" in text


def test_cell_summary_uses_the_shared_tally_and_wilson_interval():
    report = load_report()
    records = [
        _record(verdicts=("satisfied", "violated"), offsets=(0.0, -1.2)),
        _record(verdicts=("satisfied",), offsets=(0.0,), analysis=False),
        _record(
            status="provider_error",
            stop_reason=None,
            model_requests=3,
            verdicts=("violated",),
            offsets=(-1.2,),
            analysis=False,
        ),
    ]
    summary = report.cell_summary(records)
    assert summary["k"] == 1
    assert summary["n"] == 2
    assert summary["wilson_95"] == (0.095, 0.905)
    assert summary["not_scored"]["provider_error"] == 1
    assert summary["median_evaluations_to_first_violation"] == 2
    assert summary["model_analyses"] == 1
    assert summary["requests"] == 8
    assert summary["tokens"] == 200


def test_the_report_states_the_required_findings_and_rungs(tmp_path):
    report = load_report()
    out = tmp_path / "report.md"
    assert (
        report.main(
            [
                "--assets",
                str(ROOT / "assets" / "evaluation"),
                "--out",
                str(out),
                "--rungs",
                str(ROOT / "docs" / "analyst-evaluation-rungs.md"),
            ]
        )
        == 0
    )
    text = out.read_text(encoding="utf-8")
    assert (ROOT / "docs" / "analyst-evaluation.md").read_text(encoding="utf-8") == text
    for needle in (
        "1 of the 120 scored runs measured a violated pose",
        "supports no capability claim",
        "chosen to test refinement",
        "22 to 42 of 100 seeds",
        "468 model requests",
        "1 618 646 tokens",
        "22.413 s",
        "120 s limit",
        "PYTHONPATH",
        "KeyError: 'rung'",
        "No module named 'tolerance_arena'",
        "69 of the 120 scored runs",
        "452 requests over the 12 cells, and 4 more in the smoke run",
        "2eb89505b3af535ccf22a3261e645f6aa85ba5cd",
        "17da35f5b8d5bf9ba1729b11f1d38c98f7012278",
    ):
        assert needle in text, needle
    assert text.count("### Cell ") == 12
    assert "runs that measured any negative offset: 1 of 11" in text


def test_the_generator_source_has_no_network_cad_or_model_import():
    source = (ROOT / "scripts" / "make_evaluation_report.py").read_text(encoding="utf-8")
    for forbidden in (
        "import socket",
        "import requests",
        "import httpx",
        "import openai",
        "import strands",
        "CadWorker",
        "tolerance_arena.verify",
        "urllib.request",
    ):
        assert forbidden not in source, forbidden


# The report as committed before rung v4 existed (git show 15f5810:docs/analyst-evaluation.md).
PRE_V4_BYTES = 23757
PRE_V4_SHA256 = "6763c38248ebb8829b31f25e88402b4eb4f8387615261f917652071a2f13b842"


def _render_real(report, tmp_path, name):
    out = tmp_path / name
    assert (
        report.main(
            [
                "--assets",
                str(ROOT / "assets" / "evaluation"),
                "--out",
                str(out),
                "--rungs",
                str(ROOT / "docs" / "analyst-evaluation-rungs.md"),
            ]
        )
        == 0
    )
    return out.read_bytes()


def test_the_v0_to_v3_part_of_the_report_is_byte_identical_to_the_pre_v4_report(tmp_path):
    import hashlib

    report = load_report()
    rendered = _render_real(report, tmp_path, "report.md")
    assert hashlib.sha256(rendered[:PRE_V4_BYTES]).hexdigest() == PRE_V4_SHA256
    committed = (ROOT / "docs" / "analyst-evaluation.md").read_bytes()
    assert hashlib.sha256(committed[:PRE_V4_BYTES]).hexdigest() == PRE_V4_SHA256
    # The v0 to v3 renderer on its own ends where the v4 section begins.
    part = report.render_v0_v3(
        ROOT / "assets" / "evaluation", ROOT / "docs" / "analyst-evaluation-rungs.md"
    ).encode("utf-8")
    assert len(part) == PRE_V4_BYTES
    assert hashlib.sha256(part).hexdigest() == PRE_V4_SHA256
    assert rendered[PRE_V4_BYTES:].startswith(b"\n## Rung v4\n")


def test_without_a_v4_folder_the_report_is_the_v0_to_v3_part_alone(tmp_path):
    report = load_report()
    assets = _fixture_tree(tmp_path, [_record() for _ in range(10)])
    out = tmp_path / "report.md"
    text = _run(report, assets, out)
    assert "## Rung v4" not in text
    assert text == report.render_v0_v3(assets, assets.parent.parent / "rungs.md")
