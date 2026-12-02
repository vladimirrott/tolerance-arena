# SPDX-License-Identifier: EUPL-1.2
"""Canonical serialization and SHA-256 (issue 7, typed-verifier).

The policy is UTF-8, sorted keys, no whitespace, plain decimal numbers, ``-0`` written as ``0``.
"""

from __future__ import annotations

import hashlib

import pytest

from tolerance_arena import hashing


def test_canonical_bytes_are_sorted_and_whitespace_free():
    value = {"b": 1, "a": [1.5, True, None]}
    assert hashing.canonical_bytes(value) == b'{"a":[1.5,true,null],"b":1}'


def test_canonical_bytes_ignore_mapping_order():
    first = {"requirement": {"minimum_mm": 1.5, "id": "r"}, "units": {"length": "mm"}}
    second = {"units": {"length": "mm"}, "requirement": {"id": "r", "minimum_mm": 1.5}}
    assert hashing.canonical_bytes(first) == hashing.canonical_bytes(second)


def test_canonical_numbers_do_not_distinguish_int_float_or_negative_zero():
    assert hashing.canonical_bytes({"v": 45}) == hashing.canonical_bytes({"v": 45.0})
    assert hashing.canonical_bytes({"v": -0.0}) == hashing.canonical_bytes({"v": 0})
    assert hashing.canonical_bytes({"v": 1.50}) == hashing.canonical_bytes({"v": 1.5})


def test_any_value_change_changes_the_hash():
    base = {"minimum_mm": 1.5, "bounds": [-1.2, 1.2], "parameters": {"pin_radius_mm": 2.0}}
    changed = {"minimum_mm": 1.5000001, "bounds": [-1.2, 1.2], "parameters": {"pin_radius_mm": 2.0}}
    assert hashing.canonical_sha256(base) != hashing.canonical_sha256(changed)
    assert (
        hashing.canonical_sha256(base) == hashlib.sha256(hashing.canonical_bytes(base)).hexdigest()
    )


def test_nested_models_lists_and_unicode_are_supported():
    from pydantic import BaseModel, ConfigDict

    class Inner(BaseModel):
        model_config = ConfigDict(frozen=True)
        name: str
        values: tuple[float, ...]

    class Outer(BaseModel):
        model_config = ConfigDict(frozen=True)
        inner: Inner
        label: str

    value = Outer(inner=Inner(name="µ-pair", values=(1.0, 2.5)), label="café")
    assert hashing.canonical_bytes(value) == (
        '{"inner":{"name":"µ-pair","values":[1,2.5]},"label":"café"}'.encode()
    )


@pytest.mark.parametrize("value", [float("nan"), float("inf"), b"bytes", {1, 2}, object()])
def test_canonical_bytes_refuse_values_outside_the_json_contract(value):
    with pytest.raises((TypeError, ValueError)):
        hashing.canonical_bytes(value)


def test_canonical_bytes_refuse_non_string_mapping_keys():
    with pytest.raises(TypeError):
        hashing.canonical_bytes({1: "one"})
