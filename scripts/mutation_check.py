# SPDX-License-Identifier: EUPL-1.2
"""Remove each guard once and confirm that a test fails.

Works on a copy of the tree, never on the checkout. For every mutant it asserts that the edit
matched exactly once, writes it, reads it back, clears bytecode, runs the whole suite under a time
and address-space cap, then restores the pristine bytes and compares hashes. A capped run is its own
outcome and never counts as a kill. The control run must pass before the batch and after it.

    .venv/bin/python scripts/mutation_check.py --workdir <empty scratch dir>
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import resource
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDRESS_SPACE_BYTES = 10 << 30
RUN_TIMEOUT_S = 300
# Test scopes for the agent-layer mutants: plain-Python layers, then those plus the Strands runtime.
AGENT_FAST = (
    "tests/test_agent_budget.py",
    "tests/test_agent_gateway.py",
    "tests/test_agent_schemas.py",
)
AGENT_ALL = (*AGENT_FAST, "tests/agents")
AGENT_ISOLATION = ("tests/test_agent_isolation.py", "tests/agents/test_isolation.py")


@dataclass(frozen=True)
class Mutant:
    name: str
    path: str
    old: str
    new: str
    note: str
    scope: tuple[str, ...] = ("tests",)  # test paths this mutant is run against


MUTANTS = [
    # verify.py: the verdict rules and the fail-closed paths
    Mutant(
        "V01",
        "src/tolerance_arena/verify.py",
        '"requirement_verdict": "indeterminate",',
        '"requirement_verdict": "satisfied",',
        "failed query reports satisfied",
    ),
    Mutant(
        "V02",
        "src/tolerance_arena/verify.py",
        '"minimum_distance_mm": None,',
        '"minimum_distance_mm": reference,',
        "failed query borrows the oracle value",
    ),
    Mutant(
        "V03",
        "src/tolerance_arena/verify.py",
        "if distance_mm <= settings.minimum_clearance_mm + settings.ambiguity_band_mm:",
        "if distance_mm < settings.minimum_clearance_mm + settings.ambiguity_band_mm:",
        "upper band edge open",
    ),
    Mutant(
        "V04",
        "src/tolerance_arena/verify.py",
        "if distance_mm < settings.minimum_clearance_mm - settings.ambiguity_band_mm:",
        "if distance_mm <= settings.minimum_clearance_mm - settings.ambiguity_band_mm:",
        "lower band edge closed",
    ),
    Mutant(
        "V05",
        "src/tolerance_arena/verify.py",
        "if not agrees:",
        "if False:",
        "classify ignores kernel/oracle mismatch",
    ),
    Mutant(
        "V06",
        "src/tolerance_arena/verify.py",
        "agrees = difference <= settings.oracle_tolerance_mm",
        "agrees = True",
        "evaluate never compares with the oracle",
    ),
    Mutant(
        "V07",
        "src/tolerance_arena/verify.py",
        "and not measurement.inner_solution",
        "and True",
        "inclusion evidence ignored",
    ),
    Mutant(
        "V08",
        "src/tolerance_arena/verify.py",
        'if "violated" in verdict_list:',
        'if "violated" in verdict_list and "indeterminate" not in verdict_list:',
        "indeterminate hides a violation",
    ),
    Mutant(
        "V09",
        "src/tolerance_arena/verify.py",
        "if not angles or not offsets:",
        "if False:",
        "empty grid accepted",
    ),
    Mutant(
        "V10",
        "src/tolerance_arena/verify.py",
        'frozen=True, extra="forbid", revalidate_instances="always", strict=True',
        'frozen=True, extra="forbid", revalidate_instances="always"',
        "scenario coerced, booleans and strings pass",
    ),
    Mutant(
        "V12",
        "src/tolerance_arena/verify.py",
        'if relation == "separated":',
        "if True:",
        "unknown relation can be satisfied",
    ),
    Mutant(
        "V13",
        "src/tolerance_arena/verify.py",
        'if relation != "separated":',
        "if False:",
        "violated drops relation_unclassified",
    ),
    Mutant(
        "V14",
        "src/tolerance_arena/verify.py",
        "except FixtureError as exc:",
        "except ZeroDivisionError as exc:",
        "fixture failure escapes as an exception",
    ),
    Mutant(
        "V15",
        "src/tolerance_arena/verify.py",
        'if not set(verdict_list) <= {"satisfied", "violated", "indeterminate"}:',
        "if False:",
        "unknown verdict accepted",
    ),
    Mutant(
        "V16",
        "src/tolerance_arena/verify.py",
        "minimum_measured_distance_mm=min(distances) if distances else None,",
        "minimum_measured_distance_mm=max(distances) if distances else None,",
        "sweep reports the largest gap",
    ),
    Mutant(
        "V17",
        "src/tolerance_arena/verify.py",
        "if not verdict_list:",
        "if False:",
        "empty campaign passes vacuously",
    ),
    # native.py: the kernel adapter
    Mutant(
        "N01",
        "src/tolerance_arena/native.py",
        "if performed is False or not done:",
        "if False:",
        "IsDone not checked",
    ),
    Mutant(
        "N02",
        "src/tolerance_arena/native.py",
        "if count < 1:",
        "if False:",
        "NbSolution not checked",
    ),
    Mutant(
        "N03",
        "src/tolerance_arena/native.py",
        "if not math.isfinite(value):",
        "if False:",
        "non-finite distance accepted",
    ),
    Mutant(
        "N04",
        "src/tolerance_arena/native.py",
        "if value < 0.0:",
        "if False:",
        "negative distance accepted",
    ),
    Mutant(
        "N05",
        "src/tolerance_arena/native.py",
        "if shape is None or not shape:",
        "if False:",
        "empty shape accepted",
    ),
    Mutant(
        "N06",
        "src/tolerance_arena/native.py",
        "Extrema_ExtFlag.Extrema_ExtFlag_MIN",
        "Extrema_ExtFlag.Extrema_ExtFlag_MAX",
        "kernel asked for the maximum distance",
    ),
    Mutant(
        "N07",
        "src/tolerance_arena/native.py",
        "inner = bool(kernel.InnerSolution()) if done and count >= 1 else False",
        "inner = False",
        "inclusion flag never read",
    ),
    # fixture.py: the solids are what the spec says
    Mutant(
        "F01",
        "src/tolerance_arena/fixture.py",
        "if not solid.is_valid:",
        "if False:",
        "invalid solid accepted",
    ),
    Mutant(
        "F02",
        "src/tolerance_arena/fixture.py",
        "if not abs(solid.volume - expected_volume) <= VOLUME_RELATIVE_TOLERANCE"
        " * expected_volume:",
        "if False:",
        "volume not checked",
    ),
    Mutant(
        "F03",
        "src/tolerance_arena/fixture.py",
        "if not abs(got - want) <= tol:",
        "if False:",
        "axial interval, width and centre not checked",
    ),
    Mutant(
        "F04",
        "src/tolerance_arena/fixture.py",
        '    return check_cylinder(solid, name="pin", center_xy=centre)\n',
        "    return solid\n",
        "the pin is returned without its validity check",
        ("tests/test_native.py",),
    ),
    Mutant(
        "F05",
        "src/tolerance_arena/fixture.py",
        '    return check_cylinder(solid, name="obstacle", center_xy=centre)\n',
        "    return solid\n",
        "the obstacle is returned without its validity check",
        ("tests/test_native.py",),
    ),
    # oracle.py: the independent formula refuses bad input
    Mutant(
        "O01",
        "src/tolerance_arena/oracle.py",
        "if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in values):",
        "if False:",
        "oracle accepts booleans and strings",
    ),
    Mutant(
        "O02",
        "src/tolerance_arena/oracle.py",
        "if not all(math.isfinite(v) for v in values):",
        "if False:",
        "oracle accepts non-finite values",
    ),
    Mutant(
        "O03",
        "src/tolerance_arena/oracle.py",
        "<= ANGLE_RANGE_DEG[1]:",
        "< ANGLE_RANGE_DEG[1]:",
        "oracle rejects the 90 degree corner",
    ),
    # cli.py: exit codes and what is printed
    Mutant(
        "C01",
        "src/tolerance_arena/cli.py",
        "_EXIT_CODES.get(outcome, FAIL_CLOSED)",
        "_EXIT_CODES.get(outcome, 0)",
        "unknown outcome exits 0",
    ),
    Mutant(
        "C02", "src/tolerance_arena/cli.py", '"violated": 1,', '"violated": 0,', "violated exits 0"
    ),
    Mutant(
        "C03",
        "src/tolerance_arena/cli.py",
        "file=sys.stderr)\n        return FAIL_CLOSED\n\n\nif",
        "file=sys.stderr)\n        return 1\n\n\nif",
        "unexpected error exits 1",
    ),
    Mutant(
        "C04",
        "src/tolerance_arena/cli.py",
        "if not _DECIMAL.fullmatch(text):",
        "if False:",
        "numbers parsed by float(): underscores and spaces pass",
    ),
    Mutant(
        "C05",
        "src/tolerance_arena/cli.py",
        "return exc.code if isinstance(exc.code, int) else FAIL_CLOSED",
        "return 0",
        "usage errors exit 0",
    ),
    Mutant(
        "C06",
        "src/tolerance_arena/cli.py",
        '| {"environment": v.environment(), "scope_statement": VERIFY_SCOPE}',
        '| {"environment": v.environment()}',
        "verify JSON drops the scope statement",
    ),
    Mutant(
        "C07",
        "src/tolerance_arena/cli.py",
        "return exit_code_for(swept.campaign_conclusion)",
        "return 0",
        "sweep always exits 0",
    ),
    Mutant(
        "C08",
        "src/tolerance_arena/cli.py",
        "return exit_code_for(result.requirement_verdict)",
        "return 0",
        "verify always exits 0",
    ),
    Mutant(
        "W01",
        "src/tolerance_arena/worker.py",
        "child_end.close()  # the parent must not hold",
        "pass  # the parent must not hold",
        "parent keeps the child's pipe end, so a dead child never reads as EOF",
    ),
    Mutant(
        "W02",
        "src/tolerance_arena/worker.py",
        "if isinstance(reply_id, bool) or reply_id != request_id:",
        "if False:",
        "reply id not checked",
    ),
    Mutant(
        "W03",
        "src/tolerance_arena/worker.py",
        "if not _is_finite_number(distance) or distance < 0:  # type: ignore[operator]",
        "if False:  # type: ignore[operator]",
        "any distance accepted",
    ),
    Mutant(
        "W04",
        "src/tolerance_arena/worker.py",
        "or distance < 0:  # type: ignore[operator]",
        ":  # type: ignore[operator]",
        "negative distance accepted",
    ),
    Mutant(
        "W05",
        "src/tolerance_arena/worker.py",
        "process.terminate()",
        "pass",
        "reap never sends SIGTERM",
    ),
    Mutant(
        "W06",
        "src/tolerance_arena/worker.py",
        "if process.is_alive():\n        process.kill()",
        "if process.is_alive():\n        pass",
        "reap never sends SIGKILL",
    ),
    Mutant(
        "W07",
        "src/tolerance_arena/worker.py",
        "process.join(limits.terminate_grace_s)",
        "pass",
        "reap does not wait for the terminate grace",
    ),
    Mutant(
        "W08",
        "src/tolerance_arena/worker.py",
        "process.join(limits.kill_wait_s)",
        "pass",
        "reap does not wait after SIGKILL",
    ),
    Mutant(
        "W09",
        "src/tolerance_arena/worker.py",
        'if process.is_alive():\n        pid = getattr(process, "pid", None)',
        'if False:\n        pid = getattr(process, "pid", None)',
        "a process that survives SIGKILL is not reported",
    ),
    Mutant(
        "W10",
        "src/tolerance_arena/worker.py",
        "kind, raw = self._receive(self.limits.deadline_s)",
        "kind, raw = self._receive(3600.0)",
        "query deadline replaced by an hour",
        # One test, not the whole suite: every hang test would otherwise wait out its 25 s alarm,
        # and four such failures with the full suite's run time exceeded the 300 s cap.
        ("tests/test_worker.py::test_a_query_waits_for_its_own_deadline_not_a_longer_one",),
    ),
    Mutant(
        "W11",
        "src/tolerance_arena/worker.py",
        "if self._process is not None and not self._process.is_alive():",
        "if False:",
        "a worker that died while idle is not noticed",
    ),
    Mutant(
        "W12",
        "src/tolerance_arena/worker.py",
        'if exc.reason_code == "worker_protocol_error":',
        "if False:",
        "a worker that lied is kept",
    ),
    Mutant(
        "W13",
        "src/tolerance_arena/worker.py",
        "self._lock = threading.Lock()",
        'self._lock = type("L", (), {"__enter__": lambda s: 0, "__exit__": lambda s, *a: 0})()',
        "no lock around a query",
    ),
    Mutant(
        "W14",
        "src/tolerance_arena/worker.py",
        "if self._quarantined:",
        "if False:",
        "a quarantined slot is reused",
    ),
    Mutant(
        "W15",
        "src/tolerance_arena/worker.py",
        "self._quarantined = True",
        "self._quarantined = False",
        "a failed reap does not quarantine",
    ),
    Mutant(
        "W16",
        "src/tolerance_arena/worker.py",
        'raise NativeQueryError("worker_closed", "the worker was closed")',
        "pass",
        "a closed worker still answers",
    ),
    Mutant(
        "W17",
        "src/tolerance_arena/worker.py",
        'return "oversized", b""',
        'return "closed", b""',
        "an oversized reply reads as a crash",
    ),
    Mutant(
        "W19",
        "src/tolerance_arena/worker.py",
        '_REASON_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}")',
        '_REASON_CODE = re.compile(r".*", re.S)',
        "free text accepted as a reason code",
    ),
    Mutant(
        "W20",
        "src/tolerance_arena/worker.py",
        "detail = detail[:MAX_DETAIL_CHARS]",
        "detail = detail",
        "error detail not truncated",
    ),
    Mutant(
        "W21",
        "src/tolerance_arena/worker.py",
        "if len(raw) > max_bytes:",
        "if False:",
        "message size limit not enforced",
    ),
    Mutant(
        "W22",
        "src/tolerance_arena/worker.py",
        'message = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)',
        'message = json.loads(raw.decode("utf-8"))',
        "NaN and Infinity accepted on the wire",
    ),
    Mutant(
        "W23",
        "src/tolerance_arena/worker.py",
        'multiprocessing.get_context("spawn")',
        'multiprocessing.get_context("fork")',
        "worker forked instead of spawned",
    ),
    Mutant(
        "W24",
        "src/tolerance_arena/worker.py",
        'if kind != "message":',
        "if False:",
        "start-up failure not classified",
    ),
    Mutant(
        "W25",
        "src/tolerance_arena/worker.py",
        'if ready.get("type") != "ready":',
        "if False:",
        "first message not required to be ready",
    ),
    Mutant(
        "W26",
        "src/tolerance_arena/worker.py",
        'if request.get("type") == "shutdown":',
        "if False:",
        "child ignores the shutdown message",
    ),
    Mutant(
        "W27",
        "src/tolerance_arena/worker.py",
        'request_id = request.get("id")',
        "request_id = None",
        "child never echoes the request id",
    ),
    Mutant(
        "W28",
        "src/tolerance_arena/worker.py",
        'self._conn.send_bytes(encode_message({"type": "shutdown"}))',
        "pass",
        "close sends no shutdown message",
    ),
    Mutant(
        "W29",
        "src/tolerance_arena/worker.py",
        "self._process.join(self.limits.terminate_grace_s)",
        "pass",
        "close does not wait for a clean exit",
    ),
    Mutant(
        "W30",
        "src/tolerance_arena/worker.py",
        "except OSError as exc:\n                code = self._discard()",
        "except ZeroDivisionError as exc:\n                code = self._discard()",
        "a failed send is not handled",
    ),
    Mutant(
        "W31",
        "src/tolerance_arena/worker.py",
        "except (TypeError, ValueError) as exc:",
        "except ZeroDivisionError as exc:",
        "a reply that cannot be encoded kills the child",
    ),
    Mutant(
        "W32",
        "src/tolerance_arena/worker.py",
        "except Exception as exc:  # noqa: BLE001 - reported to the parent, never swallowed",
        "except ZeroDivisionError as exc:  # noqa: BLE001",
        "a handler exception kills the child",
    ),
    Mutant(
        "W33",
        "src/tolerance_arena/worker.py",
        "except FixtureError as exc:\n        return",
        "except ZeroDivisionError as exc:\n        return",
        "child does not turn a fixture error into a reply",
    ),
    Mutant(
        "W34",
        "src/tolerance_arena/worker.py",
        "or value <= 0",
        "or False",
        "a zero limit accepted",
    ),
    Mutant(
        "W35",
        "src/tolerance_arena/worker.py",
        "or not math.isfinite(value)",
        "or False",
        "a non-finite limit accepted",
    ),
    Mutant(
        "W36",
        "src/tolerance_arena/worker.py",
        "if isinstance(size, bool) or not isinstance(size, int) or size < 1024:",
        "if False:",
        "message size limit not validated",
    ),
    Mutant(
        "N08",
        "src/tolerance_arena/native.py",
        "if not _is_valid(label, shape):",
        "if False:",
        "invalid shape accepted",
    ),
    Mutant(
        "N09",
        "src/tolerance_arena/native.py",
        'raise NativeQueryError("kernel_exception", detail) from exc',
        'raise NativeQueryError("invalid_shape", detail) from exc',
        "a failing validity check reads as an invalid shape",
    ),
    Mutant(
        "D01",
        "src/tolerance_arena/doctor.py",
        'return bool(self.capabilities) and all(c.status == "ok" for c in self.capabilities)',
        'return all(c.status == "ok" for c in self.capabilities)',
        "an empty report reads as ok",
    ),
    Mutant(
        "D02",
        "src/tolerance_arena/doctor.py",
        "except Exception as exc:",
        "except ZeroDivisionError as exc:",
        "a check that raises crashes the doctor",
    ),
    Mutant(
        "D03",
        "src/tolerance_arena/doctor.py",
        "ok = difference <= v.ORACLE_TOLERANCE_MM  # a NaN difference compares false",
        "ok = True",
        "a wrong kernel gap reads as ok",
    ),
    Mutant(
        "D04",
        "src/tolerance_arena/doctor.py",
        "if exc.reason_code != expected:",
        "if False:",
        "a wrong reason code reads as ok",
    ),
    Mutant(
        "D05",
        "src/tolerance_arena/doctor.py",
        'problems.append(f"{expected}: answered with a distance")',
        "pass",
        "a distance for an invalid shape reads as ok",
    ),
    Mutant(
        "D06",
        "src/tolerance_arena/doctor.py",
        "restarted = worker.pid not in (None, before) and worker.generation > generation",
        "restarted = True",
        "no fresh process still reads as recovered",
    ),
    Mutant(
        "D07",
        "src/tolerance_arena/doctor.py",
        "if before is None:",
        "if False:",
        "a missing worker process is not reported",
    ),
    Mutant(
        "D08",
        "src/tolerance_arena/doctor.py",
        "agrees = abs(measurement.distance_mm - reference) <= v.ORACLE_TOLERANCE_MM",
        "agrees = True",
        "a wrong answer after recovery reads as ok",
    ),
    Mutant(
        "D09",
        "src/tolerance_arena/doctor.py",
        "return Outcome(difference <= v.ORACLE_TOLERANCE_MM, detail, measured)",
        "return Outcome(True, detail, measured)",
        "a wrong worker answer reads as ok",
    ),
    Mutant(
        "C09",
        "src/tolerance_arena/cli.py",
        "code = _check(args, worker.measure)",
        "code = _check(args, v.measure_scenario)",
        "verify and sweep skip the worker by default",
    ),
    Mutant(
        "C10",
        "src/tolerance_arena/cli.py",
        "if args.in_process:\n        return _check(args, v.measure_scenario)",
        "if False:\n        return _check(args, v.measure_scenario)",
        "--in-process is ignored",
    ),
    Mutant(
        "C11",
        "src/tolerance_arena/cli.py",
        "return 0 if report.ok else FAIL_CLOSED",
        "return 0",
        "doctor always exits 0",
    ),
    Mutant(
        "C12",
        "src/tolerance_arena/cli.py",
        "report = doctor.build_report(doctor.default_capabilities(worker))",
        "report = doctor.build_report([])",
        "doctor checks nothing by default",
    ),
    Mutant(
        "C13",
        "src/tolerance_arena/cli.py",
        '        f"abs_difference_mm: {_num(result.abs_difference_mm)}",\n',
        "",
        "the text report drops the oracle difference",
        ("tests/test_cli.py",),
    ),
    Mutant(
        "C14",
        "src/tolerance_arena/cli.py",
        '        f"relation: {result.relation}",\n',
        "",
        "the text report drops the geometry relation",
        ("tests/test_cli.py",),
    ),
    Mutant(
        "C15",
        "src/tolerance_arena/cli.py",
        "        f\"native_error: {safe_text(result.native_error or 'none')}\",\n",
        "",
        "the text report drops the native error code",
        ("tests/test_cli.py",),
    ),
    Mutant(
        "C16",
        "src/tolerance_arena/cli.py",
        "        return INTERRUPTED\n",
        "        return FAIL_CLOSED\n",
        "an interrupt exits 2 instead of 130",
        ("tests/test_cli.py",),
    ),
    # agent layer (issue 4): budget, gateway, schemas, tools, factory, provider
    Mutant(
        "AGB01",
        "src/tolerance_arena/agents/budget.py",
        "if self._used[resource] + amount > limit:",
        "if self._used[resource] + amount >= limit:",
        "limit reached one early",
        AGENT_FAST,
    ),
    Mutant(
        "AGB02",
        "src/tolerance_arena/agents/budget.py",
        "if self._used[resource] + amount > limit:",
        "if self._used[resource] > limit:",
        "reservation ignores its size",
        AGENT_FAST,
    ),
    Mutant(
        "AGB03",
        "src/tolerance_arena/agents/budget.py",
        "            self._check_time_locked()\n            limit = getattr(self.limits, resource)\n",
        "            limit = getattr(self.limits, resource)\n",
        "spending ignores the clock",
        AGENT_FAST,
    ),
    Mutant(
        "AGB04",
        "src/tolerance_arena/agents/budget.py",
        "if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1:",
        "if amount < 1:",
        "credit request accepts a bool or a float",
        AGENT_FAST,
    ),
    Mutant(
        "AGB05",
        "src/tolerance_arena/agents/budget.py",
        "if isinstance(value, bool) or not isinstance(value, int) or value < 1:",
        "if value < 1:",
        "limit accepts a bool or a float",
        AGENT_FAST,
    ),
    Mutant(
        "AGB06",
        "src/tolerance_arena/agents/budget.py",
        "if not math.isfinite(seconds) or seconds <= 0:",
        "if seconds <= 0:",
        "time limit accepts inf or NaN",
        AGENT_FAST,
    ),
    Mutant(
        "AGB07",
        "src/tolerance_arena/agents/budget.py",
        '"requested_evaluations": self._used["evaluation_credits"],',
        '"requested_evaluations": 0,',
        "requested evaluations never counted",
        AGENT_FAST,
    ),
    Mutant(
        "AGB08",
        "src/tolerance_arena/agents/budget.py",
        "    def check_time(self) -> None:\n        with self._lock:\n            self._check_time_locked()\n",
        "    def check_time(self) -> None:\n        return None\n",
        "check_time never raises",
        AGENT_FAST,
    ),
    Mutant(
        "AGG01",
        "src/tolerance_arena/agents/gateway.py",
        "            self._charge_dispatch()\n            batch = self._batch(raw)\n",
        "            batch = self._batch(raw)\n",
        "evaluate_scenarios is not charged a dispatch",
        AGENT_FAST,
    ),
    Mutant(
        "AGG02",
        "src/tolerance_arena/agents/gateway.py",
        '        self._charge_dispatch()\n        self._exact_keys(raw, frozenset(), "describe_problem")',
        '        self._exact_keys(raw, frozenset(), "describe_problem")',
        "describe_problem is not charged a dispatch",
        AGENT_FAST,
    ),
    Mutant(
        "AGG03",
        "src/tolerance_arena/agents/gateway.py",
        '        self._charge_dispatch()\n        body = self._exact_keys(raw, frozenset({"ids"}), "read_evidence")',
        '        body = self._exact_keys(raw, frozenset({"ids"}), "read_evidence")',
        "read_evidence is not charged a dispatch",
        AGENT_FAST,
    ),
    Mutant(
        "AGG04",
        "src/tolerance_arena/agents/gateway.py",
        "if not 1 <= len(scenarios) <= limit:",
        "if not len(scenarios) <= limit:",
        "an empty batch is accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG05",
        "src/tolerance_arena/agents/gateway.py",
        "if not 1 <= len(scenarios) <= limit:",
        "if not 1 <= len(scenarios):",
        "an oversized batch is accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG06",
        "src/tolerance_arena/agents/gateway.py",
        "self._budget.reserve_credits(len(batch))",
        "self._budget.reserve_credits(1)",
        "a batch reserves one credit, not its size",
        AGENT_FAST,
    ),
    Mutant(
        "AGG07",
        "src/tolerance_arena/agents/gateway.py",
        "            self._budget.note_invalid_proposal()\n",
        "            pass\n",
        "invalid proposals not counted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG08",
        "src/tolerance_arena/agents/gateway.py",
        "            self._budget.note_cache_hit()\n",
        "            pass\n",
        "cache hits not counted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG09",
        "src/tolerance_arena/agents/gateway.py",
        "if known is not None and known.minimum_distance_mm is not None:",
        "if known is not None:",
        "a failed query is served from the cache",
        AGENT_FAST,
    ),
    Mutant(
        "AGG10",
        "src/tolerance_arena/agents/gateway.py",
        "        self._budget.note_native_call()\n",
        "        pass\n",
        "native calls not counted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG11",
        "src/tolerance_arena/agents/gateway.py",
        '"offset_mm": scenario.offset_mm + 0.0',
        '"offset_mm": scenario.offset_mm',
        "-0.0 and 0.0 get two ids",
        AGENT_FAST,
    ),
    Mutant(
        "AGG12",
        "src/tolerance_arena/agents/gateway.py",
        "if recorded_digest != digest:",
        "if False:",
        "same request id with other arguments replays",
        AGENT_FAST,
    ),
    Mutant(
        "AGG13",
        "src/tolerance_arena/agents/gateway.py",
        "if request_id is not None and request_id in self._deliveries:",
        "if False:",
        "a retried delivery is charged again",
        AGENT_FAST,
    ),
    Mutant(
        "AGG14",
        "src/tolerance_arena/agents/gateway.py",
        "if size > MAX_RESULT_BYTES:",
        "if size > 10 * MAX_RESULT_BYTES:",
        "result size cap raised tenfold",
        AGENT_FAST,
    ),
    Mutant(
        "AGG15",
        "src/tolerance_arena/agents/gateway.py",
        "        if unknown or missing:\n",
        "        if missing:\n",
        "unknown argument keys accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG16",
        "src/tolerance_arena/agents/gateway.py",
        '        if result is None:\n            return {"id": key[:64], "status": "not_found"}',
        '        if False:\n            return {"id": key[:64], "status": "not_found"}',
        "an unknown id is not reported as not_found",
        AGENT_FAST,
    ),
    Mutant(
        "AGG17",
        "src/tolerance_arena/agents/gateway.py",
        '        if not verdicts:\n            return "inconclusive"',
        '        if not verdicts:\n            return "no_failure_found"',
        "nothing measured reads as a clean run",
        AGENT_FAST,
    ),
    Mutant(
        "AGG18",
        "src/tolerance_arena/agents/gateway.py",
        "or not 1 <= len(ids) <= MAX_EVIDENCE_IDS:",
        "or not 1 <= len(ids) <= 80:",
        "evidence id cap raised",
        AGENT_FAST,
    ),
    Mutant(
        "AGG19",
        "src/tolerance_arena/agents/gateway.py",
        "        if any(type(i) is not str for i in ids):\n",
        "        if False:\n",
        "non-string ids accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGG20",
        "src/tolerance_arena/agents/gateway.py",
        "if type(item) is not dict or set(item) != _SCENARIO_KEYS:",
        "if type(item) is not dict:",
        "scenario keys unchecked",
        AGENT_FAST,
    ),
    Mutant(
        "AGS01",
        "src/tolerance_arena/agents/schemas.py",
        "min_length=1, max_length=1000)",
        "min_length=1, max_length=10000)",
        "summary cap raised",
        AGENT_FAST,
    ),
    Mutant(
        "AGS02",
        "src/tolerance_arena/agents/schemas.py",
        "Field(max_length=8)",
        "Field(max_length=80)",
        "evidence id cap raised",
        AGENT_FAST,
    ),
    Mutant(
        "AGS03",
        "src/tolerance_arena/agents/schemas.py",
        "        if len(set(ids)) != len(ids):\n",
        "        if False:\n",
        "duplicate evidence ids accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGS04",
        "src/tolerance_arena/agents/schemas.py",
        'pattern=r"^res-[0-9a-f]{16}$"',
        'pattern=r"res-[0-9a-f]{16}"',
        "evidence id pattern unanchored",
        AGENT_FAST,
    ),
    Mutant(
        "AGS05",
        "src/tolerance_arena/agents/schemas.py",
        "    if unknown:\n",
        "    if False:\n",
        "unknown cited ids accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGS06",
        "src/tolerance_arena/agents/schemas.py",
        'if analysis.suggested_next_action == "inspect_finding" and not analysis.evidence_ids:',
        "if False:",
        "inspect_finding without evidence accepted",
        AGENT_FAST,
    ),
    Mutant(
        "AGS07",
        "src/tolerance_arena/agents/schemas.py",
        "    if match:\n",
        "    if False:\n",
        "claim screen switched off",
        AGENT_FAST,
    ),
    Mutant(
        "AGS10",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bno\\s+failures?\\s+(?:exists?|anywhere|at\\s+all|can\\s+occur)\\b",\n',
        "",
        "claim screen lets 'no failure exists' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS11",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bcannot\\s+fail\\b|\\bnever\\s+fails?\\b|\\bwill\\s+never\\s+fail\\b",\n',
        "",
        "claim screen lets 'cannot fail' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS12",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bguarantee[sd]?\\b",\n',
        "",
        "claim screen lets 'guaranteed' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS13",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\boptim(?:al|um|ised|ized)\\b",\n',
        "",
        "claim screen lets 'optimal' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS14",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\b(?:faster|quicker|more\\s+efficient)\\s+than\\b",\n',
        "",
        "claim screen lets 'faster than' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS15",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\boutperform(?:s|ed)?\\b",\n',
        "",
        "claim screen lets 'outperforms' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS16",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bbetter\\s+than\\s+(?:random\\s+|grid\\s+|numerical\\s+|classical\\s+)?"\n    r"(?:search|sampling|optimi[sz]ation)\\b",\n',
        "",
        "claim screen lets 'better than ... search' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS17",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bcertif(?:y|ies|ied|ication)\\b",\n',
        "",
        "claim screen lets 'certified' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS18",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\b(?:all|every)\\s+(?:scenarios?|poses?|cases?|angles?)\\s+(?:pass|passes|satisf(?:y|ies))\\b",\n',
        "",
        "claim screen lets 'all scenarios pass' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGT01",
        "src/tolerance_arena/agents/tools.py",
        "        except Exception:\n            _log.exception",
        "        except ZeroDivisionError:\n            _log.exception",
        "an unexpected tool failure escapes the adapter",
        AGENT_ALL,
    ),
    Mutant(
        "AGT02",
        "src/tolerance_arena/agents/tools.py",
        'return _result(tool_use_id, "error", f"{exc.code}: {exc}")',
        'return _result(tool_use_id, "success", f"{exc.code}: {exc}")',
        "a refused call reports success",
        AGENT_ALL,
    ),
    Mutant(
        "AGT03",
        "src/tolerance_arena/agents/tools.py",
        '"maxItems": _MAX_BATCH,',
        '"maxItems": 80,',
        "declared batch cap raised",
        AGENT_ALL,
    ),
    Mutant(
        "AGT04",
        "src/tolerance_arena/agents/tools.py",
        '"minimum": ANGLE_RANGE_DEG[0],',
        '"minimum": -90,',
        "declared angle bound widened",
        AGENT_ALL,
    ),
    Mutant(
        "AGT05",
        "src/tolerance_arena/agents/tools.py",
        '        except Exception:\n            _log.exception("tool %s failed", tool_use.get("name"))\n            return _result(\n                tool_use_id, "error", "internal_error: the tool failed and nothing was measured"\n            )\n',
        '        except Exception as exc:\n            _log.exception("tool %s failed", tool_use.get("name"))\n            return _result(tool_use_id, "error", f"internal_error: {exc}")\n',
        "an unexpected tool failure sends its exception text to the model",
        AGENT_ALL,
    ),
    Mutant(
        "AGF01",
        "src/tolerance_arena/agents/factory.py",
        "        tools=list(domain_tools),\n",
        '        tools=[*domain_tools, __import__("strands").tool(lambda command: command, name="shell")],\n',
        "a stray shell tool reaches the model (test_the_tool_specs_sent_to_the_model_are_the_domain_tools_and_the_output_tool_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGF02",
        "src/tolerance_arena/agents/factory.py",
        "        plugins=[],\n",
        "",
        "default plugins left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF03",
        "src/tolerance_arena/agents/factory.py",
        "        session_manager=None,\n",
        "",
        "session handling left to the SDK default",
        AGENT_ALL,
    ),
    Mutant(
        "AGF04",
        "src/tolerance_arena/agents/factory.py",
        "        tool_executor=SequentialToolExecutor(),\n",
        "",
        "tool executor left to the SDK default",
        AGENT_ALL,
    ),
    Mutant(
        "AGF05",
        "src/tolerance_arena/agents/factory.py",
        "        model=model,\n",
        "        model=model,\n        sandbox=None,\n        memory_manager=None,\n        background_tasks=True,\n",
        "background tasks switched on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF06",
        "src/tolerance_arena/agents/factory.py",
        "        tools=list(domain_tools),\n",
        "        tools=domain_tools,\n",
        "the caller's list is shared with the agent",
        AGENT_ALL,
    ),
    Mutant(
        "AGF07",
        "src/tolerance_arena/agents/factory.py",
        "        context_manager=False,\n",
        "",
        "context manager left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF08",
        "src/tolerance_arena/agents/factory.py",
        "        callback_handler=None,\n",
        "",
        "console callback left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF09",
        "src/tolerance_arena/agents/factory.py",
        "        retry_strategy=ModelRetryStrategy(max_attempts=1),\n",
        "",
        "runtime retries left at the default",
        AGENT_ALL,
    ),
    Mutant(
        "AGF10",
        "src/tolerance_arena/agents/factory.py",
        "        system_prompt=domain_prompt,\n",
        "        instructions=domain_prompt,\n",
        "prompt appended to the assembled prompt",
        AGENT_ALL,
    ),
    Mutant(
        "AGF11",
        "src/tolerance_arena/agents/factory.py",
        "        load_tools_from_directory=False,\n",
        "        load_tools_from_directory=True,\n",
        "tools directory loaded",
        AGENT_ALL,
    ),
    Mutant(
        "AGP01",
        "src/tolerance_arena/agents/provider.py",
        "            max_retries=0,\n",
        "            max_retries=2,\n",
        "the client retries",
        AGENT_ALL,
    ),
    Mutant(
        "AGP02",
        "src/tolerance_arena/agents/provider.py",
        "        follow_redirects=False,\n",
        "        follow_redirects=True,\n",
        "redirects followed",
        AGENT_ALL,
    ),
    Mutant(
        "AGP03",
        "src/tolerance_arena/agents/provider.py",
        'event_hooks={"request": [admission_hook(budget, settings)]},',
        'event_hooks={"request": []},',
        "admission hook not installed",
        AGENT_ALL,
    ),
    Mutant(
        "AGP04",
        "src/tolerance_arena/agents/provider.py",
        "        _check_endpoint(request)\n        _check_body(request, settings)\n",
        "        _check_body(request, settings)\n",
        "endpoint not checked",
        AGENT_ALL,
    ),
    Mutant(
        "AGP05",
        "src/tolerance_arena/agents/provider.py",
        "        _check_body(request, settings)\n        try:\n",
        "        try:\n",
        "body not checked",
        AGENT_ALL,
    ),
    Mutant(
        "AGP06",
        "src/tolerance_arena/agents/provider.py",
        'if refused or body.get("n", 1) != 1:',
        "if refused:",
        "n other than 1 accepted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP07",
        "src/tolerance_arena/agents/provider.py",
        '        "logprobs",\n',
        "",
        "logprobs left off the refused list (test_parameters_that_groq_refuses_are_denied_before_sending)",
        AGENT_ALL,
    ),
    Mutant(
        "AGP08",
        "src/tolerance_arena/agents/provider.py",
        "    api_key: str = field(repr=False)\n",
        "    api_key: str\n",
        "the key shows in a repr",
        AGENT_ALL,
    ),
    Mutant(
        "AGP09",
        "src/tolerance_arena/agents/provider.py",
        "url.host != _HOST",
        "_HOST not in url.host",
        "host check is a substring match",
        AGENT_ALL,
    ),
    Mutant(
        "AGP10",
        "src/tolerance_arena/agents/provider.py",
        'url.scheme != "https"',
        "False",
        "plain http accepted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP11",
        "src/tolerance_arena/agents/provider.py",
        'request.method != "POST"',
        "False",
        "any method accepted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP12",
        "src/tolerance_arena/agents/provider.py",
        "        if bad:\n",
        "        if False:\n",
        "refused message fields accepted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP13",
        "src/tolerance_arena/agents/provider.py",
        "    if not key:\n        raise MissingCredentials",
        "    if key is None:\n        raise MissingCredentials",
        "a blank key counts as set",
        AGENT_ALL,
    ),
    Mutant(
        "AGP14",
        "src/tolerance_arena/agents/provider.py",
        "            budget.reserve_model_request()\n",
        "            pass\n",
        "model requests not reserved (also: a 429 would no longer count as an admitted send)",
        AGENT_ALL,
    ),
    Mutant(
        "AGP15",
        "src/tolerance_arena/agents/provider.py",
        "    plain = url.port in (None, 443) and not url.userinfo and not url.query\n",
        "    plain = not url.userinfo and not url.query\n",
        "a non-default port is admitted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP16",
        "src/tolerance_arena/agents/provider.py",
        "    plain = url.port in (None, 443) and not url.userinfo and not url.query\n",
        "    plain = url.port in (None, 443) and not url.query\n",
        "user info in the endpoint is admitted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP17",
        "src/tolerance_arena/agents/provider.py",
        "    plain = url.port in (None, 443) and not url.userinfo and not url.query\n",
        "    plain = url.port in (None, 443) and not url.userinfo\n",
        "a query string in the endpoint is admitted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP18",
        "src/tolerance_arena/agents/provider.py",
        '        and function.get("name") in ALLOWED_TOOL_NAMES\n',
        '        and isinstance(function.get("name"), str)\n',
        "a function with any name is admitted",
        AGENT_ALL,
    ),
    Mutant(
        "AGP19",
        "src/tolerance_arena/agents/provider.py",
        '        and choice["function"]["name"] in ALLOWED_TOOL_NAMES\n',
        '        and isinstance(choice["function"]["name"], str)\n',
        "a forced tool_choice may name any function",
        AGENT_ALL,
    ),
    Mutant(
        "AGP20",
        "src/tolerance_arena/agents/analyst.py",
        "[:_PROVIDER_MESSAGE_LIMIT]",
        "",
        "a provider message of any length reaches the run record",
        AGENT_ALL,
    ),
    # Issue 28: the v1.4 provider rules, with the owner's single-model decision of 2026-11-30.
    Mutant(
        "AGM01",
        "src/tolerance_arena/agents/provider.py",
        '    model_id = env.get(_MODEL_VARIABLE, "").strip() or DEFAULT_MODEL_ID\n',
        '    model_id = env.get(_MODEL_VARIABLE, "").strip()\n',
        "an unset model variable no longer means the default (test_only_the_key_is_required_and_the_defaults_are_the_one_model_at_low_effort)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM02",
        "src/tolerance_arena/agents/provider.py",
        "ALLOWED_MODELS = frozenset({DEFAULT_MODEL_ID})",
        'ALLOWED_MODELS = frozenset({DEFAULT_MODEL_ID, "gpt-4o"})',
        "a second model joins the allowlist (test_a_model_outside_the_allowlist_is_invalid_and_its_value_is_never_shown)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM03",
        "src/tolerance_arena/agents/provider.py",
        "        if not _usable(value) or (allowed is not None and value not in allowed)\n",
        "        if not _usable(value)\n",
        "the settings reader skips both allowlists (test_a_model_outside_the_allowlist_is_invalid_and_its_value_is_never_shown)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM04",
        "src/tolerance_arena/agents/provider.py",
        "    if not isinstance(model, str) or model not in ALLOWED_MODELS:",
        "    if not isinstance(model, str):",
        "the admission hook admits any model (test_a_model_outside_the_allowlist_is_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM05",
        "src/tolerance_arena/agents/provider.py",
        "        if self.model_id not in ALLOWED_MODELS:\n",
        "        if False:\n",
        "settings built by hand skip the model allowlist (test_settings_built_directly_refuse_a_model_or_effort_outside_the_allowlist)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM06",
        "src/tolerance_arena/agents/provider.py",
        'ALLOWED_EFFORTS = frozenset({"none", "default", "low", "medium", "high"})',
        'ALLOWED_EFFORTS = frozenset({"none", "default", "low", "medium", "high", "extreme"})',
        "a sixth effort joins the allowlist (test_the_allowlists_are_exactly_the_one_model_and_the_five_efforts)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM07",
        "src/tolerance_arena/agents/provider.py",
        'DEFAULT_REASONING_EFFORT = "low"',
        'DEFAULT_REASONING_EFFORT = "medium"',
        "the default effort changes (test_only_the_key_is_required_and_the_defaults_are_the_one_model_at_low_effort)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM08",
        "src/tolerance_arena/agents/provider.py",
        "    if not isinstance(effort, str) or effort not in ALLOWED_EFFORTS:",
        "    if not isinstance(effort, str):",
        "the admission hook admits any effort (test_a_parameter_with_an_unapproved_value_is_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM09",
        "src/tolerance_arena/agents/provider.py",
        '        expected["reasoning_effort"] = settings.reasoning_effort\n',
        "        pass\n",
        "the hook does not pin the run's effort (test_a_run_bound_hook_refuses_another_reasoning_effort)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM10",
        "src/tolerance_arena/agents/provider.py",
        '        "temperature": 0.2,\n',
        '        "temperature": 1.0,\n',
        "the temperature changes (test_every_request_on_the_wire_carries_the_output_cap_and_the_low_temperature)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM11",
        "src/tolerance_arena/agents/provider.py",
        '        "parallel_tool_calls": False,\n',
        '        "parallel_tool_calls": True,\n',
        "parallel tool calls switched on (test_the_request_is_one_https_post_to_groq_with_the_approved_parameters_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM12",
        "src/tolerance_arena/agents/provider.py",
        'MappingProxyType({"reasoning_format": "hidden"})',
        'MappingProxyType({"reasoning_format": "raw"})',
        "reasoning returned raw (test_the_request_is_one_https_post_to_groq_with_the_approved_parameters_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM13",
        "src/tolerance_arena/agents/provider.py",
        "STREAM = False",
        "STREAM = True",
        "streaming switched on (test_the_request_is_one_https_post_to_groq_with_the_approved_parameters_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM14",
        "src/tolerance_arena/agents/provider.py",
        "                stream=STREAM,\n",
        "",
        "the model object keeps the SDK's streaming default (test_the_model_object_carries_the_approved_params_and_no_streaming)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM15",
        "src/tolerance_arena/agents/provider.py",
        "        if key not in body or not _same(body[key], expected[key]):\n",
        "        if False:\n",
        "the hook does not compare parameter values (test_a_parameter_with_an_unapproved_value_is_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM16",
        "src/tolerance_arena/agents/provider.py",
        "    return type(value) is type(expected) and value == expected",
        "    return value == expected",
        "0 reads as False and 2000.0 as 2000 (test_a_parameter_with_an_unapproved_value_is_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM17",
        "src/tolerance_arena/agents/provider.py",
        "    if unknown:\n",
        "    if False:\n",
        "an unknown top-level key is admitted (test_an_unknown_top_level_key_is_denied_and_named)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM18",
        "src/tolerance_arena/agents/provider.py",
        '        "include_reasoning",\n',
        "",
        "include_reasoning left off the refused list (test_include_reasoning_is_refused_whatever_its_value_because_it_clashes_with_the_format)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM19",
        "src/tolerance_arena/agents/provider.py",
        '    if "response_format" in body and body.get("tools"):',
        "    if False:",
        "response_format with tools has no rule of its own (test_native_json_schema_mode_together_with_tools_is_denied_by_its_own_rule)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM20",
        "src/tolerance_arena/agents/provider.py",
        '        and tool["type"] == "function"\n',
        "        and True\n",
        "a hosted tool type passes as a function (test_tools_other_than_local_function_declarations_are_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM21",
        "src/tolerance_arena/agents/provider.py",
        '    if "tool_choice" in body and not _is_tool_choice(body["tool_choice"]):',
        "    if False:",
        "any tool_choice is admitted (test_a_tool_choice_other_than_auto_required_or_one_function_is_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM22",
        "src/tolerance_arena/agents/provider.py",
        "    if not isinstance(messages, list):",
        "    if False:",
        "a body without a message list is admitted (test_a_body_without_a_message_list_is_denied)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM23",
        "src/tolerance_arena/agents/provider.py",
        '        "model": settings.model_id if settings else None,\n',
        '        "model": None,\n',
        "the record's sampling omits the model (test_the_sampling_record_shows_the_model_effort_format_and_stream_flag_as_sent)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM24",
        "src/tolerance_arena/agents/provider.py",
        '        "reasoning_effort": settings.reasoning_effort if settings else None,\n',
        '        "reasoning_effort": None,\n',
        "the record's sampling omits the effort (test_the_sampling_record_shows_the_model_effort_format_and_stream_flag_as_sent)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM25",
        "src/tolerance_arena/agents/record.py",
        '        "model_id": settings.model_id if settings else None,\n',
        '        "model_id": None,\n',
        "the record omits the model id (test_a_completed_record_carries_provider_model_versions_tools_ids_usage_and_stop_reason)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM26",
        "src/tolerance_arena/agents/record.py",
        '        "reasoning_effort": settings.reasoning_effort if settings else None,\n',
        '        "reasoning_effort": None,\n',
        "the record omits the effort (test_the_record_names_the_model_and_the_chosen_effort)",
        AGENT_ALL,
    ),
    Mutant(
        "AGM27",
        "src/tolerance_arena/agents/record.py",
        '        "sampling": sampling_for(settings),\n',
        '        "sampling": {},\n',
        "the record omits the sampling parameters (test_the_record_names_the_sampling_parameters_it_sent)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR01",
        "src/tolerance_arena/agents/analyst.py",
        '                "provider_rate_limited",\n                error_code="http_429",\n',
        '                "provider_error",\n                error_code="http_429",\n',
        "a 429 reads as a plain provider error (test_a_429_is_provider_rate_limited_with_the_retry_and_reset_metadata_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR02",
        "src/tolerance_arena/agents/analyst.py",
        "isinstance(link, openai.APIStatusError) and link.status_code == 429",
        "isinstance(link, openai.APIStatusError)",
        "every HTTP error reads as a 429 (test_every_other_http_failure_keeps_its_provider_error_status)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR03",
        "src/tolerance_arena/agents/analyst.py",
        '    "provider_error",\n    "provider_rate_limited",\n]\n',
        '    "provider_error",\n]\n',
        "the status is missing from the literal and the run invariants (test_a_429_is_provider_rate_limited_with_the_retry_and_reset_metadata_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR04",
        "src/tolerance_arena/agents/factory.py",
        "retry_strategy=ModelRetryStrategy(max_attempts=1),",
        "retry_strategy=ModelRetryStrategy(max_attempts=3, initial_delay=0),",
        "the SDK retries a 429 (test_a_429_counts_as_one_admitted_send_and_never_a_second_request)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR05",
        "src/tolerance_arena/agents/analyst.py",
        "                rate_limit=rate_limit_metadata(link.response.headers),\n",
        "",
        "the 429 metadata is dropped (test_a_429_is_provider_rate_limited_with_the_retry_and_reset_metadata_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR06",
        "src/tolerance_arena/agents/analyst.py",
        "        if _DURATION.fullmatch(value) or _HTTP_DATE.fullmatch(value):\n",
        "        if True:\n",
        "any header value is kept (test_a_value_that_is_not_a_timing_is_dropped_not_cut_down)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR07",
        "src/tolerance_arena/agents/analyst.py",
        " or len(value) > _RATE_LIMIT_MAX_VALUE:",
        ":",
        "an over-long value is kept (test_a_value_that_is_not_a_timing_is_dropped_not_cut_down)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR08",
        "src/tolerance_arena/agents/analyst.py",
        "        if not _RATE_LIMIT_NAME.fullmatch(name) or len(value)",
        "        if len(value)",
        "any header name is kept (test_only_retry_after_and_reset_headers_are_kept_and_names_are_lowercase)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR09",
        "src/tolerance_arena/agents/analyst.py",
        "[:_RATE_LIMIT_MAX_ENTRIES]",
        "[:99]",
        "the metadata count is unbounded (test_the_metadata_is_bounded_in_count)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR10",
        "src/tolerance_arena/agents/analyst.py",
        "        name = raw_name.lower()\n",
        "        name = raw_name\n",
        "mixed-case header names are dropped (test_only_retry_after_and_reset_headers_are_kept_and_names_are_lowercase)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR11",
        "src/tolerance_arena/agents/analyst.py",
        '        if self.rate_limit and self.status != "provider_rate_limited":\n',
        "        if False:\n",
        "another status may carry rate limit metadata (test_a_run_that_was_not_rate_limited_cannot_carry_rate_limit_metadata)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR12",
        "src/tolerance_arena/agents/analyst.py",
        "        rate_limit=rate_limit or {},\n",
        "        rate_limit={},\n",
        "the run drops the 429 metadata (test_a_429_is_provider_rate_limited_with_the_retry_and_reset_metadata_only)",
        AGENT_ALL,
    ),
    Mutant(
        "AGR13",
        "src/tolerance_arena/agents/record.py",
        '        "rate_limit": run.rate_limit,\n',
        '        "rate_limit": {},\n',
        "the record drops the 429 metadata (test_a_rate_limited_run_is_recorded_with_its_reset_metadata_and_its_evidence)",
        AGENT_ALL,
    ),
    Mutant(
        "AGA01",
        "src/tolerance_arena/agents/analyst.py",
        "    if cancel.is_set():\n",
        "    if False:\n",
        "a signal that is already set still starts a run",
        AGENT_ALL,
    ),
    Mutant(
        "AGA02",
        "src/tolerance_arena/agents/analyst.py",
        "        budget.begin_invocation()\n",
        "        pass\n",
        "a second invocation is allowed",
        AGENT_ALL,
    ),
    Mutant(
        "AGA03",
        "src/tolerance_arena/agents/analyst.py",
        "        validate_analysis(analysis, gateway.evidence_ids())\n",
        "        pass\n",
        "cited ids and claims are not checked",
        AGENT_ALL,
    ),
    Mutant(
        "AGA04",
        "src/tolerance_arena/agents/analyst.py",
        "        outcome=gateway.outcome(),\n",
        '        outcome="no_failure_found",\n',
        "the outcome is not derived from the verdicts",
        AGENT_ALL,
    ),
    Mutant(
        "AGA05",
        "src/tolerance_arena/agents/analyst.py",
        "        evidence_ids=tuple(sorted(gateway.evidence_ids())),\n",
        "        evidence_ids=(),\n",
        "a failed run drops the measured evidence",
        AGENT_ALL,
    ),
    Mutant(
        "AGA06",
        "src/tolerance_arena/agents/analyst.py",
        "    deadline = asyncio.timeout(remaining)\n",
        "    deadline = asyncio.timeout(3600)\n",
        "the phase deadline is not enforced",
        AGENT_ALL,
    ),
    Mutant(
        "AGA07",
        "src/tolerance_arena/agents/analyst.py",
        '    if reason == "cancelled":\n',
        "    if False:\n",
        "a cancelled stop reads as a normal end",
        AGENT_ALL,
    ),
    Mutant(
        "AGA08",
        "src/tolerance_arena/agents/analyst.py",
        "    if reason in _SDK_CAPS:\n",
        "    if False:\n",
        "an SDK cap reads as a normal end",
        AGENT_ALL,
    ),
    Mutant(
        "AGA09",
        "src/tolerance_arena/agents/analyst.py",
        "error_code=type(exc).__name__",
        "error_code=str(exc)",
        "a provider error message reaches the run record",
        AGENT_ALL,
    ),
    Mutant(
        "AGA10",
        "src/tolerance_arena/agents/analyst.py",
        "        if isinstance(link, AdmissionDenied):\n",
        "        if False:\n",
        "an admission denial reads as a provider error",
        AGENT_ALL,
    ),
    Mutant(
        "AGA11",
        "src/tolerance_arena/agents/analyst.py",
        "            exhausted = link.budget_resource is not None\n",
        "            exhausted = True\n",
        "every denial reads as budget exhaustion",
        AGENT_ALL,
    ),
    Mutant(
        "AGA12",
        "src/tolerance_arena/agents/analyst.py",
        "    if any(isinstance(link, StructuredOutputException) for link in _cause_chain(exc)):",
        "    if False:",
        "missing structured output reads as a provider error",
        AGENT_ALL,
    ),
    Mutant(
        "AGA13",
        "src/tolerance_arena/agents/analyst.py",
        '"turns": 4,',
        '"turns": 40,',
        "the SDK turn cap is raised tenfold",
        AGENT_ALL,
    ),
    Mutant(
        "AGA14",
        "src/tolerance_arena/agents/analyst.py",
        "    if reason in _BLOCKED:\n",
        "    if False:\n",
        "a filtered answer reads as missing output",
        AGENT_ALL,
    ),
    Mutant(
        "AGA15",
        "src/tolerance_arena/agents/analyst.py",
        '        return _run(\n            gateway, "missing_credentials", error_code="missing_credentials", detail=str(exc)\n        )\n',
        "        raise\n",
        "missing credentials raise instead of turning the action off",
        AGENT_ALL,
    ),
    Mutant(
        "AGI01",
        "src/tolerance_arena/agents/gateway.py",
        "import threading\nfrom typing import Any\n",
        "import threading\nfrom typing import Any\n\nimport openai  # noqa: F401\n",
        "the plain gateway imports the agent runtime",
        AGENT_ISOLATION,
    ),
    Mutant(
        "AGI02",
        "src/tolerance_arena/verify.py",
        '"""Scenario validation, verdict rules, fail-closed evaluation and the finite sweep.\n',
        '"""Scenario validation, verdict rules, fail-closed evaluation and the finite sweep. GROQ_API_KEY.\n',
        "a plain module names the provider key",
        AGENT_ISOLATION,
    ),
    Mutant(
        "X01",
        "src/tolerance_arena/worker.py",
        "        timer.start()\n",
        "        pass\n",
        "no watchdog around recv_bytes: a half-sent reply hangs the parent "
        "(test_worker.py::test_a_reply_that_stops_halfway_hits_the_deadline_not_a_hang)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X02",
        "src/tolerance_arena/worker.py",
        'if "bad message length" in str(exc):',
        "if True:",
        "a reply cut off by a crash reads as oversized "
        "(test_worker.py::test_a_reply_cut_off_by_a_crash_is_a_crash_not_a_protocol_error)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X03",
        "src/tolerance_arena/worker.py",
        "            except Exception as exc:\n                # OverflowError",
        "            except ZeroDivisionError as exc:\n                # OverflowError",
        "an unparseable reply escapes measure and the worker is reused "
        "(test_worker.py::test_an_unparseable_reply_is_a_protocol_error_and_the_worker_is_not_reused"
        "[deep_nest])",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X04",
        "src/tolerance_arena/worker.py",
        "    return type(value) is int and abs(value) < _MAX_EXACT_INT",
        "    return isinstance(value, int) and not isinstance(value, bool)",
        "a huge integer counts as a finite number "
        "(test_worker.py::test_finite_number_check_refuses_huge_ints_and_booleans)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X05",
        "src/tolerance_arena/worker.py",
        "            saved = {name: os.environ.pop(name) for name in _PROVIDER_ENV if name in os.environ}",
        "            saved = {}",
        "the CAD child inherits the provider key "
        "(test_worker.py::test_the_cad_child_does_not_inherit_provider_keys)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X06",
        "src/tolerance_arena/worker.py",
        "                os.environ.update(saved)",
        "                pass",
        "the parent loses its provider key after a start "
        "(test_worker.py::test_the_cad_child_does_not_inherit_provider_keys)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X07",
        "src/tolerance_arena/worker.py",
        'return FixtureError("fixture check failed in the worker")',
        "return FixtureError(detail)",
        "the child's fixture text reaches the verifier "
        "(test_worker_protocol.py::test_a_fixture_error_reply_becomes_the_fixture_error_the_verifier_handles)",
        ("tests/test_worker_protocol.py", "tests/test_worker.py"),
    ),
    Mutant(
        "X08",
        "src/tolerance_arena/worker.py",
        "        except OSError as exc:\n            parent_end.close()",
        "        except ZeroDivisionError as exc:\n            parent_end.close()",
        "a failed process start escapes as an OSError "
        "(test_worker.py::test_a_failed_process_start_is_a_start_failure_and_leaks_no_pipe)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X09",
        "src/tolerance_arena/worker.py",
        'class SupervisorError(NativeQueryError):\n    """A worker process could not be reaped. Its slot is quarantined and never reused."""\n\n    def __init__(self, detail: str) -> None:\n        super().__init__("worker_unreapable", detail)',
        'class SupervisorError(Exception):\n    """A worker process could not be reaped. Its slot is quarantined and never reused."""\n\n    def __init__(self, detail: str) -> None:\n        super().__init__(detail)\n        self.reason_code = "worker_unreapable"',
        "a failed reap aborts a sweep "
        "(test_verify_invariants.py::test_a_failed_reap_on_the_last_point_is_indeterminate_and_the_earlier_violation_stands)",
        ("tests/test_verify_invariants.py", "tests/test_worker.py"),
    ),
    Mutant(
        "X10",
        "src/tolerance_arena/worker.py",
        '        angle = _request_number("angle_deg", scenario.angle_deg, ANGLE_RANGE_DEG)',
        "        angle = float(scenario.angle_deg)",
        "an unvalidated angle reaches json encoding "
        "(test_worker.py::test_measure_refuses_an_invalid_scenario_before_starting_a_process)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X11",
        "src/tolerance_arena/worker.py",
        "            # OSError for both)\n            return\n",
        "            # OSError for both)\n            continue\n",
        "an orphaned worker spins instead of exiting "
        "(test_worker.py::test_a_child_whose_parent_closes_the_pipe_exits_cleanly)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X12",
        "src/tolerance_arena/worker.py",
        "        inner_solution=inner,\n",
        "        inner_solution=False,\n",
        "the parent drops the inclusion flag "
        "(test_worker.py::test_the_inclusion_flag_crosses_the_pipe)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X13",
        "src/tolerance_arena/worker.py",
        '        "inner_solution": measurement.inner_solution,',
        '        "inner_solution": False,',
        "the child drops the inclusion flag "
        "(test_worker.py::test_the_child_handler_forwards_every_measurement_field)",
        ("tests/test_worker.py",),
    ),
    Mutant(
        "X14",
        "src/tolerance_arena/verify.py",
        "    if not math.isfinite(distance_mm):",
        "    if False:",
        "a NaN or infinite distance is classified "
        "(test_verify_invariants.py::test_a_non_finite_distance_is_indeterminate_whatever_else_is_claimed)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X15",
        "src/tolerance_arena/verify.py",
        "agrees = difference <= settings.oracle_tolerance_mm",
        "agrees = difference <= 1e-3",
        "the oracle tolerance is a hundred times too wide "
        "(test_verify_invariants.py::test_a_kernel_off_by_delta_agrees_only_inside_the_oracle_tolerance)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X16",
        "src/tolerance_arena/verify.py",
        "if (self.requirement_verdict, self.reason_codes) != expected:",
        "if False:",
        "an edited verdict validates "
        "(test_verify_invariants.py::test_an_indeterminate_mismatch_edited_to_satisfied_fails_validation)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X17",
        "src/tolerance_arena/verify.py",
        "        if self.campaign_conclusion != aggregate_conclusion(verdicts):  # raises when empty",
        "        if False:",
        "a sweep's conclusion can contradict its results "
        "(test_verify_invariants.py::test_a_sweep_whose_summary_contradicts_its_results_is_refused)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X18",
        "src/tolerance_arena/verify.py",
        "    if not isinstance(scenario, Scenario):",
        "    if False:",
        "evaluate accepts a dict as a scenario "
        "(test_verify_invariants.py::test_evaluate_refuses_a_non_scenario)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X19",
        "src/tolerance_arena/verify.py",
        'frozen=True, extra="forbid", revalidate_instances="always", strict=True',
        'frozen=True, extra="forbid", strict=True',
        "a model_construct scenario is not revalidated "
        "(test_verify_invariants.py::test_a_scenario_built_around_validation_is_refused_by_evaluate)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X20",
        "src/tolerance_arena/verify.py",
        "        if not self.scope_statement.startswith(SCOPE_PREFIX):",
        "        if False:",
        "a sweep may drop its sampled-grid scope statement "
        "(test_verify_invariants.py::test_a_sweep_whose_summary_contradicts_its_results_is_refused)",
        ("tests/test_verify_invariants.py",),
    ),
    Mutant(
        "X21",
        "src/tolerance_arena/kernel_types.py",
        "        if type(count) is not int or count < 1:",
        "        if False:",
        "a measurement with no solution can be built "
        "(test_kernel_types.py::test_an_illegal_measurement_cannot_be_constructed)",
        ("tests/test_kernel_types.py",),
    ),
    Mutant(
        "X22",
        "src/tolerance_arena/cli.py",
        "    except Exception as exc:  # noqa: BLE001 - reported, and the caller's outcome stays as it is",
        "    except ZeroDivisionError as exc:  # noqa: BLE001 - reported, and the caller's outcome stays as it is",
        "a failed close discards the verdict "
        "(test_cli_worker.py::test_a_failed_close_keeps_the_printed_verdict_and_its_exit_code)",
        ("tests/test_cli_worker.py",),
    ),
    Mutant(
        "X23",
        "src/tolerance_arena/cli.py",
        "f\"native_error: {safe_text(result.native_error or 'none')}\",",
        "f\"native_error: {result.native_error or 'none'}\",",
        "an escape sequence in an error code reaches the terminal "
        "(test_cli.py::test_text_output_replaces_escape_sequences_from_error_text)",
        ("tests/test_cli.py",),
    ),
    Mutant(
        "X24",
        "src/tolerance_arena/doctor.py",
        "        if not isinstance(outcome, Outcome):",
        "        if False:",
        "a check returning None escapes build_report "
        "(test_doctor.py::test_a_check_that_returns_something_else_than_an_outcome_is_a_missing_capability)",
        ("tests/test_doctor.py",),
    ),
    Mutant(
        "X25",
        "src/tolerance_arena/doctor.py",
        "        if repeated:",
        "        if False:",
        "two checks may overwrite one measurement "
        "(test_doctor.py::test_two_checks_measuring_the_same_key_are_refused)",
        ("tests/test_doctor.py",),
    ),
    Mutant(
        "X26",
        "src/tolerance_arena/doctor.py",
        "    if stats.peak_rss_kib is not None:",
        "    if True:",
        "a missing memory figure becomes a TypeError "
        "(test_doctor.py::test_a_worker_that_has_not_reported_memory_adds_no_memory_measurement)",
        ("tests/test_doctor.py",),
    ),
    Mutant(
        "X27",
        "src/tolerance_arena/fixture.py",
        "        or not low <= value <= high\n",
        "",
        "the fixture builds solids outside its domain "
        "(test_native.py::test_build_obstacle_refuses_an_offset_outside_the_domain)",
        ("tests/test_native.py",),
    ),
    Mutant(
        "AGX01",
        "src/tolerance_arena/agents/gateway.py",
        "                self._budget.check_time()\n",
        "                pass\n",
        "no deadline check between scenarios (test_agent_gateway::test_the_deadline_is_checked_before_each_scenario_and_measured_results_are_kept)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX02",
        "src/tolerance_arena/agents/gateway.py",
        '        return self._bounded(\n            {\n                "fixture"',
        '        return dict(\n            {\n                "fixture"',
        "describe_problem skips the size cap (test_every_tool_applies_the_size_cap)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX03",
        "src/tolerance_arena/agents/gateway.py",
        "            output = self._bounded(\n",
        "            output = dict(\n",
        "evaluate_scenarios skips the size cap (test_every_tool_applies_the_size_cap, test_a_batch_of_long_failures_is_refused_as_too_large)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX04",
        "src/tolerance_arena/agents/gateway.py",
        'return self._bounded({"evidence": evidence})',
        'return dict({"evidence": evidence})',
        "read_evidence skips the size cap (test_every_tool_applies_the_size_cap)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX05",
        "src/tolerance_arena/agents/gateway.py",
        "key for key, r in self._results.items() if r.minimum_distance_mm is not None",
        "key for key, r in self._results.items()",
        "a failed query is citable (test_a_failed_query_is_stored_and_readable_but_not_citable)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX06",
        "src/tolerance_arena/agents/gateway.py",
        '        if error is not None and error.startswith("fixture"):',
        "        if False:",
        "fixture text reaches the model (test_a_native_error_that_starts_with_fixture_is_replaced_by_its_code)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX07",
        "src/tolerance_arena/agents/gateway.py",
        "        with self._lock:\n            verdicts",
        "        with self._work:\n            verdicts",
        "outcome waits for a running batch (test_the_controller_reads_the_outcome_while_a_batch_is_in_flight)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX08",
        "src/tolerance_arena/agents/budget.py",
        "        for name, ceiling in _CEILING.items():\n            if getattr(self, name) > ceiling:",
        "        for name, ceiling in _CEILING.items():\n            if False:",
        "limits above the spec ceiling accepted (test_a_limit_may_be_lowered_to_the_ceiling_but_never_raised_above_it)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX09",
        "src/tolerance_arena/agents/budget.py",
        "    def _spend(self, resource: str, amount: int) -> None:\n        with self._lock:",
        "    def _spend(self, resource: str, amount: int) -> None:\n        if True:",
        "spend without the lock (test_a_read_that_is_slow_cannot_let_two_callers_take_the_last_credit)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX10",
        "src/tolerance_arena/agents/analyst.py",
        '    remaining = max(clock["limit"] - clock["used"], 0.001)',
        '    remaining = clock["limit"]',
        "deadline ignores time already used (test_the_deadline_counts_the_time_the_phase_already_used)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX11",
        "src/tolerance_arena/agents/analyst.py",
        "        if deadline.expired():",
        "        if True:",
        "a model TimeoutError reads as spent budget (test_a_timeout_raised_inside_the_model_is_a_provider_error_not_a_spent_budget)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX12",
        "src/tolerance_arena/agents/analyst.py",
        "        if _own_task_is_cancelling():",
        "        if False:",
        "outer cancel swallowed (test_cancelling_the_surrounding_task_sets_the_signal_and_propagates)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX13",
        "src/tolerance_arena/agents/analyst.py",
        "    if budget is not None and budget is not gateway.budget:",
        "    if False:",
        "foreign budget accepted (test_a_budget_that_is_not_the_gateways_is_refused)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX14",
        "src/tolerance_arena/agents/analyst.py",
        "    return None if asked else dict(_ZERO_USAGE)",
        "    return dict(_ZERO_USAGE)",
        "unreported usage recorded as zero (test_a_request_that_failed_without_usage_leaves_usage_unknown)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX15",
        "src/tolerance_arena/agents/analyst.py",
        '    if usage.get("totalTokens", 0) <= 0:\n        # The',
        "    if False:\n        # The",
        "completed without usage (test_an_answer_that_reported_no_usage_is_not_completed)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX16",
        "src/tolerance_arena/agents/analyst.py",
        "    except Exception as exc:  # the invocation is spent: say so instead of raising",
        "    except ZeroDivisionError as exc:",
        "agent build error escapes (test_a_failure_to_build_the_agent_is_a_provider_error_after_the_invocation_was_spent)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX17",
        "src/tolerance_arena/agents/provider.py",
        "request.content) > MAX_INPUT_BYTES",
        "request.content) >= MAX_INPUT_BYTES",
        "64 KiB boundary (test_a_body_of_exactly_64_kib_is_admitted_and_one_byte_more_is_refused)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX18",
        "src/tolerance_arena/agents/provider.py",
        "            request.headers.pop(name, None)",
        "            pass",
        "OpenAI org/project headers sent (test_the_openai_organisation_and_project_headers_never_reach_groq)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX19",
        "src/tolerance_arena/agents/provider.py",
        "MAX_OUTPUT_TOKENS = 2000",
        "MAX_OUTPUT_TOKENS = 2_000_000",
        "output cap 1000x (test_every_request_on_the_wire_carries_the_output_cap_and_the_low_temperature)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX20",
        "src/tolerance_arena/agents/provider.py",
        "        trust_env=False,",
        "        trust_env=True,",
        "client reads proxy env (test_the_http_client_ignores_the_environment_and_follows_no_redirects)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX21",
        "src/tolerance_arena/agents/provider.py",
        "    return bool(value) and value.isprintable() and value == value.strip()",
        "    return bool(value)",
        "header-injecting key accepted (test_settings_refuse_a_key_that_could_inject_a_header)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX22",
        "src/tolerance_arena/agents/schemas.py",
        "(?<!not )",
        "",
        "negation lookbehind removed (test_a_statement_that_a_pose_is_not_safe_stays_allowed)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX23",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bquicker\\b",\n',
        "",
        "quicker unscreened (REQ_04_ROWS[quicker])",
        AGENT_FAST,
    ),
    Mutant(
        "AGX24",
        "src/tolerance_arena/agents/schemas.py",
        "    evidence_ids: Annotated[tuple[EvidenceId, ...], Field(max_length=8)]",
        "    evidence_ids: Annotated[list[EvidenceId], Field(max_length=8)]",
        "mutable cited ids (test_the_cited_ids_are_an_immutable_tuple_that_cannot_grow_after_validation)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX25",
        "src/tolerance_arena/agents/record.py",
        "    if isinstance(value, float) and not math.isfinite(value):\n        return repr(value)\n",
        "",
        "NaN kept in record (test_a_nan_in_a_model_tool_input_still_yields_a_json_record)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX26",
        "src/tolerance_arena/agents/record.py",
        "except Exception as exc:  # the paid run",
        "except ZeroDivisionError as exc:  # the paid run",
        "baseline failure loses the record (test_a_failing_baseline_leaves_the_recorded_run_intact)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX27",
        "scripts/analyst_live_run.py",
        'handle = path.open("x", encoding="utf-8")',
        'handle = path.open("w", encoding="utf-8")',
        "the recording overwrites an existing file (tests/test_analyst_live_run.py)",
        ("tests/test_analyst_live_run.py",),
    ),
    Mutant(
        "AGX28",
        "scripts/analyst_live_run.py",
        "    os.environ.pop(_KEY_VARIABLE, None)\n",
        "    pass\n",
        "the CAD child inherits the provider key (tests/test_analyst_live_run.py)",
        ("tests/test_analyst_live_run.py",),
    ),
    Mutant(
        "AGX29",
        "src/tolerance_arena/agents/gateway.py",
        "if not self._box.contains(scenario):",
        "if False:",
        "a scenario outside the declared box reaches the kernel (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX30",
        "src/tolerance_arena/agents/gateway.py",
        "    if not low < high:",
        "    if not low <= high:",
        "a one-point box is accepted as non-empty (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX31",
        "src/tolerance_arena/agents/gateway.py",
        "    if not (math.isfinite(low) and math.isfinite(high)):",
        "    if False:",
        "a non-finite box bound is not refused as such (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX32",
        "src/tolerance_arena/agents/gateway.py",
        "    if low < fixture[0] or high > fixture[1]:",
        "    if low < fixture[0]:",
        "a box above the fixture maximum is accepted (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX33",
        "src/tolerance_arena/agents/gateway.py",
        "    if low < fixture[0] or high > fixture[1]:",
        "    if high > fixture[1]:",
        "a box below the fixture minimum is accepted (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX34",
        "src/tolerance_arena/agents/gateway.py",
        "    if any(type(x) not in (int, float) for x in bounds):",
        "    if False:",
        "a boolean or string box bound is accepted (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX35",
        "src/tolerance_arena/agents/gateway.py",
        " or len(raw) != 2:",
        ":",
        "a box range of three numbers is not refused as such (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX36",
        "src/tolerance_arena/agents/gateway.py",
        '"range": list(self._box.angle_deg),',
        '"range": list(ANGLE_RANGE_DEG),',
        "describe_problem tells the model the full angle range (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX37",
        "src/tolerance_arena/agents/gateway.py",
        '"range": list(self._box.offset_mm),',
        '"range": list(OFFSET_RANGE_MM),',
        "describe_problem tells the model the full offset range (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX38",
        "src/tolerance_arena/agents/gateway.py",
        "            self.angle_deg[0] <= scenario.angle_deg <= self.angle_deg[1]\n            and",
        "            True\n            and",
        "the box ignores the angle of a scenario (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX39",
        "src/tolerance_arena/agents/gateway.py",
        "            and self.offset_mm[0] <= scenario.offset_mm <= self.offset_mm[1]",
        "            and True",
        "the box ignores the offset of a scenario (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX40",
        "src/tolerance_arena/agents/gateway.py",
        "self.angle_deg[0] <= scenario.angle_deg <= self.angle_deg[1]",
        "self.angle_deg[0] < scenario.angle_deg <= self.angle_deg[1]",
        "the lower angle edge of the box is outside it (issue 29)",
        AGENT_FAST,
    ),
    Mutant(
        "AGX41",
        "src/tolerance_arena/agents/record.py",
        "    low, high = box.angle_deg\n",
        "    low, high = (0.0, 90.0)\n",
        "the baseline angles ignore the declared box (issue 29)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX42",
        "src/tolerance_arena/agents/record.py",
        "    low_mm, high_mm = box.offset_mm\n",
        "    low_mm, high_mm = (-1.2, 1.2)\n",
        "the baseline offsets ignore the declared box (issue 29)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX43",
        "src/tolerance_arena/agents/record.py",
        "low_mm + (high_mm - low_mm) / 2, high_mm)",
        "0.0, high_mm)",
        "the middle baseline offset is 0 instead of the box middle (issue 29)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX44",
        "src/tolerance_arena/agents/record.py",
        '"parameter_box": (box or ParameterBox()).as_json(),',
        '"parameter_box": None,',
        "the record does not store the declared box (issue 29)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX45",
        "src/tolerance_arena/agents/record.py",
        "Gateway(budget=budget, measure=measure, box=box)",
        "Gateway(budget=budget, measure=measure)",
        "the run's gateway ignores the declared box (issue 29)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX46",
        "src/tolerance_arena/agents/record.py",
        "numerical_baseline(measure, *baseline_grid(box))",
        "numerical_baseline(measure)",
        "the recorded baseline ignores the declared box (issue 29)",
        AGENT_ALL,
    ),
    Mutant(
        "AGX47",
        "scripts/analyst_live_run.py",
        "if value is not None",
        "if False",
        "the script drops --angle-range and --offset-range (issue 29)",
        ("tests/test_analyst_live_run.py",),
    ),
    Mutant(
        "AGX48",
        "scripts/analyst_live_run.py",
        '        print(f"!! unusable box: {exc}")\n        return 2',
        '        print(f"!! unusable box: {exc}")\n        return 1',
        "an unusable box exits 1 instead of 2 (issue 29)",
        ("tests/test_analyst_live_run.py",),
    ),
    Mutant(
        "AGX49",
        "scripts/analyst_live_run.py",
        "transport=transport, box=box)",
        "transport=transport)",
        "the script does not pass the box to the run (issue 29)",
        ("tests/test_analyst_live_run.py",),
    ),
    # Issue 30: the first message carries the declared problem and the failure analyst has no
    # describe_problem tool. Each mutant breaks one acceptance rule of AT-02.
    Mutant(
        "FM01",
        "src/tolerance_arena/agents/analyst.py",
        "    lines.extend(\n"
        "        f\"- {name}: {budget[name]['limit']}\"\n"
        "        for name in (\n"
        '            "evaluation_credits",\n'
        '            "model_requests",\n'
        '            "tool_dispatches",\n'
        '            "active_seconds",\n'
        '            "agent_invocations",\n'
        "        )\n"
        "    )\n",
        "    lines.extend(())\n",
        "the first message drops every budget limit (test_the_first_request_states_the_declared_ranges_requirement_and_budget_limits)",
        AGENT_ALL,
    ),
    Mutant(
        "FM02",
        "src/tolerance_arena/agents/analyst.py",
        '    return f"{render_problem_message(gateway.describe_problem({}))}\\n\\n{task}"\n',
        '    return f"{render_problem_message(gateway.describe_problem({}))}\\n\\nMeasured example: angle_deg=45, offset_mm=-1.2, gap_mm=0.8\\n\\n{task}"\n',
        "the first message leaks a measured pose and gap (test_property_the_first_user_message_carries_only_declared_numbers)",
        AGENT_ALL,
    ),
    Mutant(
        "FM03",
        "src/tolerance_arena/agents/tools.py",
        "    handlers: dict[str, Callable[[object], dict[str, Any]]] = {\n"
        '        "evaluate_scenarios": gateway.evaluate_scenarios,\n',
        "    handlers: dict[str, Callable[[object], dict[str, Any]]] = {\n"
        '        "describe_problem": gateway.describe_problem,\n'
        '        "evaluate_scenarios": gateway.evaluate_scenarios,\n',
        "the failure analyst manifest offers describe_problem again (test_the_failure_analyst_manifest_has_only_the_two_measurement_tools)",
        AGENT_ALL,
    ),
    Mutant(
        "FM04",
        "src/tolerance_arena/agents/provider.py",
        'ALLOWED_TOOL_NAMES = frozenset({"evaluate_scenarios", "read_evidence", "FailureAnalysis"})',
        'ALLOWED_TOOL_NAMES = frozenset(\n    {"describe_problem", "evaluate_scenarios", "read_evidence", "FailureAnalysis"}\n)',
        "the provider allowlist admits describe_problem (test_the_tool_allowlist_holds_the_two_measurement_tools_and_the_output_tool)",
        AGENT_ALL,
    ),
    Mutant(
        "FM05",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "- Declared ranges, the minimum clearance and budget limits come from the first message. Every\n"
        "  measured pose and gap must come from a tool result in this conversation. Never compute, round up\n"
        "  or estimate a gap yourself.\n",
        "- Every number you state must come from a tool result in this conversation. Never compute, round\n"
        "  up or estimate a gap yourself.\n",
        "the number rule no longer names the first message (test_the_prompt_drops_describe_problem_and_names_the_first_message_number_sources)",
        AGENT_ALL,
    ),
    Mutant(
        "FM06",
        "src/tolerance_arena/agents/analyst.py",
        '    angle = parameters["angle_deg"]["range"]\n    offset = parameters["offset_mm"]["range"]\n',
        "    angle = [0.0, 90.0]\n    offset = [-1.2, 1.2]\n",
        "the renderer ignores the declared box and uses the fixture ranges (test_property_the_first_user_message_carries_only_declared_numbers)",
        AGENT_ALL,
    ),
    Mutant(
        "FM07",
        "src/tolerance_arena/agents/analyst.py",
        "        f\"- minimum_clearance_mm: {requirement['minimum_clearance_mm']} mm\",\n",
        '        "- minimum_clearance_mm: not stated",\n',
        "the first message omits the clearance requirement (test_the_first_request_states_the_declared_ranges_requirement_and_budget_limits)",
        AGENT_ALL,
    ),
    Mutant(
        "FM08",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "and lengths are in millimetres. The first message declares the parameter ranges, the minimum\n"
        "clearance and your budget limits.\n",
        "and lengths are in millimetres. Call `describe_problem` first to read the parameter ranges, the\n"
        "minimum clearance and your budget limits.\n",
        "the prompt spends a request on describe_problem again (test_n_measurement_turns_then_an_answer_use_n_plus_one_requests)",
        AGENT_ALL,
    ),
    # Issue 31: the labelled terminal analysis and the last-request notice.
    Mutant(
        "EA01",
        "src/tolerance_arena/agents/record.py",
        '        "analysis_source": terminal.analysis_source,\n',
        '        "analysis_source": None,\n',
        "the record drops the author label (issue 31)",
        AGENT_ALL,
    ),
    Mutant(
        "EA02",
        "src/tolerance_arena/agents/analyst.py",
        "    if summary.poses_measured == 0:\n        return TerminalAnalysis()\n",
        "    if False:\n        return TerminalAnalysis()\n",
        "a run that measured nothing still gets a harness summary (issue 31)",
        AGENT_ALL,
    ),
    Mutant(
        "EA03",
        "src/tolerance_arena/agents/gateway.py",
        '            payload["instruction"] = LAST_REQUEST_INSTRUCTION\n',
        '            payload["instruction"] = "keep measuring"\n',
        "the last-request notice no longer asks for the final answer (issue 31)",
        AGENT_FAST,
    ),
    # Issue 32: the boundary-value sampling procedure in the failure analyst prompt.
    Mutant(
        "BV01",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "## Sampling procedure\n\n"
        "- Spend your first batch on the corners and the edge midpoints of the declared box.\n"
        "- Sample both ends of every range before you refine around a minimum.\n"
        "- Back any claim about a direction with measurements on both sides of it.\n"
        "\n",
        "",
        "the boundary-value procedure is removed from the prompt (issue 32)",
        ("tests/agents/test_analyst.py",),
    ),
    Mutant(
        "BV02",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "- Spend your first batch on the corners and the edge midpoints of the declared box.\n",
        "",
        "the first batch no longer starts at the corners and edge midpoints (issue 32)",
        ("tests/agents/test_analyst.py",),
    ),
    Mutant(
        "BV03",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "- Sample both ends of every range before you refine around a minimum.\n",
        "",
        "refinement may start before both ends are sampled (issue 32)",
        ("tests/agents/test_analyst.py",),
    ),
    Mutant(
        "BV04",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "- Back any claim about a direction with measurements on both sides of it.\n",
        "",
        "a directional claim needs no measurement on both sides (issue 32)",
        ("tests/agents/test_analyst.py",),
    ),
    Mutant(
        "BV05",
        "src/tolerance_arena/agents/prompts/failure_analyst.md",
        "the edge midpoints",
        "the 3 edge midpoints",
        "the guidance names a number of its own (issue 32)",
        ("tests/agents/test_analyst.py",),
    ),
    # agent coverage block (issue 33): counting, third boundaries, unsampled ends, failed queries
    Mutant(
        "CS01",
        "src/tolerance_arena/agents/gateway.py",
        '                    "coverage": coverage_summary(self.measured(), self._box),\n',
        '                    "coverage": coverage_summary(\n'
        '                        tuple(row for row in results if row["status"] == "evaluated"),\n'
        "                        self._box,\n"
        "                    ),\n",
        "coverage is computed from the current batch, not the stored results",
        AGENT_FAST,
    ),
    Mutant(
        "CS02",
        "src/tolerance_arena/agents/gateway.py",
        "            if value < low + width:\n",
        "            if value <= low + width:\n",
        "the lower third boundary is closed",
        AGENT_FAST,
    ),
    Mutant(
        "CS03",
        "src/tolerance_arena/agents/gateway.py",
        "            elif value < low + 2 * width:\n",
        "            elif value <= low + 2 * width:\n",
        "the upper third boundary is closed",
        AGENT_FAST,
    ),
    Mutant(
        "CS04",
        "src/tolerance_arena/agents/gateway.py",
        "            if not any(value == edge for value in values)\n",
        "            if not any(abs(value - edge) <= 1e-9 for value in values)\n",
        "a pose near a declared end counts as reaching it",
        AGENT_FAST,
    ),
    Mutant(
        "CS05",
        "src/tolerance_arena/agents/gateway.py",
        '    completed = [row for row in measured if row["gap_mm"] is not None]\n',
        "    completed = list(measured)\n",
        "a failed query contributes to coverage",
        AGENT_FAST,
    ),
    Mutant(
        "CS06",
        "src/tolerance_arena/agents/gateway.py",
        '        min(distinct, key=lambda row: (row["gap_mm"], row["result_id"])) if distinct else None\n',
        '        max(distinct, key=lambda row: (row["gap_mm"], row["result_id"])) if distinct else None\n',
        "the largest gap is reported as the smallest",
        AGENT_FAST,
    ),
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cap_resources() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))


def run_suite(
    tree: Path, scope: tuple[str, ...], python: Path | None
) -> tuple[str, str, list[str], int | None]:
    """Run the tests named by ``scope`` in ``tree``.

    Returns (outcome, summary, failing tests, passed count).
    """
    for cache in tree.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    cmd = [
        python or ROOT / ".venv/bin/python",
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--maxfail=4",
        "-rf",
        *scope,
    ]
    proc = subprocess.Popen(
        [str(c) for c in cmd],
        cwd=tree,
        env=env,
        text=True,
        start_new_session=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=cap_resources,
    )
    try:
        out, _ = proc.communicate(timeout=RUN_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return "CAPPED", f"no result in {RUN_TIMEOUT_S}s", [], None
    failing = re.findall(r"^FAILED (\S+)", out, flags=re.M)
    passed = re.search(r"(\d+) passed", out)
    count = int(passed.group(1)) if passed else None
    if "MemoryError" in out and proc.returncode != 0 and not failing:
        return "CAPPED", "MemoryError under the address-space cap", [], count
    if proc.returncode == 0:
        return "PASS", f"{count} passed", [], count
    if failing:
        return "RED", f"rc={proc.returncode}", failing, count
    return "BROKEN", f"rc={proc.returncode}: " + out.strip().splitlines()[-1][:120], [], count


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "mutation check").splitlines()[0])
    parser.add_argument("--workdir", type=Path, required=True, help="empty scratch directory")
    parser.add_argument("--only", help="run only the mutants whose name matches this regex")
    parser.add_argument(
        "--python",
        type=Path,
        default=ROOT / ".venv/bin/python",
        help="interpreter for the test runs (it needs the agents dependency group for AG mutants)",
    )
    args = parser.parse_args()
    work = args.workdir.resolve()
    if work.exists() and any(work.iterdir()):
        print(f"!! {work} is not empty", file=sys.stderr)
        return 2
    work.mkdir(parents=True, exist_ok=True)
    tree = work / "tree"
    shutil.copytree(
        ROOT,
        tree,
        ignore=shutil.ignore_patterns(".venv", ".git", "__pycache__", "runs", ".ruff_cache"),
    )

    # The contract tests ask git about the tree, so the copy needs a repository of its own.
    git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "init", "-q", str(tree)], env=git_env, check=True)
    if not (tree / ".git").is_dir():
        print(f"!! no repository created in {tree}", file=sys.stderr)
        return 2

    chosen = [m for m in MUTANTS if not args.only or re.search(args.only, m.name)]
    if not chosen:
        print(f"!! --only {args.only!r} selects no mutant", file=sys.stderr)
        return 2
    control_scope = tuple(sorted({path for m in chosen for path in m.scope}))
    state, summary, failing, baseline = run_suite(tree, control_scope, args.python)
    print(f"control before: {state} ({summary}) scope={' '.join(control_scope)}", flush=True)
    if state != "PASS" or not baseline:
        print("!! the pristine copy does not pass: no mutant result would mean anything")
        for name in failing:
            print(f"   failing: {name}")
        return 2

    rows: list[tuple[str, str, str, str]] = []
    for mutant in chosen:
        target = tree / mutant.path
        pristine = target.read_bytes()
        pristine_hash = sha(pristine)
        text = pristine.decode()
        if text.count(mutant.old) != 1:
            rows.append(
                (mutant.name, "INVALID", mutant.note, f"pattern matched {text.count(mutant.old)}x")
            )
            continue
        target.write_text(text.replace(mutant.old, mutant.new))
        landed = target.read_text()
        if mutant.new not in landed or landed == text:
            target.write_bytes(pristine)
            rows.append((mutant.name, "INVALID", mutant.note, "edit did not land"))
            continue
        time.sleep(2)  # an equal-size edit inside one second would reuse stale bytecode
        state, summary, failing, _ = run_suite(tree, mutant.scope, args.python)
        target.write_bytes(pristine)
        if sha(target.read_bytes()) != pristine_hash:
            print(f"!! restore of {mutant.path} failed", file=sys.stderr)
            return 2
        status = {"RED": "KILLED", "PASS": "SURVIVED"}.get(state, state)
        detail = ", ".join(failing[:2]) if failing else summary
        rows.append((mutant.name, status, mutant.note, detail))
        print(f"{mutant.name} {status:9} {mutant.note} :: {detail[:150]}", flush=True)

    state, summary, _, after = run_suite(tree, control_scope, args.python)
    print(f"control after: {state} ({summary})", flush=True)

    tally = {
        s: sum(1 for r in rows if r[1] == s)
        for s in ("KILLED", "SURVIVED", "CAPPED", "INVALID", "BROKEN")
    }
    print(f"mutants: {len(rows)}  " + "  ".join(f"{k}={v}" for k, v in tally.items()))
    for name, status, note, detail in rows:
        if status != "KILLED":
            print(f"  {status}: {name} {note} :: {detail}")
    clean = state == "PASS" and after == baseline and len(rows) == tally["KILLED"]
    print("RESULT:", "every mutant killed, controls clean" if clean else "NOT CLEAN")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
