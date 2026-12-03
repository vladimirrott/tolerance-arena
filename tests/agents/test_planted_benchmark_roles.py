# SPDX-License-Identifier: EUPL-1.2
"""The planted benchmark through the real roles on a fake wire (issue 25).

The omission role and the repair role run for real: Strands, the Groq model object, the request
admission hook and the controller. Only the provider is replaced by recorded answers on a mock
transport. The kernel is the analytic oracle. No network, no key and no CAD kernel.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import sys
from pathlib import Path

import httpx2
import pytest

from tolerance_arena.bindings import CONTRIBUTOR_BOUNDS

pytestmark = pytest.mark.agents

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "tests" / "data" / "planted"
KEY = "gsk-planted-roles-SECRET-value"


def load_bench():
    spec = importlib.util.spec_from_file_location(
        "planted_benchmark", ROOT / "scripts" / "planted_benchmark.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["planted_benchmark"] = module
    spec.loader.exec_module(module)
    return module


bench = load_bench()


def run_offline(tmp_path: Path, name: str, *, environ=None) -> tuple[dict, str, str]:
    out_json = tmp_path / f"{name}.json"
    out_md = tmp_path / f"{name}.md"
    code = bench.main(
        ["--kernel", "oracle", "--out-json", str(out_json), "--out-md", str(out_md)],
        environ={} if environ is None else environ,
    )
    assert code == 0
    return (
        json.loads(out_json.read_text("utf-8")),
        out_md.read_text("utf-8"),
        out_json.read_text("utf-8"),
    )


@pytest.fixture(scope="module")
def offline(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("offline")
    return run_offline(tmp, "first", environ={"GROQ_API_KEY": KEY})


def test_the_offline_omission_tallies_follow_the_scripted_recordings(offline):
    result, _, _ = offline
    methods = result["omission"]["tally"]["methods"]
    model = methods["model"]
    # Runs 0, 1, 3 and 4 of each variant propose coating; run 2 does not. 6 variants, 5 runs.
    assert (model["hit_top3"]["k"], model["hit_top3"]["n"]) == (24, 30)
    assert (model["hit_top1"]["k"], model["hit_top1"]["n"]) == (24, 30)
    # Half the coating cap lowers om-01 from 1.68 to 1.48 and no other variant below 1.5.
    assert (model["confirmed_flip"]["k"], model["confirmed_flip"]["n"]) == (19, 30)
    assert (model["false_alarm"]["k"], model["false_alarm"]["n"]) == (0, 15)
    assert model["not_scored"] == {"zero_model_calls": 0, "provider_error": 0, "rate_limit": 0}


def test_the_offline_baselines_are_scored_by_definition_and_by_seed(offline):
    result, _, _ = offline
    methods = result["omission"]["tally"]["methods"]
    variants = [c for c in result["cases"]["omission"] if c["kind"] == "variant"]
    first = sum(
        bench.random_ranking(case["case_id"], seed)[0] == "coating_mm"
        for case in variants
        for seed in bench.SEEDS
    )
    assert methods["random"]["hit_top1"]["k"] == first
    assert methods["random"]["hit_top3"]["k"] == 30
    assert (methods["random"]["false_alarm"]["k"], methods["random"]["false_alarm"]["n"]) == (
        15,
        15,
    )
    assert methods["random"]["confirmed_flip"]["k"] == 0
    assert methods["no_ai"]["hit_top3"]["k"] == 0 and methods["no_ai"]["hit_top3"]["n"] == 30
    assert methods["no_ai"]["false_alarm"]["k"] == 0 and methods["no_ai"]["false_alarm"]["n"] == 15


def test_the_offline_repair_tallies_follow_the_scripted_recordings(offline):
    result, _, _ = offline
    methods = result["repair"]["tally"]["methods"]
    model = methods["model"]
    # Radii sit 0.02, 0.05, 0.10, 0.20 and 0.30 mm above the smallest fix.
    # Compliant runs per case: 3, 1, 2, 1, 3, 3.
    assert (model["compliance"]["k"], model["compliance"]["n"]) == (13, 30)
    assert (model["source_fixed"]["k"], model["source_fixed"]["n"]) == (30, 30)
    assert (model["proposed"]["k"], model["proposed"]["n"]) == (30, 30)
    per_case = result["repair"]["tally"]["per_case"]
    expected = {"rp-01": 3, "rp-02": 1, "rp-03": 2, "rp-04": 1, "rp-05": 3, "rp-06": 3}
    assert {c: per_case[c]["model"]["compliance"]["k"] for c in expected} == expected
    # The blind optimizer sits just above the smallest fix: it meets the walls and misses the band
    # and the minimum-radius constraint.
    assert methods["optimizer"]["compliance"]["k"] == 20
    assert {c: per_case[c]["optimizer"]["compliance"]["k"] for c in expected} == {
        "rp-01": 5,
        "rp-02": 5,
        "rp-03": 0,
        "rp-04": 0,
        "rp-05": 5,
        "rp-06": 5,
    }
    assert (methods["no_ai"]["compliance"]["k"], methods["no_ai"]["compliance"]["n"]) == (0, 30)


def test_the_offline_costs_are_the_verifier_evaluations_the_runs_made(offline):
    result, _, _ = offline
    omission = result["omission"]["tally"]["methods"]
    # Entries per run: 3, 1, 2, 1, 3. Credits per run: 21 + 42 per entry.
    assert omission["model"]["cost"]["credits_total"] == 9 * (147 + 63 + 105 + 63 + 147)
    # An evaluation the verifier refuses before the kernel (a pin angle outside 0 to 90 degrees
    # under angular play) costs a credit and no query. In the five boxes that start at 0 and end at
    # 90 degrees, one angular-play proposal refuses 3 offsets at each end: 6 credits, 0 queries.
    # Angular play is proposed in runs 0, 2 and 4.
    model_cost = omission["model"]["cost"]
    assert model_cost["queries_total"] == model_cost["credits_total"] - 5 * 3 * 6
    assert omission["model"]["cost"]["credits_per_run"] == 105
    assert omission["model"]["cost"]["model_requests"] == 90
    assert omission["model"]["cost"]["tokens"] == 90 * 15
    assert omission["random"]["cost"]["queries_total"] == 0
    assert omission["no_ai"]["cost"]["credits_total"] == 0
    repair = result["repair"]["tally"]["methods"]
    assert repair["model"]["cost"]["credits_per_run"] == 1
    assert repair["model"]["cost"]["queries_per_run"] == 1
    assert repair["model"]["cost"]["model_requests"] == 90
    assert repair["optimizer"]["cost"]["queries_per_run"] == 15
    assert repair["optimizer"]["cost"]["credits_per_run"] == 15
    assert repair["no_ai"]["cost"]["queries_total"] == 0


def test_every_offline_number_is_labelled_as_scripted(offline, capsys):
    result, markdown, _ = offline
    assert result["mode"] == "offline"
    assert "scripted recordings" in result["label"]
    assert "not produced by a live model" in result["label"]
    assert markdown.splitlines()[2].startswith("**OFFLINE:")
    assert "scripted recordings" in markdown
    assert result["live"] is None
    assert result["protocol"]["runs_per_case"] == 5


def test_the_offline_run_prints_the_label_first(tmp_path, capsys):
    run_offline(tmp_path, "labelled")
    out = capsys.readouterr().out
    assert out.splitlines()[0] == bench.OFFLINE_LABEL


def test_the_output_names_the_command_the_hashes_and_the_scope(offline):
    result, markdown, _ = offline
    assert result["command"] == ".venv/bin/python scripts/planted_benchmark.py --kernel native"
    assert result["command"] in markdown
    assert result["case_files"] == bench.case_files_sha256(DATA)
    assert result["case_files"]["combined"] in markdown
    assert result["recordings_sha256"] in markdown
    assert "no claim of a difference" in markdown
    assert "—" not in markdown and "–" not in markdown


def test_a_second_offline_run_reproduces_the_json_byte_for_byte(offline, tmp_path):
    _, _, first = offline
    _, _, second = run_offline(tmp_path, "second")
    assert second == first


def test_the_offline_run_never_reads_or_writes_the_key(offline, tmp_path):
    _, markdown, text = offline
    assert KEY not in text and KEY not in markdown


def test_the_scan_found_no_ground_truth_in_any_request_the_roles_sent(offline):
    result, _, _ = offline
    scan = result["prompt_scan"]
    assert scan["requests_scanned"] == 180
    assert scan["leaks"] == []


# --- the ground truth stays out of every prompt -------------------------------------------------


@pytest.fixture(scope="module")
def raw_run():
    public = bench.load_public_cases(DATA)
    recordings = bench.load_json(DATA / bench.RECORDINGS_FILE)

    reads = []
    original = bench.load_answers

    def spy(*args, **kwargs):
        reads.append(args)
        return original(*args, **kwargs)

    bench.load_answers = spy
    try:
        raw = asyncio.run(
            bench.execute(
                public=public,
                kernel=bench.Kernel("oracle"),
                live=False,
                key=bench.OFFLINE_PLACEHOLDER_KEY,
                recordings=recordings,
            )
        )
    finally:
        bench.load_answers = original
    raw["answer_file_reads"] = reads
    return raw


def test_running_the_roles_never_opens_an_answer_file(raw_run):
    assert raw_run["answer_file_reads"] == []
    assert len(raw_run["omission"]) == 9 * 5 * 3
    assert len(raw_run["repair"]) == 6 * 5 * 3


def test_no_prompt_of_any_case_holds_its_planted_truth(raw_run):
    answers = bench.load_answers(DATA)
    assert len(raw_run["bodies"]) == 180
    for item in raw_run["bodies"]:
        table = answers.omission if item["task"] == "omission" else answers.repair
        text = json.dumps(item["body"], sort_keys=True)
        assert bench.leaks_in(text, table[item["case_id"]]) == [], (item["task"], item["case_id"])
    assert bench.scan_prompts(raw_run["bodies"], answers)["leaks"] == []


def first_requests(raw_run, task):
    return [
        item
        for item in raw_run["bodies"]
        if item["task"] == task
        and not any(m["role"] in ("tool", "assistant") for m in item["body"]["messages"])
    ]


def test_every_first_omission_prompt_names_the_three_contributors_alike(raw_run):
    answers = bench.load_answers(DATA)
    firsts = first_requests(raw_run, "omission")
    assert len(firsts) == 45
    for item in firsts:
        text = json.dumps(item["body"], sort_keys=True)
        counts = {name: text.count(name) for name in CONTRIBUTOR_BOUNDS}
        assert len(set(counts.values())) == 1, counts
        assert not bench.vocabulary_skew(text, answers.omission[item["case_id"]])


def test_the_first_omission_prompt_is_the_same_for_every_case_except_the_box(raw_run):
    firsts = first_requests(raw_run, "omission")
    system = {item["body"]["messages"][0]["content"] for item in firsts}
    assert len(system) == 1
    tools = {json.dumps(item["body"].get("tools"), sort_keys=True) for item in firsts}
    assert len(tools) == 1


def test_a_planted_answer_in_a_prompt_is_found(raw_run):
    answers = bench.load_answers(DATA)
    bodies = json.loads(json.dumps(raw_run["bodies"]))
    repair_item = next(i for i in bodies if i["task"] == "repair")
    truth = answers.repair[repair_item["case_id"]]
    repair_item["body"]["messages"][0]["content"] += " " + truth["hidden_constraint_text"]
    leaks = bench.scan_prompts(bodies, answers)["leaks"]
    assert any(repair_item["case_id"] in leak for leak in leaks)


def test_a_planted_number_in_a_prompt_is_found(raw_run):
    answers = bench.load_answers(DATA)
    bodies = json.loads(json.dumps(raw_run["bodies"]))
    item = next(i for i in bodies if i["task"] == "repair" and i["case_id"] == "rp-05")
    item["body"]["messages"][0]["content"] += " the limit is 46.55 here"
    assert bench.scan_prompts(bodies, answers)["leaks"]


def test_a_prompt_that_favours_the_flipper_is_found(raw_run):
    answers = bench.load_answers(DATA)
    bodies = json.loads(json.dumps(raw_run["bodies"]))
    item = next(i for i in bodies if i["task"] == "omission" and i["case_id"] == "om-01")
    item["body"]["messages"][0]["content"] += " Consider coating_mm first."
    leaks = bench.scan_prompts(bodies, answers)["leaks"]
    assert any("names the flipper" in leak for leak in leaks)


def test_the_design_notes_reach_the_model_and_carry_no_constraint(raw_run):
    public = bench.load_public_cases(DATA)
    answers = bench.load_answers(DATA)
    firsts = {item["case_id"]: item for item in first_requests(raw_run, "repair")}
    for case in public.repair:
        text = json.dumps(firsts[case.case_id]["body"], sort_keys=True)
        assert case.design_note in text
        assert answers.repair[case.case_id]["hidden_constraint_text"] not in text


# --- live mode on a fake wire -------------------------------------------------------------------


class FakeGroq:
    """Answers any role: propose once, then submit. Counts every request it receives."""

    def __init__(self, *, rate_limit_after: int | None = None) -> None:
        self.requests = 0
        self.rate_limit_after = rate_limit_after

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self._handle)

    def _handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests += 1
        if self.rate_limit_after is not None and self.requests > self.rate_limit_after:
            return httpx2.Response(
                429, headers={"retry-after": "7"}, json={"error": {"message": "rate limited"}}
            )
        body = json.loads(request.content)
        tools = {tool["function"]["name"] for tool in body["tools"]}
        told = any(message["role"] == "tool" for message in body["messages"])
        if "propose_contributors" in tools:
            if told:
                return self._reply("OmissionSubmission", {"summary": "Candidate assumptions only."})
            proposal = {
                "contributor": "coating_mm",
                "lower": 0.0,
                "upper": 0.2,
                "rationale": "A coating may be left out of the declared problem.",
            }
            return self._reply("propose_contributors", {"proposals": [proposal]})
        if told:
            return self._reply("RepairSubmission", {"summary": "Review the cited proposal."})
        text = json.dumps(body["messages"])
        source = re.search(r"res-[0-9a-f]{16}", text)
        assert source is not None
        return self._reply(
            "propose_revision",
            {
                "binding_id": "obstacle_placement_radius",
                "new_nominal_value_mm": 46.9,
                "rationale": "Increase the declared radius for the cited source case.",
                "evidence_ids": [source.group(0)],
            },
        )

    @staticmethod
    def _reply(name: str, arguments: dict) -> httpx2.Response:
        call = {
            "id": "call_1",
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }
        message = {"role": "assistant", "content": None, "tool_calls": [call]}
        return httpx2.Response(
            200,
            json={
                "id": "x",
                "object": "chat.completion",
                "created": 0,
                "model": "m",
                "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )


def live_args(tmp_path, budget):
    return [
        "--live",
        "--max-calls",
        str(budget),
        "--pause-s",
        "0",
        "--kernel",
        "oracle",
        "--out-json",
        str(tmp_path / "live.json"),
        "--out-md",
        str(tmp_path / "live.md"),
    ]


def test_live_mode_stops_before_a_run_that_could_pass_the_call_ceiling(tmp_path, capsys):
    groq = FakeGroq()
    code = bench.main(
        live_args(tmp_path, 12), environ={"GROQ_API_KEY": KEY}, transport=groq.transport()
    )
    out = capsys.readouterr().out
    assert code == 0
    result = json.loads((tmp_path / "live.json").read_text("utf-8"))
    assert result["mode"] == "live"
    assert result["live"]["max_calls"] == 12
    assert groq.requests <= 12
    assert result["live"]["calls_used"] == groq.requests == 10
    assert result["live"]["stopped"] == "max_calls"
    assert result["live"]["model_runs_not_started"] > 0
    model = result["omission"]["tally"]["methods"]["model"]
    assert model["hit_top3"]["n"] + model["false_alarm"]["n"] == 5
    assert "LIVE:" in out.splitlines()[0]
    assert "scripted" not in result["label"]
    assert result["prompt_scan"] is None
    for text in (
        out,
        (tmp_path / "live.json").read_text("utf-8"),
        (tmp_path / "live.md").read_text("utf-8"),
    ):
        assert KEY not in text


def test_live_mode_publishes_a_rate_limit_and_stops(tmp_path):
    groq = FakeGroq(rate_limit_after=0)
    code = bench.main(
        live_args(tmp_path, 40), environ={"GROQ_API_KEY": KEY}, transport=groq.transport()
    )
    assert code == 0
    result = json.loads((tmp_path / "live.json").read_text("utf-8"))
    assert groq.requests == 1
    assert result["live"]["stopped"] == "provider_rate_limited"
    model = result["omission"]["tally"]["methods"]["model"]
    assert model["not_scored"]["rate_limit"] == 1
    assert model["hit_top3"]["n"] == 0 and model["false_alarm"]["n"] == 0
    assert result["live"]["calls_used"] == 1


def test_live_mode_never_overwrites_an_earlier_record(tmp_path, capsys):
    groq = FakeGroq()
    args = live_args(tmp_path, 8)
    assert bench.main(args, environ={"GROQ_API_KEY": KEY}, transport=groq.transport()) == 0
    first = (tmp_path / "live.json").read_text("utf-8")
    before = groq.requests
    assert bench.main(args, environ={"GROQ_API_KEY": KEY}, transport=groq.transport()) == 2
    assert groq.requests == before
    assert (tmp_path / "live.json").read_text("utf-8") == first


def test_live_mode_uses_only_the_registered_model_and_effort(tmp_path):
    seen = []

    def spy(request):
        seen.append(json.loads(request.content))
        return FakeGroq()._handle(request)

    code = bench.main(
        live_args(tmp_path, 4),
        environ={"GROQ_API_KEY": KEY},
        transport=httpx2.MockTransport(spy),
    )
    assert code == 0
    assert seen
    assert {body["model"] for body in seen} == {"qwen/qwen3.8-27b"}
    assert {body["reasoning_effort"] for body in seen} == {"low"}


# --- the committed report ------------------------------------------------------------------------


def test_the_committed_report_is_what_the_script_renders_from_the_committed_json():
    committed = json.loads((ROOT / "docs" / "evaluation.json").read_text("utf-8"))
    markdown = (ROOT / "docs" / "evaluation.md").read_text("utf-8")
    assert markdown == bench.render_markdown(committed).rstrip("\n") + "\n"


def test_the_committed_json_names_the_current_case_files_and_recordings():
    committed = json.loads((ROOT / "docs" / "evaluation.json").read_text("utf-8"))
    assert committed["case_files"] == bench.case_files_sha256(DATA)
    assert committed["recordings_sha256"] == bench._file_sha256(DATA / bench.RECORDINGS_FILE)
    assert committed["mode"] == "offline"
    assert committed["kernel"] == "native"


def test_a_fresh_offline_run_reproduces_the_committed_json(offline):
    fresh, _, _ = offline
    committed = json.loads((ROOT / "docs" / "evaluation.json").read_text("utf-8"))
    # The committed file used the OCCT kernel; this run used the oracle. The kernel is the only
    # field that differs, and every count is equal.
    assert fresh.pop("kernel") == "oracle"
    committed.pop("kernel")
    assert fresh == committed


def test_live_mode_writes_nothing_when_its_output_would_hold_the_key(tmp_path, monkeypatch, capsys):
    original = bench.build_result

    def leaking(**kwargs):
        result = original(**kwargs)
        result["live"]["stopped"] = f"leaked {KEY}"
        return result

    monkeypatch.setattr(bench, "build_result", leaking)
    groq = FakeGroq()
    code = bench.main(
        live_args(tmp_path, 8), environ={"GROQ_API_KEY": KEY}, transport=groq.transport()
    )
    out = capsys.readouterr().out
    assert code == 2
    assert KEY not in out
    assert not (tmp_path / "live.json").exists() and not (tmp_path / "live.md").exists()


def test_live_mode_removes_the_key_from_its_own_environment_before_the_worker_starts(
    tmp_path, monkeypatch
):
    for marker in bench.GATE_MARKERS:
        monkeypatch.delenv(marker, raising=False)
    monkeypatch.setenv("GROQ_API_KEY", KEY)
    groq = FakeGroq()
    assert bench.main(live_args(tmp_path, 4), transport=groq.transport()) == 0
    import os

    assert "GROQ_API_KEY" not in os.environ
    assert KEY not in (tmp_path / "live.json").read_text("utf-8")


def test_the_offline_mode_does_not_use_the_provider_key(tmp_path):
    seen = []
    original = bench.execute

    async def spy(**kwargs):
        seen.append(kwargs["key"])
        return await original(**kwargs)

    bench.execute = spy
    try:
        run_offline(tmp_path, "nokey", environ={"GROQ_API_KEY": KEY})
    finally:
        bench.execute = original
    assert seen == [bench.OFFLINE_PLACEHOLDER_KEY]
