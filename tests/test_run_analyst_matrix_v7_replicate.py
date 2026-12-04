# SPDX-License-Identifier: EUPL-1.2
"""The replicate campaign of the v7 matrix runner (``--campaign replicate``).

The registration is "Amendment 2026-12-04: rung v7, replicate campaign" in
docs/analyst-evaluation-protocol.md. The runner keeps every v7 behaviour and, with the switch,
writes to the folder ``h-rep`` (``h-rep-dry`` for a dry run), looks up the replicate heading, marks
each record with ``"campaign": "replicate"`` and refuses a folder that holds a record of the other
campaign. These tests reuse the scratch repository, the fake child and the stub interpreter of
tests/test_run_analyst_matrix_v7.py. No test reaches a provider, a socket or the kernel, and no
test needs a real key.
"""

from __future__ import annotations

import json
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
import test_run_analyst_matrix_v7 as base

RUNNER = base.RUNNER
V7 = base.V7
EV = base.EV
REPORT = base.REPORT
PLAN = base.PLAN
REP = RUNNER.REP
HEADING = REP.REPLICATE_AMENDMENT_HEADING


@pytest.fixture(autouse=True)
def fast_ensemble_loader(monkeypatch):
    """Reading an ensemble file checks every box against the oracle, which takes seconds a call."""

    def read(path):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    monkeypatch.setattr(RUNNER.GEN, "load", read)


def make_repo(tmp_path, monkeypatch, *, committed="2026-12-04T00:00:00Z", heading=True, **kwargs):
    """The scratch repository of the v7 tests, with the replicate heading committed after the tags.

    The scratch protocol holds no v7 heading, because the replicate run must not need it. With
    ``heading`` false the protocol holds neither heading.
    """
    repo = base.make_repo(tmp_path, monkeypatch, amendment=False, committed=committed, **kwargs)
    if heading:
        protocol = repo / "docs" / "analyst-evaluation-protocol.md"
        protocol.write_text(
            protocol.read_text(encoding="utf-8") + f"\n{HEADING}\nregistered\n", encoding="utf-8"
        )
        env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "GIT_AUTHOR_NAME": "T",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "T",
            "GIT_COMMITTER_EMAIL": "t@example.com",
            "GIT_AUTHOR_DATE": committed,
            "GIT_COMMITTER_DATE": committed,
        }
        for args in (("add", "."), ("commit", "-q", "-m", "register the replicate")):
            subprocess.run(
                ["git", "-C", str(repo), *args], check=True, capture_output=True, env=env
            )
    return repo


def rep_out(tmp_path, folder="h-rep"):
    return tmp_path / "v7" / folder


def run_rep(tmp_path, repo, *, environ, folder=None, extra=(), dry_run=False, **kwargs):
    """``base.run_main`` with the replicate switch and the replicate folder."""
    name = folder if folder is not None else ("h-rep-dry" if dry_run else "h-rep")
    return base.run_main(
        tmp_path,
        repo,
        environ=environ,
        out_root=rep_out(tmp_path, name),
        extra=["--campaign", "replicate", *extra],
        dry_run=dry_run,
        **kwargs,
    )


def rep_stored(tmp_path, folder="h-rep"):
    return sorted(rep_out(tmp_path, folder).glob("v7-*.json"))


def rep_record(tmp_path, name, folder="h-rep"):
    return json.loads((rep_out(tmp_path, folder) / f"{name}.json").read_text(encoding="utf-8"))


def dry_env():
    return base.env_with(key=None, limit=None)


# --- the switch ---------------------------------------------------------------------------------


def test_an_unknown_campaign_is_refused_by_the_parser(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    with pytest.raises(SystemExit) as raised:
        run_rep(
            tmp_path,
            repo,
            environ=base.env_with(),
            run_once=base.FakeChild(),
            extra=["--campaign", "v8"],
        )
    assert raised.value.code == 2


def test_the_switch_names_both_campaigns_and_v7_stays_the_default(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    code = base.run_main(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=child,
        extra=["--campaign", "v7", "--max-runs", "1"],
    )
    assert code == 0 and len(base.stored(tmp_path)) == 1
    assert "campaign" not in base.stored_record(tmp_path, PLAN[0]["name"])["evaluation_cell"]


def test_a_replicate_run_writes_its_records_ledger_and_log_to_h_rep(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    code = run_rep(
        tmp_path, repo, environ=base.env_with(), run_once=child, extra=["--max-runs", "3"]
    )
    assert code == 0 and child.runs == [run["name"] for run in PLAN[:3]]
    names = {path.name for path in rep_out(tmp_path).iterdir()}
    assert {"ledger-0.jsonl", "matrix-0.log"} <= names
    assert len(rep_stored(tmp_path)) == 3
    assert not (tmp_path / "v7" / "h").exists()


def test_a_replicate_record_carries_the_v7_cell_and_the_campaign_entry(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    run_rep(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=base.FakeChild(),
        extra=["--max-runs", "1"],
    )
    sha = base.git_out(repo, "rev-parse", "eval-v7^{commit}")
    record = rep_record(tmp_path, "v7-H-n1-e01-run1")
    assert record["rung_sha"] == sha and record["dry_run"] is False
    assert record["evaluation_cell"] == {
        "rung": "eval-v7",
        "arm": "H",
        "set": "n1",
        "box_id": "e01",
        "run": 1,
        "effort": "low",
        "ablation": "none",
        "campaign": "replicate",
    }


def test_the_log_titles_and_the_header_name_the_replicate(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    code = run_rep(tmp_path, repo, environ=base.env_with(), run_once=base.FakeChild())
    assert code == 0
    log = (rep_out(tmp_path) / "matrix-0.log").read_text(encoding="utf-8")
    assert log.startswith("v7 replicate matrix: arm=H worker=0 of 1 tag=eval-v7")
    for stratum in V7.STRATA:
        assert log.count(f"== v7 replicate H {stratum} summary (worker 0 of 1) ==") == 1
        assert f"== v7 H {stratum} summary" not in log
    assert "OK: 400 runs of worker 0 have a record" in log
    assert "registration commit" in capsys.readouterr().out


def test_one_worker_runs_all_400_runs_in_the_registered_order(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 0
    assert child.runs == [run["name"] for run in PLAN]
    assert {path.stem for path in rep_stored(tmp_path)} == {run["name"] for run in PLAN}
    assert len((rep_out(tmp_path) / "ledger-0.jsonl").read_text().splitlines()) == 400
    log = (rep_out(tmp_path) / "matrix-0.log").read_text(encoding="utf-8")
    for stratum in V7.STRATA:
        names = [r["name"] for r in PLAN if r["stratum"] == stratum]
        records = [rep_record(tmp_path, name) for name in names]
        assert REPORT.arm_block(stratum, records, planned=len(names)) in log


def test_five_workers_share_the_plan_by_position_with_their_own_ledgers_and_logs(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    children = []
    for worker in range(5):
        child = base.FakeChild()
        children.append(child)
        code = run_rep(
            tmp_path,
            repo,
            environ=base.env_with(),
            run_once=child,
            extra=["--worker", str(worker), "--workers", "5", "--max-runs", "3"],
        )
        assert code == 0
    for worker, child in enumerate(children):
        assert child.runs == [run["name"] for run in PLAN if run["index"] % 5 == worker][:3]
    names = {path.name for path in rep_out(tmp_path).iterdir()}
    for worker in range(5):
        assert V7.ledger_name(worker) in names and V7.log_name(worker) in names
    assert len(rep_stored(tmp_path)) == 15


def test_a_second_invocation_resumes_after_the_last_stored_record(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    first = base.FakeChild()
    run_rep(tmp_path, repo, environ=base.env_with(), run_once=first, extra=["--max-runs", "3"])
    before = {p.name: p.read_bytes() for p in rep_stored(tmp_path)}
    second = base.FakeChild()
    run_rep(tmp_path, repo, environ=base.env_with(), run_once=second, extra=["--max-runs", "2"])
    assert second.runs == [PLAN[3]["name"], PLAN[4]["name"]]
    assert all(p.read_bytes() == before[p.name] for p in rep_stored(tmp_path) if p.name in before)


# --- the folder names ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["h", "h-dry", "h-rep-dry", "u", "H-rep", "hh-rep"])
def test_a_live_replicate_run_refuses_a_folder_that_is_not_named_h_rep(
    tmp_path, monkeypatch, capsys, name
):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    code = run_rep(tmp_path, repo, environ=base.env_with(), run_once=child, folder=name)
    assert code == 2 and "'h-rep'" in capsys.readouterr().err and child.runs == []


@pytest.mark.parametrize("name", ["h-rep", "h-dry", "dry", "v7"])
def test_a_dry_replicate_run_refuses_a_folder_that_does_not_end_in_h_rep_dry(
    tmp_path, monkeypatch, capsys, name
):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild(dry=True)
    code = run_rep(tmp_path, repo, environ=dry_env(), run_once=child, folder=name, dry_run=True)
    assert code == 2 and "'h-rep-dry'" in capsys.readouterr().err and child.runs == []


def test_a_v7_run_refuses_the_folders_of_the_replicate(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    live = base.run_main(
        tmp_path, repo, environ=base.env_with(), run_once=child, out_root=rep_out(tmp_path)
    )
    dry = base.run_main(
        tmp_path,
        repo,
        environ=dry_env(),
        run_once=base.FakeChild(dry=True),
        out_root=rep_out(tmp_path, "h-rep-dry"),
        dry_run=True,
    )
    assert (live, dry) == (2, 2) and child.runs == []
    err = capsys.readouterr().err
    assert "'h'" in err and "'h-dry'" in err


# --- the registration ---------------------------------------------------------------------------


def test_a_missing_replicate_heading_refuses_before_any_call(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch, heading=False)
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    assert "replicate amendment" in capsys.readouterr().err and child.runs == []


def test_the_v7_heading_alone_does_not_register_the_replicate(tmp_path, monkeypatch, capsys):
    repo = base.make_repo(tmp_path, monkeypatch)  # a protocol with the v7 heading only
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    assert "replicate amendment" in capsys.readouterr().err and child.runs == []


def test_a_clock_before_the_replicate_commit_refuses(tmp_path, monkeypatch, capsys):
    future = (
        datetime.now(UTC).replace(year=datetime.now(UTC).year + 1).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    repo = make_repo(tmp_path, monkeypatch, committed=future)
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    err = capsys.readouterr().err
    assert "precedes the v7 replicate amendment commit" in err and child.runs == []


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"tags": ("eval-v6",)}, "cannot find the tag eval-v7"),
        ({"tags": ("eval-v7",)}, "cannot find the tag eval-v6"),
        ({"child_of_base": False}, "child of the tag eval-v6"),
        ({"changed": ("scripts/analyst_live_run.py", "docs/x.md")}, "docs/x.md"),
        ({"prompt_after": "A different prompt.\n"}, "prompt"),
        ({"live_script": base.BASE_SCRIPT}, "--hybrid"),
    ],
)
def test_the_tag_and_the_prompt_checks_of_v7_apply_to_the_replicate(
    tmp_path, monkeypatch, capsys, kwargs, message
):
    repo = make_repo(tmp_path, monkeypatch, **kwargs)
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    assert message in capsys.readouterr().err and child.runs == []


def test_the_key_and_the_limit_rules_of_v7_apply_to_the_replicate(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(key=None), run_once=child) == 2
    assert "GROQ_API_KEY" in capsys.readouterr().err
    assert run_rep(tmp_path, repo, environ=base.env_with(limit=None), run_once=child) == 2
    assert EV.SPEND_LIMIT_ENV in capsys.readouterr().err
    assert run_rep(tmp_path, repo, environ=base.env_with(limit="3.01"), run_once=child) == 2
    assert capsys.readouterr().err.startswith("!! ") and child.runs == []


def test_the_child_of_a_replicate_run_gets_the_tree_of_the_tag_and_the_hybrid_switch(
    tmp_path, monkeypatch
):
    repo = make_repo(tmp_path, monkeypatch)
    stub, state = base.make_stub(tmp_path)
    run_rep(
        tmp_path,
        repo,
        environ=base.env_with(),
        python=stub,
        state=state,
        extra=["--max-runs", "2"],
    )
    first, second = base.calls_of(state)
    assert first["marker"] == "v7" and first["effort"] == "low" and first["key_in_env"]
    assert first["argv"][-1] == "--hybrid" and second["argv"][-1] == "--hybrid"
    out = first["argv"][first["argv"].index("--out") + 1]
    assert out == str(rep_out(tmp_path) / f".raw-{PLAN[0]['name']}.json")


# --- the spend limit of the replicate alone -----------------------------------------------------


def test_the_spend_of_the_v7_folder_does_not_count_against_the_replicate(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    spent = EV.SpendLedger(base.out_of(tmp_path) / V7.ledger_name(0), limit_usd=3.0)
    spent.add("v7-earlier", 2.99)
    child = base.FakeChild()
    code = run_rep(
        tmp_path, repo, environ=base.env_with(limit="3"), run_once=child, extra=["--max-runs", "2"]
    )
    assert code == 0 and len(child.runs) == 2


def test_the_ledgers_of_the_replicate_workers_together_stop_a_worker(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    other = EV.SpendLedger(rep_out(tmp_path) / V7.ledger_name(1), limit_usd=3.0)
    other.add("earlier", 2.995)
    child = base.FakeChild(usage=(100_000, 5_000))
    code = run_rep(
        tmp_path,
        repo,
        environ=base.env_with(limit="3"),
        run_once=child,
        extra=["--worker", "0", "--workers", "3"],
    )
    assert code == 3 and len(child.runs) == 1
    err = capsys.readouterr().err
    assert "campaign total" in err and str(rep_out(tmp_path)) in err


# --- the campaigns never share a folder ---------------------------------------------------------


def make_v7_record(tmp_path, monkeypatch, *, dry=False):
    """The stored record of one v7 run, produced by the v7 runner in its own folder."""
    repo = make_repo(tmp_path, monkeypatch)
    if dry:
        code = base.run_main(
            tmp_path,
            repo,
            environ=dry_env(),
            run_once=base.FakeChild(dry=True),
            dry_run=True,
            extra=["--smoke-boxes", "1", "--max-runs", "1"],
        )
        assert code == 0
        return repo, base.stored(tmp_path, "h-dry")[0]
    code = base.run_main(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=base.FakeChild(),
        extra=["--max-runs", "1"],
    )
    assert code == 0
    return repo, base.stored(tmp_path)[0]


def test_a_replicate_run_refuses_a_folder_that_holds_a_v7_record(tmp_path, monkeypatch, capsys):
    repo, record = make_v7_record(tmp_path, monkeypatch)
    folder = rep_out(tmp_path)
    folder.mkdir(parents=True)
    (folder / record.name).write_bytes(record.read_bytes())
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    err = capsys.readouterr().err
    assert record.name in err and "not a replicate record" in err and child.runs == []


def test_a_v7_run_refuses_a_folder_that_holds_a_replicate_record(tmp_path, monkeypatch, capsys):
    repo = make_repo(tmp_path, monkeypatch)
    run_rep(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=base.FakeChild(),
        extra=["--max-runs", "1"],
    )
    record = rep_stored(tmp_path)[0]
    live = base.out_of(tmp_path)
    live.mkdir(parents=True)
    (live / record.name).write_bytes(record.read_bytes())
    child = base.FakeChild()
    assert base.run_main(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    err = capsys.readouterr().err
    assert record.name in err and "campaign entry 'replicate'" in err and child.runs == []


def test_a_dry_replicate_run_refuses_a_folder_that_holds_a_v7_dry_record(
    tmp_path, monkeypatch, capsys
):
    repo, record = make_v7_record(tmp_path, monkeypatch, dry=True)
    folder = rep_out(tmp_path, "h-rep-dry")
    folder.mkdir(parents=True)
    (folder / record.name).write_bytes(record.read_bytes())
    child = base.FakeChild(dry=True)
    code = run_rep(tmp_path, repo, environ=dry_env(), run_once=child, dry_run=True)
    assert code == 2 and "not a replicate record" in capsys.readouterr().err and child.runs == []


def test_a_dry_v7_run_refuses_a_folder_that_holds_a_replicate_dry_record(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    run_rep(
        tmp_path,
        repo,
        environ=dry_env(),
        run_once=base.FakeChild(dry=True),
        dry_run=True,
        extra=["--smoke-boxes", "1", "--max-runs", "1"],
    )
    record = rep_stored(tmp_path, "h-rep-dry")[0]
    folder = base.out_of(tmp_path, "h-dry")
    folder.mkdir(parents=True)
    (folder / record.name).write_bytes(record.read_bytes())
    child = base.FakeChild(dry=True)
    code = base.run_main(tmp_path, repo, environ=dry_env(), run_once=child, dry_run=True)
    assert code == 2 and "campaign entry 'replicate'" in capsys.readouterr().err
    assert child.runs == []


def test_every_record_of_the_folder_is_read_not_only_the_first(tmp_path, monkeypatch, capsys):
    repo, v7_record = make_v7_record(tmp_path, monkeypatch)
    run_rep(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=base.FakeChild(),
        extra=["--worker", "1", "--workers", "2", "--max-runs", "2"],
    )
    folder = rep_out(tmp_path)
    stray = folder / "v7-H-n1-e99-run1.json"  # sorts after the valid records, plans no run
    stray.write_bytes(v7_record.read_bytes())
    child = base.FakeChild()
    code = run_rep(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=child,
        extra=["--worker", "0", "--workers", "2"],
    )
    assert code == 2 and "v7-H-n1-e99-run1.json" in capsys.readouterr().err
    assert child.runs == []


def test_a_replicate_record_that_cannot_be_read_stops_the_folder_check(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    rep_out(tmp_path).mkdir(parents=True)
    (rep_out(tmp_path) / "v7-H-n1-e05-run1.json").write_text("{not json")
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    assert "cannot read" in capsys.readouterr().err and child.runs == []


def test_a_live_replicate_run_refuses_a_folder_that_holds_a_dry_run_record(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    run_rep(
        tmp_path,
        repo,
        environ=dry_env(),
        run_once=base.FakeChild(dry=True),
        dry_run=True,
        extra=["--smoke-boxes", "1", "--max-runs", "1"],
    )
    dry = rep_stored(tmp_path, "h-rep-dry")[0]
    live = rep_out(tmp_path)
    live.mkdir(parents=True)
    (live / dry.name).write_bytes(dry.read_bytes())
    child = base.FakeChild()
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    err = capsys.readouterr().err
    assert "dry-run record" in err and "h-rep-dry" in err and child.runs == []


def test_a_replicate_record_that_contradicts_the_design_is_stored_and_stops_the_worker(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)

    def two_requests(record):
        record["budget"]["model_requests"]["used"] = 2

    child = base.FakeChild(mutate=two_requests)
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    assert len(child.runs) == 1 and len(rep_stored(tmp_path)) == 1
    assert "contradicts arm H" in capsys.readouterr().err
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=base.FakeChild()) == 2


def test_a_child_that_refuses_to_start_stops_the_replicate_worker_without_a_record(
    tmp_path, monkeypatch, capsys
):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild({1: "exit2"}, echo="the child refused")
    assert run_rep(tmp_path, repo, environ=base.env_with(), run_once=child) == 2
    assert len(rep_stored(tmp_path)) == 1 and "refused to start" in capsys.readouterr().err
    assert not list(rep_out(tmp_path).glob(".raw-*"))


# --- the dry run --------------------------------------------------------------------------------


def test_a_dry_replicate_run_needs_no_key_no_limit_no_tag_and_no_heading(tmp_path, capsys):
    repo = base.dry_repo(tmp_path)
    child = base.FakeChild(dry=True)
    code = run_rep(
        tmp_path,
        repo,
        environ=dry_env(),
        run_once=child,
        dry_run=True,
        extra=["--smoke-boxes", "2"],
    )
    assert code == 0 and len(child.runs) == 6
    assert "no registration check" in capsys.readouterr().out
    for path in rep_stored(tmp_path, "h-rep-dry"):
        record = json.loads(path.read_text(encoding="utf-8"))
        assert record["dry_run"] is True
        assert record["evaluation_cell"]["rung"] == "eval-v7"
        assert record["evaluation_cell"]["campaign"] == "replicate"
    log = (rep_out(tmp_path, "h-rep-dry") / "matrix-0.log").read_text(encoding="utf-8")
    assert log.startswith("v7 replicate matrix: arm=H worker=0 of 1 dry run")


def test_a_dry_replicate_run_keeps_the_real_key_away_from_the_child(tmp_path):
    repo = base.dry_repo(tmp_path)
    child = base.FakeChild(dry=True)
    run_rep(
        tmp_path,
        repo,
        environ=base.env_with(),
        run_once=child,
        dry_run=True,
        extra=["--smoke-boxes", "1"],
    )
    assert child.envs and all("GROQ_API_KEY" not in env for env in child.envs)


def test_a_dry_replicate_run_marks_a_runner_error_record_with_the_campaign_too(tmp_path):
    repo = base.dry_repo(tmp_path)
    child = base.FakeChild({0: "nothing"}, dry=True)
    run_rep(
        tmp_path,
        repo,
        environ=dry_env(),
        run_once=child,
        dry_run=True,
        extra=["--smoke-boxes", "1", "--max-runs", "1"],
    )
    record = json.loads(rep_stored(tmp_path, "h-rep-dry")[0].read_text(encoding="utf-8"))
    assert record["status"] == "runner_error" and record["dry_run"] is True
    assert record["evaluation_cell"]["campaign"] == "replicate"


def test_the_smoke_boxes_option_still_needs_a_dry_run_in_the_replicate(tmp_path, monkeypatch):
    repo = make_repo(tmp_path, monkeypatch)
    child = base.FakeChild()
    code = run_rep(
        tmp_path, repo, environ=base.env_with(), run_once=child, extra=["--smoke-boxes", "2"]
    )
    assert code == 2 and child.runs == []
