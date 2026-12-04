# SPDX-License-Identifier: EUPL-1.2
"""The two read-only evidence routes of the local API: determinism and the AI adversary.

Both answer from the committed records of a source checkout (``api_adversary.py`` builds the
documents and has its own tests). These tests cover the routes: the answer equals the document, an
install without the records answers 404 with a named code, a damaged record answers 500 with no
path in the message, a wrong method is 405, and the documents are built once per process.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tolerance_arena import api, api_adversary, omissions_api

REPO = Path(__file__).resolve().parents[1]
DETERMINISM = "/api/v1/determinism"
ADVERSARY = "/api/v1/adversary"


def call(
    app: api.ApiApp, method: str, path: str, payload: object = None
) -> omissions_api.ApiResponse:
    """One JSON request through the dispatcher; a file answer would be a test failure here."""
    response = app.dispatch(method, path, payload)
    assert isinstance(response, omissions_api.ApiResponse), type(response)
    return response


def make_app(tmp_path: Path, **kw: object) -> api.ApiApp:
    return api.ApiApp(tmp_path / "runs", exporter=lambda *_: {}, **kw)  # type: ignore[arg-type]


def as_json(value: object) -> object:
    return json.loads(json.dumps(value))


def test_the_determinism_route_answers_with_the_document(tmp_path: Path) -> None:
    app = make_app(tmp_path, evidence_root=REPO)
    response = call(app, "GET", DETERMINISM, None)
    assert response.status == 200
    assert as_json(response.body) == as_json(api_adversary.determinism_document(REPO))
    assert len(response.body["statements"]) >= 12


def test_the_adversary_route_answers_with_the_document(tmp_path: Path) -> None:
    app = make_app(tmp_path, evidence_root=REPO)
    response = call(app, "GET", ADVERSARY, None)
    assert response.status == 200
    assert as_json(response.body) == as_json(api_adversary.adversary_document(REPO))
    assert response.body["needle"]["hits"]["n"] > 0


@pytest.mark.parametrize("route", [DETERMINISM, ADVERSARY])
def test_a_install_without_the_records_answers_404_with_a_code(tmp_path: Path, route: str) -> None:
    app = make_app(tmp_path, evidence_root=None)
    response = call(app, "GET", route, None)
    assert response.status == 404
    assert response.body["error"]["code"] == "records_not_available"
    assert "checkout" in response.body["error"]["message"]


@pytest.mark.parametrize("route", [DETERMINISM, ADVERSARY])
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_a_wrong_method_is_405(tmp_path: Path, route: str, method: str) -> None:
    app = make_app(tmp_path, evidence_root=REPO)
    response = call(app, method, route, {})
    assert (response.status, response.body["error"]["code"]) == (405, "method_not_allowed")


@pytest.mark.parametrize("route", [DETERMINISM, ADVERSARY])
def test_a_damaged_checkout_answers_500_and_names_no_path(tmp_path: Path, route: str) -> None:
    broken = tmp_path / "checkout"
    (broken / "assets" / "evaluation").mkdir(parents=True)
    app = make_app(tmp_path, evidence_root=broken)
    response = call(app, "GET", route, None)
    assert response.status == 500
    assert response.body["error"]["code"] == "evidence_unreadable"
    assert str(tmp_path) not in json.dumps(response.body)


def test_each_document_is_built_once_per_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = {"adversary": 0, "determinism": 0}

    def fake_adversary(root: object) -> dict[str, object]:
        calls["adversary"] += 1
        return {"needle": {"hits": {"k": 1, "n": 2}}}

    def fake_determinism(root: object) -> dict[str, object]:
        calls["determinism"] += 1
        return {"statements": []}

    monkeypatch.setattr(api_adversary, "adversary_document", fake_adversary)
    monkeypatch.setattr(api_adversary, "determinism_document", fake_determinism)
    app = make_app(tmp_path, evidence_root=REPO)
    for _ in range(3):
        assert call(app, "GET", ADVERSARY, None).status == 200
        assert call(app, "GET", DETERMINISM, None).status == 200
    assert calls == {"adversary": 1, "determinism": 1}


def test_the_query_string_cannot_change_the_answer(tmp_path: Path) -> None:
    app = make_app(tmp_path, evidence_root=REPO)
    plain = call(app, "GET", ADVERSARY, None)
    with_query = call(app, "GET", ADVERSARY + "?root=/etc", None)
    assert as_json(plain.body) == as_json(with_query.body)
