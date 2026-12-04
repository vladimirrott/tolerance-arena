# SPDX-License-Identifier: EUPL-1.2
"""The v7 report (scripts/make_evaluation_report_v7.py).

The report is computed offline from the records of arm H and the two ensembles. These tests build
constructed records for the planned runs of the committed ensembles. No provider call and no kernel
are involved, and the oracle check of the ensemble loader is replaced by a plain JSON read except in
the one test that runs it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hybrid_records import failed_record, h_record, runner_error_record

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


REPORT = load_module("make_evaluation_report_v7")
V7 = load_module("analyst_eval_v7")
EV = load_module("analyst_eval")
N1_PATH = ROOT / V7.SET_FILES["n1"]
E1_PATH = ROOT / V7.SET_FILES["e1"]
ENSEMBLES = {
    "n1": json.loads(N1_PATH.read_text(encoding="utf-8")),
    "e1": json.loads(E1_PATH.read_text(encoding="utf-8")),
}
PLAN = V7.h_plan(ENSEMBLES)
SHA = "d" * 40


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(REPORT.GEN, "load", read)


def pooled(**methods):
    """A pooled baseline dict like ``eval_baselines.evaluate_ensemble`` returns for one label."""
    result = {"boxes": 20, **methods}
    result["best"] = max(m["k"] / m["n"] for m in methods.values())
    return result


NEEDLE_POOL = pooled(
    grid={"k": 4, "n": 20}, procedure={"k": 8, "n": 20}, random={"k": 115, "n": 6000}
)
NEAR_POOL = pooled(grid={"k": 0, "n": 20}, procedure={"k": 0, "n": 20}, random={"k": 0, "n": 6000})
E1_POOL = pooled(
    grid={"k": 10, "n": 20}, procedure={"k": 18, "n": 20}, random={"k": 900, "n": 6000}
)
BASELINES = {
    "n1": {"positives": NEEDLE_POOL, "negatives": NEAR_POOL},
    "e1": {"positives": E1_POOL},
}


def stored(run, record):
    record = dict(record)
    record["rung_sha"] = SHA
    record["evaluation_cell"] = {
        "rung": "eval-v7",
        "arm": "H",
        "set": run["set"],
        "box_id": run["box_id"],
        "run": run["run"],
        "effort": "low",
        "ablation": "none",
    }
    a0, a1, o0, o1 = run["box"]
    if record.get("parameter_box") is not None:
        record["parameter_box"] = {"angle_deg": [a0, a1], "offset_mm": [o0, o1]}
    return record


def write_records(folder, plan, chooser):
    folder.mkdir(parents=True, exist_ok=True)
    for run in plan:
        record = chooser(run)
        if record is not None:
            (folder / f"{run['name']}.json").write_text(
                json.dumps(stored(run, record)), encoding="utf-8"
            )


def hits_chooser(hits=None, **kwargs):
    """Every run gets a record. ``hits`` maps a stratum to the number of its first runs that hit."""
    seen = Counter()
    counts = hits or {}

    def chooser(run):
        seen[run["stratum"]] += 1
        hit = seen[run["stratum"]] <= counts.get(run["stratum"], 0)
        return h_record(
            optimiser=["satisfied"] * 15 + ["violated"] if hit else ("satisfied",) * 16,
            box=run["box"],
            **kwargs,
        )

    return chooser


def load(folder, label="records"):
    return REPORT.load_h(ENSEMBLES, folder, label=label)


def render(loaded, **kwargs):
    return REPORT.render(loaded, baselines=kwargs.pop("baselines", BASELINES), **kwargs)


def of_stratum(stratum):
    return [run for run in PLAN if run["stratum"] == stratum]


# --- the tally block of one stratum -------------------------------------------------------------


def test_a_needle_block_reports_hits_boxes_sources_causes_and_the_secondary_counts():
    runs = of_stratum("needle")[:10]
    records = [
        h_record(model=["satisfied"] * 7 + ["violated"]),
        h_record(optimiser=["satisfied"] * 15 + ["violated"]),
        h_record(),
        failed_record("provider_error"),
        runner_error_record(),
    ]
    for run, record in zip(runs, records, strict=False):
        record["evaluation_cell"] = {"box_id": run["box_id"], "run": run["run"]}
    text = REPORT.arm_block("needle", records, planned=200)
    assert text.splitlines()[0] == (
        "arm H (one model call, then Nelder-Mead) on the needle boxes: planned_runs=200 records=5"
    )
    assert "hits: 2 of 3 scored runs measured a violated pose (Wilson 95% [0.208, 0.938])" in text
    assert "first violated pose: model call=1, optimiser=1, unattributed=0" in text
    assert "optimiser: ran=3" in text
    assert "not scored: zero_model_calls=0 provider_error=1 rate_limit=0 runner_error=1" in text
    assert "other statuses: provider_error=1, runner_error=1" in text
    assert "requests=4; tokens=" in text and "mean poses measured=24.00" in text
    assert "cost: about " in text and text.count("\n") == 8


def test_a_near_miss_block_reports_false_alarms_and_has_no_hit_lines():
    records = [h_record(optimiser=["satisfied"] * 15 + ["violated"]), h_record()]
    for index, record in enumerate(records):
        record["evaluation_cell"] = {"box_id": "e21", "run": index + 1}
    text = REPORT.arm_block("near_miss", records, planned=100)
    assert "false alarms: 1 of 2 scored runs (measured violated pose=1)" in text
    assert "hits:" not in text and "first violated pose" not in text
    assert "on the near_miss boxes: planned_runs=100 records=2" in text


def test_a_block_without_records_still_renders_with_the_widest_interval():
    text = REPORT.arm_block("needle", [], planned=200)
    assert "hits: 0 of 0 scored runs measured a violated pose (Wilson 95% [0.000, 1.000])" in text
    assert "optimiser: none" in text and "other statuses: none" in text
    assert "mean poses measured=None" in text and "cost: about 0.00 USD" in text


def test_the_e1_block_names_its_stratum():
    text = REPORT.arm_block("e1_positive", [], planned=100)
    assert "on the e1_positive boxes: planned_runs=100 records=0" in text
    with pytest.raises(ValueError, match="stratum"):
        REPORT.arm_block("other", [], planned=1)


def test_a_block_prices_every_record_at_the_registered_prices():
    records = [h_record(usage=(1_000_000, 100_000)) for _ in range(3)]
    for index, record in enumerate(records):
        record["evaluation_cell"] = {"box_id": "e01", "run": index + 1}
    assert "cost: about 3.60 USD at the registered prices" in REPORT.arm_block(
        "needle", records, planned=200
    )


# --- loading the records ------------------------------------------------------------------------


def test_load_reads_every_record_in_plan_order_and_lists_the_missing_runs(tmp_path):
    chosen = PLAN[:4] + PLAN[6:8]
    write_records(tmp_path, chosen, hits_chooser())
    loaded = load(tmp_path)
    assert list(loaded["records"]) == [run["name"] for run in chosen]
    assert loaded["missing"][:2] == [PLAN[4]["name"], PLAN[5]["name"]]
    assert len(loaded["missing"]) == 394 and len(loaded["present"]) == 6


def test_a_folder_that_does_not_exist_holds_no_record(tmp_path):
    loaded = load(tmp_path / "none")
    assert loaded["records"] == {} and len(loaded["missing"]) == 400


def test_load_ignores_the_ledgers_and_the_logs_of_the_workers(tmp_path):
    write_records(tmp_path, PLAN[:2], hits_chooser())
    for worker in range(3):
        (tmp_path / V7.ledger_name(worker)).write_text('{"name": "x", "usd": 0.01}\n')
        (tmp_path / V7.log_name(worker)).write_text("a line\n")
    assert len(load(tmp_path)["present"]) == 2


def test_load_refuses_a_file_that_is_not_a_planned_run(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser())
    (tmp_path / "v7-H-n1-e99-run1.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="not a planned v7 run"):
        load(tmp_path)


def test_load_refuses_a_stale_raw_file(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser())
    (tmp_path / f".raw-{PLAN[1]['name']}.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="stale raw file"):
        load(tmp_path, label="assets/evaluation/v7/h")


@pytest.mark.parametrize(
    "key, value",
    [
        ("rung", "eval-v6"),
        ("arm", "U"),
        ("set", "e1"),
        ("box_id", "e99"),
        ("run", 9),
        ("effort", "medium"),
        ("ablation", "omit_coverage"),
    ],
)
def test_load_refuses_a_record_whose_evaluation_cell_names_another_run(tmp_path, key, value):
    write_records(tmp_path, PLAN[:1], hits_chooser())
    path = tmp_path / f"{PLAN[0]['name']}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["evaluation_cell"][key] = value
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="another run"):
        load(tmp_path)


def test_load_refuses_a_record_without_an_evaluation_cell(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser())
    path = tmp_path / f"{PLAN[0]['name']}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    del record["evaluation_cell"]
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="another run"):
        load(tmp_path)


def test_load_refuses_a_record_that_searched_another_box(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser())
    path = tmp_path / f"{PLAN[0]['name']}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["parameter_box"] = {"angle_deg": [1.0, 2.0], "offset_mm": [0.0, 0.5]}
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="searched"):
        load(tmp_path)


def test_a_runner_error_record_has_no_box_and_no_trace_to_check(tmp_path):
    write_records(tmp_path, PLAN[:1], lambda run: runner_error_record())
    loaded = load(tmp_path)
    assert len(loaded["present"]) == 1


def test_load_refuses_the_record_of_a_dry_run(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser(dry_run=True))
    with pytest.raises(ValueError, match="dry run"):
        load(tmp_path)


def test_load_refuses_a_record_that_contradicts_the_design(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser(requests=2))
    with pytest.raises(ValueError, match="contradicts arm H"):
        load(tmp_path)


def test_load_refuses_a_file_that_is_not_a_json_object(tmp_path):
    (tmp_path / f"{PLAN[0]['name']}.json").write_text("[1]", encoding="utf-8")
    with pytest.raises(ValueError, match="not a JSON object"):
        load(tmp_path)


def test_the_records_of_a_stratum_come_in_plan_order(tmp_path):
    chosen = [PLAN[310], PLAN[2], PLAN[301]]
    write_records(tmp_path, chosen, hits_chooser())
    loaded = load(tmp_path)
    found = REPORT.stratum_records(loaded, "e1_positive")
    assert [(r["evaluation_cell"]["box_id"], r["evaluation_cell"]["run"]) for r in found] == [
        ("e01", 2),
        ("e04", 1),
    ]
    assert len(REPORT.stratum_records(loaded, "needle")) == 1


# --- the report ---------------------------------------------------------------------------------


def full_report(tmp_path, hits=None, **kwargs):
    write_records(tmp_path, PLAN, hits_chooser(hits))
    return render(load(tmp_path, label="assets/evaluation/v7/h"), **kwargs)


def test_a_report_without_records_says_so_plainly_and_still_renders_every_stratum(tmp_path):
    text = render(load(tmp_path / "none", label="assets/evaluation/v7/h"))
    assert text.startswith("# Analyst evaluation, rung v7\n")
    assert "0 of 400 planned runs have a record in `assets/evaluation/v7/h`." in text
    assert "No v7 record exists yet" in text and "no record carries a commit yet" in text
    for title in ("### needle boxes (N1)", "### near-miss boxes (N1)", "### E1 positive boxes"):
        assert title in text
    assert "The outcome on the 20 needle boxes of ensemble N1 is not evaluated" in text
    assert "The outcome on the 20 positive boxes of ensemble E1 is not evaluated" in text
    assert "Arm H on the 20 needle boxes of ensemble N1 is not evaluated" in text
    assert "the false alarms of arm H are not evaluated" in text
    for phrase in (V7.LATER_CALLS_ADD_HITS, V7.HITS_MORE, V7.REACHES_RATE, V7.ABOVE_SEQUENTIAL):
        assert phrase not in text


def test_the_report_prints_the_block_the_references_the_baselines_and_the_sentences(tmp_path):
    text = full_report(tmp_path, hits={"needle": 160, "e1_positive": 95, "near_miss": 0})
    assert "hits: 160 of 200 scored runs measured a violated pose" in text
    assert "arm U of rung v6: 139 of 196 scored runs (Wilson 95% [0.642, 0.768]), not rerun" in text
    assert "arm K of rung v6: 165 of 191 scored runs" in text
    assert "arm U of rung v5: 82 of 97 scored runs" in text
    assert (
        "sequential Bayesian optimiser: 5003 of 6000 attempts (Wilson 95% [0.824, 0.843])" in text
    )
    assert "sequential Bayesian optimiser: 5803 of 6000 attempts" in text
    assert text.count("best baseline hit rate: 0.400") == 1
    assert V7.outcome_sentence_v7("needle", "arm U of rung v6", 160, 200, 139, 196) in text
    assert V7.outcome_sentence_v7("needle", "arm K of rung v6", 160, 200, 165, 191) in text
    assert V7.outcome_sentence_v7("e1_positive", "arm U of rung v5", 95, 100, 82, 97) in text
    assert V7.baseline_sentence_v7("needle", 160, 200) in text
    assert V7.baseline_sentence_v7("e1_positive", 95, 100) in text
    assert V7.one_pass_sentence_v7("needle", 160, 200, 0.4) in text
    assert V7.one_pass_sentence_v7("e1_positive", 95, 100, 0.9) in text
    assert V7.false_alarm_sentence_v7(0, 100) in text


def test_a_near_miss_false_alarm_is_named_in_the_report(tmp_path):
    text = full_report(tmp_path, hits={"near_miss": 3})
    assert "false alarms: 3 of 100 scored runs (measured violated pose=3)" in text
    assert V7.false_alarm_sentence_v7(3, 100) in text
    assert "(the oracle labels these boxes negative" in text


def test_the_registration_section_names_the_heading_the_tag_the_boxes_and_the_limits(tmp_path):
    text = full_report(tmp_path)
    assert '"## Amendment 2026-12-04: rung v7"' in text
    assert f"commit `{SHA}`" in text
    assert "Arm H runs the code of the tag `eval-v7`, child of `eval-v6`" in text
    assert V7.SET_FILE_SHA256["n1"] in text and V7.SET_FILE_SHA256["e1"] in text
    assert V7.CONFIG_SHA256 in text
    assert (
        "10 runs per needle box, 5 per near-miss box and 5 per E1 positive box, 400 planned" in text
    )
    assert "3.00 USD for all workers together" in text
    assert "Runs started: 2026-12-04." in text
    assert "no safety, certification or collision-free statement" in text
    assert V7.POWER_LIMIT in text
    assert "treat the runs on one box as independent, and they are not" in text


def test_runs_that_ran_on_two_commits_are_flagged(tmp_path):
    write_records(tmp_path, PLAN[:2], hits_chooser())
    path = tmp_path / f"{PLAN[1]['name']}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    record["rung_sha"] = "e" * 40
    path.write_text(json.dumps(record), encoding="utf-8")
    text = render(load(tmp_path))
    assert "more than one commit" in text and "did not all run the same code" in text


def test_a_report_with_missing_runs_lists_the_first_ones_and_counts_the_rest(tmp_path):
    write_records(tmp_path, PLAN[:3], hits_chooser())
    text = render(load(tmp_path))
    assert f"Runs without a record: {PLAN[3]['name']}" in text and "and 392 more." in text
    assert "- needle boxes (N1): 3 of 200 planned runs have a record." in text


def test_the_registration_time_refuses_a_record_that_started_before_the_amendment(tmp_path):
    write_records(tmp_path, PLAN[:1], hits_chooser(started_at="2026-12-04T08:00:00Z"))
    loaded = load(tmp_path)
    after = datetime(2026, 12, 4, 7, 0, tzinfo=UTC)
    assert "every record started after it" in render(loaded, protocol_committed_at=after)
    with pytest.raises(ValueError, match="precedes"):
        render(loaded, protocol_committed_at=datetime(2026, 12, 4, 9, 0, tzinfo=UTC))


def test_the_report_is_deterministic_and_free_of_dashes_and_safety_words(tmp_path):
    write_records(tmp_path, PLAN, hits_chooser({"needle": 150, "e1_positive": 90, "near_miss": 1}))
    loaded = load(tmp_path)
    text = render(loaded)
    assert render(loaded) == text
    assert text.endswith("\n") and not text.endswith("\n\n")
    assert "—" not in text and "–" not in text
    for word in ("SAFE", "CERTIFIED", "COLLISION_FREE", "proves"):
        assert word not in text


# --- the command line ---------------------------------------------------------------------------


def run_report(tmp_path, *, repo=None, extra=(), n1=None, e1=None):
    paths = {}
    for set_id, override in (("n1", n1), ("e1", e1)):
        path = tmp_path / f"{set_id}.json"
        data = override if override is not None else ENSEMBLES[set_id]
        path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
        paths[set_id] = path
    argv = [
        "--n1",
        str(paths["n1"]),
        "--e1",
        str(paths["e1"]),
        "--records-root",
        str(tmp_path),
        "--out",
        str(tmp_path / "out" / "report.md"),
    ]
    if repo is not None:
        argv += ["--repo", str(repo)]
    return REPORT.main(argv + list(extra))


def make_protocol_repo(tmp_path, committed, *, amendment=True):
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    text = "protocol\n" + (f"\n{V7.V7_AMENDMENT_HEADING}\nregistered\n" if amendment else "")
    (repo / "docs" / "analyst-evaluation-protocol.md").write_text(text, encoding="utf-8")
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "T",
        "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "T",
        "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_AUTHOR_DATE": committed,
        "GIT_COMMITTER_DATE": committed,
    }
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    for args in (("add", "."), ("commit", "-q", "-m", "registered")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)
    return repo


def test_the_book_summary_links_the_report_under_evidence():
    summary = (ROOT / "docs" / "SUMMARY.md").read_text(encoding="utf-8")
    assert "- [Analyst evaluation, rung v7, the hybrid](analyst-evaluation-v7.md)\n" in summary
    assert (ROOT / "docs" / "analyst-evaluation-v7.md").is_file()
    assert summary.index("analyst-evaluation-v6.md") < summary.index("analyst-evaluation-v7.md")


def test_the_defaults_name_the_registered_paths():
    assert REPORT.DEFAULT_OUT == Path("docs/analyst-evaluation-v7.md")
    assert REPORT.DEFAULT_RECORDS_ROOT == Path("assets/evaluation/v7")
    assert V7.LIVE_FOLDER == "h"


def test_main_writes_the_report_when_no_record_exists_and_needs_no_git(tmp_path, capsys):
    assert run_report(tmp_path, repo=tmp_path / "not-a-repository") == 0
    text = (tmp_path / "out" / "report.md").read_text(encoding="utf-8")
    assert "0 of 400 planned runs have a record" in text
    assert "wrote " in capsys.readouterr().out


def test_main_is_byte_deterministic_and_reads_the_folder_h(tmp_path):
    write_records(tmp_path / "h", PLAN[:20], hits_chooser({"needle": 7}))
    repo = make_protocol_repo(tmp_path, "2026-12-04T07:00:00Z")
    assert run_report(tmp_path, repo=repo) == 0
    first = (tmp_path / "out" / "report.md").read_bytes()
    assert run_report(tmp_path, repo=repo) == 0
    assert (tmp_path / "out" / "report.md").read_bytes() == first
    assert b"hits: 7 of 20 scored runs" in first and b"every record started after it" in first


def test_main_refuses_a_record_that_started_before_the_amendment(tmp_path, capsys):
    write_records(tmp_path / "h", PLAN[:2], hits_chooser(started_at="2026-12-04T08:00:00Z"))
    repo = make_protocol_repo(tmp_path, "2026-12-04T09:00:00Z")
    assert run_report(tmp_path, repo=repo) == 2
    assert "precedes" in capsys.readouterr().out and not (tmp_path / "out").exists()


def test_main_refuses_records_when_the_amendment_has_no_commit(tmp_path, capsys):
    write_records(tmp_path / "h", PLAN[:1], hits_chooser())
    repo = make_protocol_repo(tmp_path, "2026-12-04T07:00:00Z", amendment=False)
    assert run_report(tmp_path, repo=repo) == 2
    assert "v7 amendment" in capsys.readouterr().out


def test_main_refuses_boxes_that_are_not_the_registered_ones(tmp_path, capsys):
    moved = {**ENSEMBLES["n1"], "seed": 1}
    assert run_report(tmp_path, n1=moved) == 2
    assert "not the registered ones" in capsys.readouterr().out
    assert not (tmp_path / "out").exists()


def test_main_refuses_a_missing_ensemble_file(tmp_path, capsys):
    argv = ["--n1", str(tmp_path / "gone.json"), "--out", str(tmp_path / "x" / "r.md")]
    assert REPORT.main(argv) == 2
    assert "!! " in capsys.readouterr().out


def test_main_refuses_a_stale_raw_file_and_a_dry_run_record(tmp_path, capsys):
    write_records(tmp_path / "h", PLAN[:1], hits_chooser())
    (tmp_path / "h" / f".raw-{PLAN[1]['name']}.json").write_text("{}")
    assert run_report(tmp_path) == 2 and "stale raw file" in capsys.readouterr().out
    (tmp_path / "h" / f".raw-{PLAN[1]['name']}.json").unlink()
    write_records(tmp_path / "h", PLAN[1:2], hits_chooser(dry_run=True))
    assert run_report(tmp_path) == 2 and "dry run" in capsys.readouterr().out


def test_the_ensemble_loader_runs_the_oracle_check_on_the_committed_files(monkeypatch):
    calls = []

    def check(path):
        calls.append(Path(path).name)
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(REPORT.GEN, "load", check)
    loaded = REPORT.load_ensembles({"n1": N1_PATH, "e1": E1_PATH})
    assert calls == ["ensemble.json", "ensemble.json"] and set(loaded) == {"n1", "e1"}


def test_a_report_without_any_record_does_not_list_every_run_as_missing(tmp_path):
    text = render(load(tmp_path / "none"))
    assert "No v7 record exists yet" in text and "Runs without a record" not in text
