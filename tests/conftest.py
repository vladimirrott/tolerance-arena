# SPDX-License-Identifier: EUPL-1.2
"""Suite-wide guard: a test that opens an internet connection fails instead of reaching one.

Every provider and CAD test runs against a fake transport or a local worker, and the engineering
invariants forbid a paid or networked call from a test. The guard replaces ``socket.connect`` and
``connect_ex`` for internet sockets (IPv4 and IPv6, loopback included) and leaves Unix sockets
alone, which the worker pipes and asyncio use. A test that must connect (none does today) opts
out with ``@pytest.mark.allow_network``.

A spawned worker is a separate process and the guard does not follow it. The supervisor talks to it
over a pipe, which never calls ``connect``.
"""

from __future__ import annotations

import socket

import pytest
from hypothesis import settings

_INTERNET = (socket.AF_INET, socket.AF_INET6)

# A property test that gets a slice of a loaded machine can overrun Hypothesis' 200 ms default and
# fail as "Unreliable test timings" with nothing wrong in the code. The gates run beside other
# jobs, so no test carries a per-example deadline.
settings.register_profile("arena", deadline=None)
settings.load_profile("arena")


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "allow_network: the test may open an internet connection (none does today)"
    )


@pytest.fixture(autouse=True)
def _network_guard(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("allow_network"):
        return
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def connect(self: socket.socket, address, *args, **kwargs):
        if self.family in _INTERNET:
            raise AssertionError("network call in a test")
        return real_connect(self, address, *args, **kwargs)

    def connect_ex(self: socket.socket, address, *args, **kwargs):
        if self.family in _INTERNET:
            raise AssertionError("network call in a test")
        return real_connect_ex(self, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
