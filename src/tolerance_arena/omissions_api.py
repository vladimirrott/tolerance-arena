# SPDX-License-Identifier: EUPL-1.2
"""The minimal API route for the omission report (issue 22).

The local API (issue 11) mounts these handlers. They are framework-free on purpose: a handler
takes the decoded JSON body and returns a status and a JSON body, so the route contract is tested
without a web server and the verifier keeps running without one. No path is accepted from a
caller; the API passes the stored record it already owns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tolerance_arena import models as m
from tolerance_arena import omissions

REPORT_ROUTE = "/api/v1/omissions/report"
ADOPT_ROUTE = "/api/v1/omissions/adoptions"


@dataclass(frozen=True)
class ApiResponse:
    status: int
    body: dict[str, Any]


def _error(status: int, code: str, message: str) -> ApiResponse:
    return ApiResponse(status, {"error": {"code": code, "message": message}})


def report_route(payload: object) -> ApiResponse:
    """POST /api/v1/omissions/report with ``{"record": <stored omission record>}``."""
    if type(payload) is not dict or set(payload) != {"record"}:
        return _error(422, "invalid_request", "the body must hold exactly one record")
    try:
        report = omissions.report_from_record(payload["record"])
    except omissions.OmissionError as exc:
        return _error(422, "invalid_record", str(exc))
    return ApiResponse(200, {"report": dict(report)})


def adopt_route(payload: object) -> ApiResponse:
    """POST /api/v1/omissions/adoptions with a specification document and one proposal."""
    if type(payload) is not dict or set(payload) != {"specification", "proposal"}:
        return _error(
            422, "invalid_request", "the body must hold exactly specification and proposal"
        )
    try:
        spec = m.parse_spec_document(payload["specification"])
    except m.SpecError as exc:
        return _error(422, "invalid_specification", str(exc))
    proposal = omissions.validate_proposal(payload["proposal"])
    if isinstance(proposal, omissions.RejectedProposal):
        return _error(422, proposal.code, proposal.reason)
    try:
        revision = omissions.adopt_contributor(spec, proposal)
    except omissions.OmissionError as exc:
        return _error(422, "invalid_proposal", str(exc))
    return ApiResponse(200, {"revision": revision.as_json()})


_ROUTES = {
    ("POST", REPORT_ROUTE): report_route,
    ("POST", ADOPT_ROUTE): adopt_route,
}


def dispatch(method: str, path: str, payload: object) -> ApiResponse:
    """Route one request. An unknown path is 404 and a known path with another method is 405."""
    handler = _ROUTES.get((method, path))
    if handler is not None:
        return handler(payload)
    if any(route_path == path for _, route_path in _ROUTES):
        return _error(405, "method_not_allowed", f"{method} is not allowed on {path}")
    return _error(404, "not_found", f"no route for {path}")
