# SPDX-License-Identifier: EUPL-1.2
"""The persisted evaluation ledger for one bounded search (spec section 6.3, issue 9).

Credits and native kernel queries are separate resources. A reservation spends one credit before
any native call, a cache hit spends a credit and makes no native call, and a rejected request
spends neither. Retries, confirmation queries and optimizer polishing are entries of their own.
The ledger is append-only and sealed, so reopening it reconciles the same totals and a restart
cannot reset a spent budget or drop a finding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tolerance_arena import hashing

LEDGER_SCHEMA_VERSION: Literal["1.0"] = "1.0"

EntryKind = Literal["evaluation", "rejected", "finding", "status"]
TerminalStatus = Literal["completed", "exhausted", "cancelled"]
Status = Literal["running", "completed", "exhausted", "cancelled"]


class LedgerError(ValueError):
    """The ledger file is malformed, tampered, or does not match the requested budget."""


class BudgetExhausted(LedgerError):
    """A reservation would exceed the evaluation budget."""


class SearchStopped(LedgerError):
    """The ledger is in a terminal state and accepts no new work."""


@dataclass(frozen=True)
class LedgerCounters:
    """Derived totals. They are recomputed from the entries on every open."""

    evaluation_credits: int = 0
    native_queries: int = 0
    rejected_requests: int = 0
    retries: int = 0
    cache_hits: int = 0
    confirmation_queries: int = 0
    polishing_evaluations: int = 0
    findings: int = 0

    @property
    def evaluations(self) -> int:
        """One credit is one requested evaluation, including a cache hit."""
        return self.evaluation_credits


class LedgerEntry(BaseModel):
    """One persisted request. A native query is recorded when it is reserved, never refunded."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    seq: int = Field(ge=1)
    kind: EntryKind
    scenario_key: str | None = None
    credits: int = Field(ge=0, le=1)
    native_queries: int = Field(ge=0, le=1)
    cache_hit: bool = False
    retry: bool = False
    confirmation: bool = False
    polishing: bool = False
    result: dict[str, object] | None = None
    detail: str = ""

    @model_validator(mode="after")
    def _shape_matches_the_kind(self) -> LedgerEntry:
        if self.kind == "evaluation":
            if self.scenario_key is None or self.credits != 1:
                raise ValueError("an evaluation reserves one credit for a scenario")
            if self.cache_hit:
                if self.native_queries != 0:
                    raise ValueError("a cache hit makes no native query")
            elif self.native_queries != 1:
                raise ValueError("a non-cache evaluation reserves one native query")
            if self.retry and self.cache_hit:
                raise ValueError("a retry cannot be a cache hit")
        elif self.credits or self.native_queries:
            raise ValueError(f"a {self.kind} entry spends no credit and makes no native query")
        if self.kind == "rejected" and not self.detail:
            raise ValueError("a rejected request names its reason")
        if self.kind == "finding" and self.scenario_key is None:
            raise ValueError("a finding names its scenario")
        if self.kind == "status" and self.detail not in {
            "completed",
            "exhausted",
            "cancelled",
        }:
            raise ValueError(f"unknown terminal status {self.detail!r}")
        return self


class LedgerState(BaseModel):
    """The whole ledger. The seal covers the budget, entries, findings and status."""

    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    schema_version: Literal["1.0"] = LEDGER_SCHEMA_VERSION
    budget: int = Field(gt=0)
    entries: tuple[LedgerEntry, ...] = ()
    findings: tuple[dict[str, object], ...] = ()
    status: Status = "running"
    seal: str = ""

    @model_validator(mode="before")
    @classmethod
    def _lists_become_tuples(cls, data: object) -> object:
        if isinstance(data, dict):
            out = dict(data)
            for name in ("entries", "findings"):
                if isinstance(out.get(name), list):
                    out[name] = tuple(out[name])
            return out
        return data

    @model_validator(mode="after")
    def _sequence_status_and_seal(self) -> LedgerState:
        expected = list(range(1, len(self.entries) + 1))
        if [entry.seq for entry in self.entries] != expected:
            raise ValueError("ledger entry sequence is not contiguous from 1")
        status_entries = [entry.detail for entry in self.entries if entry.kind == "status"]
        if len(status_entries) > 1:
            raise ValueError("the ledger has more than one terminal status entry")
        derived: Status = status_entries[0] if status_entries else "running"  # type: ignore[assignment]
        if self.status != derived:
            raise ValueError("ledger status does not match its status entry")
        if self.status != "running":
            last = self.entries[-1] if self.entries else None
            if last is not None and last.kind != "status":
                raise ValueError("the terminal status must be the last entry")
        digest = hashing.canonical_sha256(self.model_dump(exclude={"seal"}))
        if self.seal and self.seal != digest:
            raise ValueError("ledger seal does not match its content")
        object.__setattr__(self, "seal", digest)
        return self


class SearchLedger:
    """A ledger backed by one JSON file, or by memory when ``path`` is None."""

    def __init__(self, path: Path | None, state: LedgerState) -> None:
        self._path = path
        self._state = state

    # --- construction -----------------------------------------------------------------------

    @classmethod
    def create(cls, path: str | Path, budget: int) -> SearchLedger:
        """Create a new ledger. An existing file is never reset: open it to resume."""
        target = Path(path)
        if target.exists():
            raise LedgerError(f"{target} already exists: open it to resume")
        state = LedgerState(budget=budget)
        book = cls(target, state)
        book._save()
        return book

    @classmethod
    def in_memory(cls, budget: int) -> SearchLedger:
        return cls(None, LedgerState(budget=budget))

    @classmethod
    def open(cls, path: str | Path, *, budget: int | None = None) -> SearchLedger:
        """Read, validate and reconcile a ledger. ``budget`` is the caller's expectation."""
        source = Path(path)
        try:
            document = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LedgerError(f"{source} cannot be read as a ledger: {exc}") from exc
        try:
            state = LedgerState.model_validate(document)
        except ValidationError as exc:
            raise LedgerError(f"{source} is not a valid ledger: {exc}") from exc
        if budget is not None and state.budget != budget:
            raise LedgerError(
                f"ledger budget {state.budget} differs from the requested budget {budget}"
            )
        return cls(source, state)

    # --- reads ------------------------------------------------------------------------------

    @property
    def path(self) -> Path | None:
        return self._path

    @property
    def budget(self) -> int:
        return self._state.budget

    @property
    def status(self) -> Status:
        return self._state.status

    def entries(self) -> tuple[LedgerEntry, ...]:
        return self._state.entries

    def document(self) -> dict[str, object]:
        """The whole sealed ledger as a JSON-compatible document."""
        return self._state.model_dump(mode="json")

    def findings(self) -> tuple[dict[str, object], ...]:
        return self._state.findings

    def counters(self) -> LedgerCounters:
        entries = self._state.entries
        return LedgerCounters(
            evaluation_credits=sum(entry.credits for entry in entries),
            native_queries=sum(entry.native_queries for entry in entries),
            rejected_requests=sum(entry.kind == "rejected" for entry in entries),
            retries=sum(entry.kind == "evaluation" and entry.retry for entry in entries),
            cache_hits=sum(entry.kind == "evaluation" and entry.cache_hit for entry in entries),
            confirmation_queries=sum(
                entry.kind == "evaluation" and entry.confirmation for entry in entries
            ),
            polishing_evaluations=sum(
                entry.kind == "evaluation" and entry.polishing for entry in entries
            ),
            findings=len(self._state.findings),
        )

    def remaining(self) -> int:
        return self._state.budget - self.counters().evaluation_credits

    def cached_result(self, scenario_key: str) -> dict[str, object] | None:
        for entry in reversed(self._state.entries):
            if (
                entry.kind == "evaluation"
                and entry.scenario_key == scenario_key
                and entry.result is not None
            ):
                return entry.result
        return None

    # --- writes -----------------------------------------------------------------------------

    def _save(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            self._state.model_dump(mode="json"), indent=2, sort_keys=True, allow_nan=False
        )
        temporary = self._path.with_name(self._path.name + ".tmp")
        temporary.write_text(payload + "\n", encoding="utf-8")
        temporary.replace(self._path)

    def _rebuild(self, **changes: object) -> None:
        data = self._state.model_dump(exclude={"seal"})
        data.update(changes)
        self._state = LedgerState.model_validate(data)
        self._save()

    def reserve_evaluation(
        self,
        scenario_key: str,
        *,
        native: bool = True,
        cache_hit: bool = False,
        retry: bool = False,
        confirmation: bool = False,
        polishing: bool = False,
    ) -> int:
        """Persist one credit and, unless this is a cache hit, one native query. Return its seq."""
        if self._state.status != "running":
            raise SearchStopped(f"ledger is {self._state.status}")
        if cache_hit:
            native = False
        if not native and not cache_hit:
            raise LedgerError("a non-cache evaluation must reserve a native query")
        if retry and cache_hit:
            raise LedgerError("a retry cannot be a cache hit")
        if self.counters().evaluation_credits + 1 > self._state.budget:
            self.set_status("exhausted")
            raise BudgetExhausted("evaluation_credits")
        entry = LedgerEntry(
            seq=len(self._state.entries) + 1,
            kind="evaluation",
            scenario_key=scenario_key,
            credits=1,
            native_queries=0 if cache_hit else 1,
            cache_hit=cache_hit,
            retry=retry,
            confirmation=confirmation,
            polishing=polishing,
        )
        self._rebuild(entries=(*self._state.entries, entry))
        return entry.seq

    def complete(self, seq: int, result: dict[str, object]) -> None:
        """Attach the measured result to a reservation. An incomplete reservation stays spent."""
        entries = list(self._state.entries)
        if not 1 <= seq <= len(entries):
            raise LedgerError(f"no ledger entry {seq}")
        entry = entries[seq - 1]
        if entry.kind != "evaluation" or entry.result is not None:
            raise LedgerError(f"ledger entry {seq} is not an open evaluation")
        entries[seq - 1] = entry.model_copy(update={"result": result})
        self._rebuild(entries=tuple(entries))

    def reject(self, scenario_key: str | None, reason: str) -> None:
        if self._state.status != "running":
            raise SearchStopped(f"ledger is {self._state.status}")
        entry = LedgerEntry(
            seq=len(self._state.entries) + 1,
            kind="rejected",
            scenario_key=scenario_key,
            credits=0,
            native_queries=0,
            detail=reason,
        )
        self._rebuild(entries=(*self._state.entries, entry))

    def record_finding(self, finding: dict[str, object]) -> None:
        """Persist a confirmed finding once, keyed by its ``scenario_key``."""
        if self._state.status != "running":
            raise SearchStopped(f"ledger is {self._state.status}")
        key = finding.get("scenario_key")
        if not isinstance(key, str):
            raise LedgerError("a finding needs a scenario_key")
        if any(existing.get("scenario_key") == key for existing in self._state.findings):
            return
        hashing.canonical_bytes(finding)  # refuse anything outside the JSON contract
        entry = LedgerEntry(
            seq=len(self._state.entries) + 1,
            kind="finding",
            scenario_key=key,
            credits=0,
            native_queries=0,
        )
        self._rebuild(
            entries=(*self._state.entries, entry),
            findings=(*self._state.findings, finding),
        )

    def set_status(self, status: TerminalStatus) -> None:
        if status not in {"completed", "exhausted", "cancelled"}:
            raise LedgerError(f"unknown terminal status {status!r}")
        if self._state.status == status:
            return
        if self._state.status != "running":
            raise SearchStopped(f"ledger is {self._state.status}")
        entry = LedgerEntry(
            seq=len(self._state.entries) + 1,
            kind="status",
            credits=0,
            native_queries=0,
            detail=status,
        )
        self._rebuild(entries=(*self._state.entries, entry), status=status)
