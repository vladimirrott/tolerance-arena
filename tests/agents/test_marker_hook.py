# SPDX-License-Identifier: EUPL-1.2
"""The collection hook in tests/agents/conftest.py marks every test in this folder."""

from __future__ import annotations


def test_a_test_with_no_marker_of_its_own_is_selected_by_the_agents_gate(request):
    # This module has no pytestmark, so only the hook can have given the test its marker.
    assert request.node.get_closest_marker("agents") is not None
