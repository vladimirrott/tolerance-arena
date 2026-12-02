# SPDX-License-Identifier: EUPL-1.2
"""Canonical JSON and SHA-256 for the versioned domain models.

Policy (community spec 5.2): UTF-8, sorted keys, no whitespace, plain decimal numbers, ``-0``
written as ``0``. A mapping's insertion order never reaches the hash, and an int and a float with
the same value hash the same. Non-finite numbers, non-string keys and values outside the JSON
contract are refused.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from decimal import Decimal

from pydantic import BaseModel

from tolerance_arena.units import UnitError, canonical_decimal


def _encode(value: object) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (int, float, Decimal)):
        return canonical_decimal(value)
    if isinstance(value, BaseModel):
        return _encode(value.model_dump(mode="python"))
    if isinstance(value, Mapping):
        items = []
        for key in value:
            if not isinstance(key, str):
                raise TypeError(f"canonical JSON needs string keys, got {key!r}")
            items.append((key, value[key]))
        items.sort(key=lambda item: item[0])
        return (
            "{"
            + ",".join(
                f"{json.dumps(key, ensure_ascii=False)}:{_encode(item)}" for key, item in items
            )
            + "}"
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return "[" + ",".join(_encode(item) for item in value) + "]"
    raise TypeError(f"{type(value).__name__} is outside the canonical JSON contract")


def canonical_bytes(value: object) -> bytes:
    """``value`` serialized by the canonical policy. Raises on anything outside it."""
    try:
        return _encode(value).encode("utf-8")
    except UnitError:
        raise
    except TypeError:
        raise


def canonical_sha256(value: object) -> str:
    """Lowercase hex SHA-256 of :func:`canonical_bytes`."""
    return hashlib.sha256(canonical_bytes(value)).hexdigest()
