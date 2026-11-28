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
        "if distance_mm <= MINIMUM_CLEARANCE_MM + AMBIGUITY_BAND_MM:",
        "if distance_mm < MINIMUM_CLEARANCE_MM + AMBIGUITY_BAND_MM:",
        "upper band edge open",
    ),
    Mutant(
        "V04",
        "src/tolerance_arena/verify.py",
        "if distance_mm < MINIMUM_CLEARANCE_MM - AMBIGUITY_BAND_MM:",
        "if distance_mm <= MINIMUM_CLEARANCE_MM - AMBIGUITY_BAND_MM:",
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
        "agrees = difference <= ORACLE_TOLERANCE_MM",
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
        "Field(strict=True, ge=ANGLE_RANGE_DEG[0]",
        "Field(ge=ANGLE_RANGE_DEG[0]",
        "angle coerced, booleans and strings pass",
    ),
    Mutant(
        "V11",
        "src/tolerance_arena/verify.py",
        "Field(strict=True, ge=OFFSET_RANGE_MM[0]",
        "Field(ge=OFFSET_RANGE_MM[0]",
        "offset coerced, booleans and strings pass",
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
        "min(distances) if distances else None",
        "max(distances) if distances else None",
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
        "child_end.close()",
        "pass",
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
        "process.kill()",
        "pass",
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
        "W18",
        "src/tolerance_arena/worker.py",
        "except (EOFError, ConnectionError):",
        "except EOFError:",
        "a connection reset reads as an oversized reply",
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
        "with CadWorker() as worker:\n        return _check(args, worker.measure)",
        "return _check(args, v.measure_scenario)",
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
        "or not 1 <= len(ids) <= 8:",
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
        "Field(min_length=1, max_length=1000)",
        "Field(min_length=1, max_length=10000)",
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
        "AGS08",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\b(?:continuous(?:ly)?|globally|universally)\\s+safe\\b",\n',
        "",
        "claim screen lets 'continuously safe' through",
        AGENT_FAST,
    ),
    Mutant(
        "AGS09",
        "src/tolerance_arena/agents/schemas.py",
        '    r"\\bsafe\\s+(?:for|over|across|in)\\s+(?:all|every|any|the\\s+(?:whole|entire|full))\\b",\n',
        "",
        "claim screen lets 'safe for every ...' through",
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
        "        builtin_tools=[],\n",
        "",
        "built-in tools left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF02",
        "src/tolerance_arena/agents/factory.py",
        "        builtin_plugins=[],\n",
        "",
        "built-in plugins left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF03",
        "src/tolerance_arena/agents/factory.py",
        "        session=False,\n",
        "",
        "session persistence left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF04",
        "src/tolerance_arena/agents/factory.py",
        "        skills=False,\n",
        "",
        "skills left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF05",
        "src/tolerance_arena/agents/factory.py",
        "        memory=False,\n",
        "",
        "memory left on",
        AGENT_ALL,
    ),
    Mutant(
        "AGF06",
        "src/tolerance_arena/agents/factory.py",
        "        background_tasks=False,\n",
        "",
        "background tasks left on",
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
        'event_hooks={"request": [admission_hook(budget)]},',
        'event_hooks={"request": []},',
        "admission hook not installed",
        AGENT_ALL,
    ),
    Mutant(
        "AGP04",
        "src/tolerance_arena/agents/provider.py",
        "        _check_endpoint(request)\n        _check_body(request)\n",
        "        _check_body(request)\n",
        "endpoint not checked",
        AGENT_ALL,
    ),
    Mutant(
        "AGP05",
        "src/tolerance_arena/agents/provider.py",
        "        _check_body(request)\n        try:\n",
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
        '{"logprobs", "logit_bias", "top_logprobs", "prompt_cache_key", "prompt_cache_retention"}',
        '{"logit_bias", "top_logprobs", "prompt_cache_key", "prompt_cache_retention"}',
        "logprobs accepted",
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
        "name for name, value in ((_KEY_VARIABLE, key), (_MODEL_VARIABLE, model_id)) if not value",
        "name for name, value in ((_KEY_VARIABLE, key), (_MODEL_VARIABLE, model_id)) if value is None",
        "a blank value counts as set",
        AGENT_ALL,
    ),
    Mutant(
        "AGP14",
        "src/tolerance_arena/agents/provider.py",
        "            budget.reserve_model_request()\n",
        "            pass\n",
        "model requests not reserved",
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
        "            timeout=remaining,\n",
        "            timeout=3600,\n",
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
        '            exhausted = link.code.endswith("_exhausted")\n',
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
]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def cap_resources() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))


def run_suite(
    tree: Path, scope: tuple[str, ...] = ("tests",), python: Path | None = None
) -> tuple[str, str, list[str], int | None]:
    """Run ``scope`` (default: the whole suite) in ``tree``.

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
