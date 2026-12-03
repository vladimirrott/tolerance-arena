# SPDX-License-Identifier: EUPL-1.2
"""The suite-wide network guard in tests/conftest.py, and the agents marker hook beside it.

Plain Python: needs neither the agent runtime nor a kernel.
"""

from __future__ import annotations

import socket
import threading

import pytest


def listening(family, address):
    server = socket.socket(family, socket.SOCK_STREAM)
    server.bind(address)
    server.listen(1)
    return server


def _accept(server):
    try:
        server.accept()
    except OSError:
        pass


@pytest.mark.parametrize("family", [socket.AF_INET, socket.AF_INET6])
def test_an_internet_connect_fails_even_to_loopback(family):
    host = "127.0.0.1" if family == socket.AF_INET else "::1"
    with socket.socket(family, socket.SOCK_STREAM) as client:
        with pytest.raises(AssertionError, match="network call in a test"):
            client.connect((host, 9))
        with pytest.raises(AssertionError, match="network call in a test"):
            client.connect_ex((host, 9))


def test_a_unix_socket_still_connects(tmp_path):
    path = str(tmp_path / "s")
    server = listening(socket.AF_UNIX, path)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            assert client.connect_ex(path) == 0
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(path)
    finally:
        server.close()


@pytest.mark.allow_network
def test_the_opt_out_marker_lets_a_test_connect_to_a_local_listener():
    server = listening(socket.AF_INET, ("127.0.0.1", 0))
    server.settimeout(5)  # a failing connect must not leave the accept waiting forever
    accepted = threading.Thread(target=lambda: _accept(server), daemon=True)
    accepted.start()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
            client.connect(server.getsockname())
    finally:
        accepted.join(timeout=5)
        server.close()


def test_the_guard_is_back_after_an_opted_out_test():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as client:
        with pytest.raises(AssertionError):
            client.connect(("127.0.0.1", 9))


def test_a_test_outside_tests_agents_is_not_marked_agents(request):
    assert request.node.get_closest_marker("agents") is None


def test_property_tests_run_without_a_per_example_deadline():
    # Under load the 200 ms default failed test_reduce on 2026-12-03 with "Unreliable test timings".
    from hypothesis import settings

    assert settings.default.deadline is None
