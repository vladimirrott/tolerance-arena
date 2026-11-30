# SPDX-License-Identifier: EUPL-1.2
"""The in-memory budget ledger for one agent phase (spec section 8.5).

This is a shim. The persisted, restart-safe ledger from the search issue replaces it and keeps
the same rules: reserve before spending, refuse instead of overshooting, and let nothing replenish
a spent resource. Time runs on a monotonic clock from the start of the phase.
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

_COUNT_FIELDS = ("evaluation_credits", "model_requests", "tool_dispatches", "agent_invocations")
# Spec 8.5 discovery-phase maxima. A later repair phase gets its own ceiling.
_CEILING: dict[str, int | float] = {
    "evaluation_credits": 500,
    "model_requests": 4,
    "tool_dispatches": 8,
    "active_seconds": 120.0,
    "agent_invocations": 1,
    "max_batch": 8,
}


class BudgetExhausted(Exception):
    """A resource is spent, or the phase ran out of time. ``resource`` names which one."""

    def __init__(self, resource: str) -> None:
        super().__init__(f"{resource} exhausted")
        self.resource = resource


@dataclass(frozen=True)
class BudgetLimits:
    """Discovery-phase limits from spec section 8.5, which are also their ceiling.

    A caller may lower them. Raising one raises ValueError (spec 8.5). A repair-phase budget is
    built from a different ceiling when the repair issue defines one.
    """

    evaluation_credits: int = 500
    model_requests: int = 4
    tool_dispatches: int = 8
    active_seconds: float = 120.0
    agent_invocations: int = 1
    max_batch: int = 8

    def __post_init__(self) -> None:
        for name in (*_COUNT_FIELDS, "max_batch"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer, got {value!r}")
        seconds = self.active_seconds
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
            raise ValueError(f"active_seconds must be a number, got {seconds!r}")
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError(f"active_seconds must be positive and finite, got {seconds!r}")
        for name, ceiling in _CEILING.items():
            if getattr(self, name) > ceiling:
                raise ValueError(f"{name} may not exceed the spec 8.5 limit of {ceiling}")


class Budget:
    """Counts what one phase may spend. Every method is safe to call from several threads."""

    def __init__(
        self,
        limits: BudgetLimits | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._limits = limits or BudgetLimits()
        self._clock = clock
        self._started = clock()
        self._lock = threading.Lock()
        self._used = dict.fromkeys(_COUNT_FIELDS, 0)
        self._counters = {
            "cache_hits": 0,
            "invalid_proposals": 0,
            "native_cad_calls": 0,
        }

    @property
    def limits(self) -> BudgetLimits:
        """Read-only: a spent budget must not be revived by swapping in larger limits."""
        return self._limits

    # --- time ---------------------------------------------------------------------------------

    def _elapsed(self) -> float:
        return self._clock() - self._started

    def check_time(self) -> None:
        with self._lock:
            self._check_time_locked()

    def _check_time_locked(self) -> None:
        if self._elapsed() > self.limits.active_seconds:
            raise BudgetExhausted("active_seconds")

    # --- reservations -------------------------------------------------------------------------

    def _spend(self, resource: str, amount: int) -> None:
        with self._lock:
            self._check_time_locked()
            limit = getattr(self.limits, resource)
            if self._used[resource] + amount > limit:
                raise BudgetExhausted(resource)
            self._used[resource] += amount

    def begin_invocation(self) -> None:
        self._spend("agent_invocations", 1)

    def charge_tool_dispatch(self) -> None:
        """Charge a dispatch before it runs. Invalid and rejected calls count too."""
        self._spend("tool_dispatches", 1)

    def reserve_model_request(self) -> None:
        """Reserve one outbound generation request immediately before it is sent."""
        self._spend("model_requests", 1)

    def reserve_credits(self, amount: int) -> None:
        """Reserve ``amount`` evaluation credits at once, or none of them."""
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 1:
            raise ValueError(f"credits must be a positive integer, got {amount!r}")
        self._spend("evaluation_credits", amount)

    # --- work counters ------------------------------------------------------------------------

    def _note(self, counter: str) -> None:
        with self._lock:
            self._counters[counter] += 1

    def note_cache_hit(self) -> None:
        self._note("cache_hits")

    def note_invalid_proposal(self) -> None:
        self._note("invalid_proposals")

    def note_native_call(self) -> None:
        self._note("native_cad_calls")

    def counters(self) -> dict[str, int]:
        """Requested evaluations, cache hits, invalid proposals and actual native CAD calls."""
        with self._lock:
            return {
                "requested_evaluations": self._used["evaluation_credits"],
                **self._counters,
            }

    def snapshot(self) -> dict[str, dict[str, float]]:
        with self._lock:
            used: dict[str, dict[str, float]] = {
                name: {"used": self._used[name], "limit": getattr(self.limits, name)}
                for name in _COUNT_FIELDS
            }
            used["active_seconds"] = {
                "used": round(self._elapsed(), 3),
                "limit": self.limits.active_seconds,
            }
            return used
