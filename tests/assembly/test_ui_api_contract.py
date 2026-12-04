# SPDX-License-Identifier: EUPL-1.2
"""docs/ui-api-contract.md names every UI route and type, and its examples keep the live keys.

The page lists what the browser sends and gets. A page that drifts from the server misleads the
people who build the UI, so each claim that can be checked is: every route constant of the API
module is in the page, every exported TypeScript name is in the page, every example block is
valid JSON, and each example has the keys of an answer the server gives now (the kernel replaced
by the stand-in measurer, the evidence documents built from the committed records).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from test_api_analyze import call, finish, make_app, start

from tolerance_arena import api, api_adversary

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "docs" / "ui-api-contract.md"
API_FILES = ("client.ts", "analyze.ts", "adversary.ts")
EXAMPLE = re.compile(r"<!-- example: ([a-z0-9-]+) -->\n```json\n(.*?)\n```", re.DOTALL)
EXPORT = re.compile(r"^export (?:async )?(?:interface|type|class|function|const) (\w+)", re.M)


def text() -> str:
    return DOC.read_text(encoding="utf-8")


def examples() -> dict[str, Any]:
    found = {name: json.loads(body) for name, body in EXAMPLE.findall(text())}
    assert found, "the page holds no example block"
    return found


def test_every_route_of_the_api_module_is_in_the_page() -> None:
    page = text()
    routes = {
        api.MECHANISMS_ROUTE: "GET",
        api.RUNS_ROUTE: "GET",
        api.DETERMINISM_ROUTE: "GET",
        api.ADVERSARY_ROUTE: "GET",
        api.EVALUATE_ROUTE: "POST",
    }
    for route, method in routes.items():
        assert f"`{method} {route}`" in page, route
    assert f"`POST {api.RUNS_ROUTE}` (kind `assembly`)" in page
    for action, method in (
        ("status", "GET"),
        ("findings", "GET"),
        ("replay", "POST"),
        ("cancel", "POST"),
    ):
        assert f"`{method} {api.RUNS_ROUTE}/{{id}}/{action}`" in page, action
    assert f"`GET {api.RUNS_ROUTE}/{{id}}/artifacts/{{name}}`" in page


def test_every_exported_typescript_name_of_the_api_files_is_in_the_page() -> None:
    page = text()
    missing = []
    for name in API_FILES:
        source = (REPO / "web" / "src" / "api" / name).read_text(encoding="utf-8")
        exported = EXPORT.findall(source)
        assert exported, name
        missing += [f"{name}: {symbol}" for symbol in exported if f"`{symbol}`" not in page]
    assert missing == []


def test_every_example_block_is_valid_json_with_a_name_the_page_uses() -> None:
    assert len(examples()) >= 15


def keys(value: object) -> set[str]:
    assert isinstance(value, dict), type(value)
    return set(value)


@pytest.fixture()
def live(tmp_path: Path) -> dict[str, Any]:
    """Answers of a stand-in server for one verify run, one sweep and the catalog."""
    app = make_app(tmp_path)
    flap = start(app, mechanism="hinged-flap-post", analysis="verify", q=30, delta_mm=0)
    verify_status = finish(app, flap)
    sweep = start(app, mechanism="hinged-flap-post", analysis="sweep", q_count=4, delta_count=3)
    finish(app, sweep)
    answers: dict[str, Any] = {
        "mechanisms": call(app, "GET", "/api/v1/mechanisms", None).body,
        "runs": call(app, "GET", "/api/v1/runs", None).body,
        "status": verify_status,
        "findings": call(app, "GET", f"/api/v1/runs/{flap}/findings", None).body,
        "sweep_findings": call(app, "GET", f"/api/v1/runs/{sweep}/findings", None).body,
        "replay": call(app, "POST", f"/api/v1/runs/{flap}/replay", {}).body,
    }
    return answers


def test_the_status_example_has_the_keys_of_a_live_status(live: dict[str, Any]) -> None:
    shown = examples()
    assert keys(shown["status-completed"]) == keys(live["status"])
    assert keys(shown["status-running"]) == keys(live["status"])
    assert keys(shown["status-cancelled"]) == keys(live["status"])
    assert keys(shown["status-completed"]["progress"]) == keys(live["status"]["progress"])
    assert keys(shown["status-completed"]["summary"]) == keys(live["status"]["summary"])


def test_the_run_list_and_the_accepted_answer_have_live_keys(live: dict[str, Any]) -> None:
    shown = examples()
    assert keys(shown["runs"]) == keys(live["runs"]) == {"runs"}
    assert keys(shown["runs"]["runs"][0]) == keys(live["runs"]["runs"][0])
    accepted = {"run_id", "status", "status_url", "findings_url"}
    assert keys(shown["post-accepted"]) == accepted


def test_the_findings_and_replay_examples_have_live_keys(live: dict[str, Any]) -> None:
    shown = examples()
    assert keys(shown["findings-verify"]) == keys(live["findings"])
    assert keys(shown["findings-sweep"]) == keys(live["sweep_findings"])
    # The built-in pin answers through its own fixture path: no focus pose and no grid.
    assert keys(shown["findings-pin"]) == {"run_id", "status", "conclusion", "scope", "findings"}
    assert keys(shown["findings-sweep"]["grid"]) == keys(live["sweep_findings"]["grid"])
    assert keys(shown["replay"]) == keys(live["replay"])
    extra = {"scenario_id", "verdict_match", "numerical_match"}
    assert keys(shown["replay-pin"]) == keys(live["replay"]) | extra
    assert keys(shown["cancel"]) == {"run_id", "status"}


def test_the_catalog_example_has_the_keys_of_the_live_catalog(live: dict[str, Any]) -> None:
    shown = examples()["mechanisms"]
    assert keys(shown) == keys(live["mechanisms"])
    assert keys(shown["limits"]) == keys(live["mechanisms"]["limits"])
    assert keys(shown["mechanisms"][0]) == keys(live["mechanisms"]["mechanisms"][0])


def test_the_evidence_examples_have_the_keys_of_the_documents() -> None:
    shown = examples()
    assert keys(shown["determinism"]) == keys(api_adversary.determinism_document(REPO))
    assert keys(shown["adversary"]) == keys(api_adversary.adversary_document(REPO))
    needle = api_adversary.adversary_document(REPO)["needle"]
    assert keys(shown["adversary-needle"]["needle"]) == keys(needle)
    statement = api_adversary.determinism_document(REPO)["statements"][0]
    assert keys(shown["determinism"]["statements"][0]) == keys(statement)


def test_the_refusal_table_lists_the_codes_the_code_raises() -> None:
    page = text()
    for code in (
        "unknown_mechanism",
        "invalid_pose",
        "invalid_budget",
        "invalid_grid",
        "invalid_request",
        "invalid_json",
        "body_too_large",
        "not_found",
        "method_not_allowed",
        "cross_origin",
        "busy",
        "run_terminal",
        "not_replayable",
        "rate_limited",
        "query_in_flight",
        "records_not_available",
    ):
        assert f"`{code}`" in page, code
