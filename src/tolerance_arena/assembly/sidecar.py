# SPDX-License-Identifier: EUPL-1.2
"""The sidecar file: parts, one joint, one deviation and one requirement beside STEP files.

``parse_sidecar`` is pure: it takes text and returns a validated :class:`Sidecar` in millimetres and
degrees, or raises :class:`SidecarError` with the field that is wrong. The document is strict. An
unknown key, a repeated key, a YAML alias, a boolean or non-finite number and an unknown unit are
refused; nothing is clipped, defaulted or guessed. Relations between values (unit axis, reversed
range, a joint that joins a part to itself) are checked by the constructors of ``types``.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tolerance_arena import units
from tolerance_arena.assembly import step_import
from tolerance_arena.assembly import types as t

SCHEMA_VERSION = 1
MAX_SIDECAR_BYTES = 1 << 20
MAX_PARTS = 16
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_SHA256 = re.compile(r"[0-9a-f]{64}")

_TOP_KEYS = ("schema_version", "units", "parts", "joint", "deviation", "requirement")
_UNIT_KEYS = ("length", "angle")
_PART_KEYS = ("id", "step")
_STEP_KEYS = ("file", "sha256", "solid")
_JOINT_KEYS = ("id", "type", "fixed_part", "moving_part", "axis", "origin_mm", "range")
_DEVIATION_KEYS = ("id", "part", "direction", "range_mm")
_REQUIREMENT_KEYS = ("id", "type", "parts", "minimum_mm")


class SidecarError(ValueError):
    """The sidecar is malformed, unsafe or inconsistent. ``field`` names the value at fault."""

    def __init__(self, field: str, reason: str) -> None:
        super().__init__(f"{field}: {reason}")
        self.field = field
        self.reason = reason


@dataclass(frozen=True)
class PartRef:
    """One part: its id and the STEP file, SHA-256 and solid that supply its shape."""

    id: str
    file: str
    sha256: str
    solid: int | str


@dataclass(frozen=True)
class Sidecar:
    """A validated sidecar in millimetres and degrees, before any file is opened."""

    parts: tuple[PartRef, ...]
    joint: t.JointSpec
    deviation: t.DeviationSpec
    requirement: t.RequirementSpec

    def to_text(self) -> str:
        """The sidecar as YAML in millimetres and degrees, keys in schema order."""
        document: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "units": {"length": "mm", "angle": "deg"},
            "parts": [
                {
                    "id": part.id,
                    "step": {"file": part.file, "sha256": part.sha256, "solid": part.solid},
                }
                for part in self.parts
            ],
            "joint": {
                "id": self.joint.id,
                "type": self.joint.kind,
                "fixed_part": self.joint.fixed_part,
                "moving_part": self.joint.moving_part,
                "axis": list(self.joint.axis),
                "origin_mm": list(self.joint.origin_mm),
                "range": list(self.joint.range),
            },
            "deviation": {
                "id": self.deviation.id,
                "part": self.deviation.part,
                "direction": list(self.deviation.direction),
                "range_mm": list(self.deviation.range_mm),
            },
            "requirement": {
                "id": self.requirement.id,
                "type": self.requirement.type,
                "parts": list(self.requirement.parts),
                "minimum_mm": self.requirement.minimum_mm,
            },
        }
        return str(yaml.safe_dump(document, sort_keys=False, default_flow_style=False))


# --- strict YAML ----------------------------------------------------------------------------


class _StrictLoader(yaml.SafeLoader):  # type: ignore[misc]  # yaml has no stubs here
    """SafeLoader that refuses aliases, non-text keys and repeated keys."""

    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise SidecarError("sidecar", f"YAML alias *{event.anchor} is not allowed")
        return super().compose_node(parent, index)

    def construct_mapping(self, node: Any, deep: bool = False) -> dict[Any, Any]:
        seen: set[str] = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, str):
                raise SidecarError("sidecar", f"a mapping key must be text, got {key!r}")
            if key in seen:
                line = key_node.start_mark.line + 1
                raise SidecarError(key, f"duplicate key {key!r} at line {line}")
            seen.add(key)
        mapping: dict[Any, Any] = super().construct_mapping(node, deep=deep)
        return mapping


def _load_document(text: str) -> object:
    loader = _StrictLoader(text)
    try:
        return loader.get_single_data()
    except SidecarError:
        raise
    except yaml.YAMLError as exc:
        problem = getattr(exc, "problem", None) or str(exc)
        if str(getattr(exc, "context", "")).startswith("expected a single document"):
            raise SidecarError("sidecar", "the file must hold one document") from None
        raise SidecarError("sidecar", f"not valid YAML: {str(problem).splitlines()[0]}") from None
    except RecursionError:
        raise SidecarError("sidecar", "the document is nested too deeply") from None
    finally:
        loader.dispose()


# --- field helpers --------------------------------------------------------------------------


def _join(parent: str, key: str) -> str:
    """The path of ``key`` under ``parent``. A top-level key is named by itself."""
    return key if parent in ("", "sidecar") else f"{parent}.{key}"


def _mapping(value: object, field: str, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise SidecarError(field, f"must be a mapping, got {value!r}")
    for key in value:
        if key not in keys:
            raise SidecarError(
                _join(field, str(key)), f"unknown key; the allowed keys are {', '.join(keys)}"
            )
    for key in keys:
        if key not in value:
            raise SidecarError(_join(field, key), "missing required key")
    return value


def _identifier(value: object, field: str) -> str:
    if not isinstance(value, str) or _ID.fullmatch(value) is None:
        raise SidecarError(
            field,
            "must be 1 to 64 characters of letters, digits, '_', '.' and '-' "
            f"that start with a letter or digit, got {value!r}",
        )
    return value


def _number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise SidecarError(field, f"must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise SidecarError(field, f"must be finite, got {value!r}")
    return number


def _numbers(value: object, field: str, count: int, noun: str) -> list[float]:
    if isinstance(value, str) or not isinstance(value, list) or len(value) != count:
        raise SidecarError(field, f"must be {noun}, got {value!r}")
    return [_number(item, f"{field}[{index}]") for index, item in enumerate(value)]


def _converted(values: list[float], field: str, convert: Callable[[float], float]) -> list[float]:
    out = []
    for index, value in enumerate(values):
        name = f"{field}[{index}]" if len(values) > 1 else field
        # the units are canonical and the value finite, so convert cannot raise
        result = convert(value)
        if not math.isfinite(result):
            raise SidecarError(name, f"is not finite after conversion, got {value!r}")
        out.append(result)
    return out


def _build[T](section: str, factory: Callable[[], T]) -> T:
    try:
        return factory()
    except t.AssemblyError as exc:
        raise SidecarError(section, str(exc)) from None


# --- sections -------------------------------------------------------------------------------


def _units(value: object) -> tuple[str, str]:
    fields = _mapping(value, "units", _UNIT_KEYS)
    chosen = []
    for key, dimension in (("length", "length"), ("angle", "angle")):
        try:
            chosen.append(units.canonical_unit(fields[key], dimension))  # type: ignore[arg-type]
        except units.UnitError as exc:
            raise SidecarError(f"units.{key}", str(exc)) from None
    return chosen[0], chosen[1]


def _part(value: object, index: int) -> PartRef:
    field = f"parts[{index}]"
    entry = _mapping(value, field, _PART_KEYS)
    part_id = _identifier(entry["id"], f"{field}.id")
    step = _mapping(entry["step"], f"{field}.step", _STEP_KEYS)
    path = step["file"]
    if not isinstance(path, str) or not path:
        raise SidecarError(f"{field}.step.file", f"must be non-empty text, got {path!r}")
    digest = step["sha256"]
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise SidecarError(
            f"{field}.step.sha256", f"must be 64 lowercase hexadecimal characters, got {digest!r}"
        )
    solid = step["solid"]
    by_index = isinstance(solid, int) and not isinstance(solid, bool) and solid >= 0
    if not by_index and not (isinstance(solid, str) and solid):
        raise SidecarError(
            f"{field}.step.solid",
            f"must be a non-negative index or a non-empty name, got {solid!r}",
        )
    return PartRef(part_id, path, digest, solid)


def _parts(value: object) -> tuple[PartRef, ...]:
    if not isinstance(value, list):
        raise SidecarError("parts", f"must be a list, got {value!r}")
    if len(value) < 2:
        raise SidecarError("parts", f"needs at least two parts, got {len(value)}")
    if len(value) > MAX_PARTS:
        raise SidecarError("parts", f"{len(value)} parts, at most {MAX_PARTS} are allowed")
    parts = tuple(_part(item, index) for index, item in enumerate(value))
    seen: set[str] = set()
    for index, part in enumerate(parts):
        if part.id in seen:
            raise SidecarError(f"parts[{index}].id", f"part id {part.id!r} is used twice")
        seen.add(part.id)
    return parts


def _joint(value: object, length: str, angle: str) -> t.JointSpec:
    fields = _mapping(value, "joint", _JOINT_KEYS)
    joint_id = _identifier(fields["id"], "joint.id")
    kind = fields["type"]
    if not isinstance(kind, str) or kind not in t.JOINT_KINDS:
        raise SidecarError("joint.type", f"must be one of {t.JOINT_KINDS}, got {kind!r}")
    fixed = _identifier(fields["fixed_part"], "joint.fixed_part")
    moving = _identifier(fields["moving_part"], "joint.moving_part")
    axis = _numbers(fields["axis"], "joint.axis", 3, "three numbers")
    origin = _converted(
        _numbers(fields["origin_mm"], "joint.origin_mm", 3, "three numbers"),
        "joint.origin_mm",
        lambda x: units.length_to_mm(x, length),
    )
    raw_range = _numbers(fields["range"], "joint.range", 2, "a lower and an upper bound")
    if kind == "revolute":
        limits = _converted(raw_range, "joint.range", lambda x: units.angle_to_deg(x, angle))
    else:
        limits = _converted(raw_range, "joint.range", lambda x: units.length_to_mm(x, length))
    return _build(
        "joint",
        lambda: t.JointSpec(
            joint_id,
            kind,
            fixed,
            moving,
            (axis[0], axis[1], axis[2]),
            (origin[0], origin[1], origin[2]),
            (limits[0], limits[1]),
        ),
    )


def _deviation(value: object, length: str) -> t.DeviationSpec:
    fields = _mapping(value, "deviation", _DEVIATION_KEYS)
    deviation_id = _identifier(fields["id"], "deviation.id")
    part = _identifier(fields["part"], "deviation.part")
    direction = _numbers(fields["direction"], "deviation.direction", 3, "three numbers")
    limits = _converted(
        _numbers(fields["range_mm"], "deviation.range_mm", 2, "a lower and an upper bound"),
        "deviation.range_mm",
        lambda x: units.length_to_mm(x, length),
    )
    return _build(
        "deviation",
        lambda: t.DeviationSpec(
            deviation_id,
            part,
            (direction[0], direction[1], direction[2]),
            (limits[0], limits[1]),
        ),
    )


def _requirement(value: object, length: str) -> t.RequirementSpec:
    fields = _mapping(value, "requirement", _REQUIREMENT_KEYS)
    requirement_id = _identifier(fields["id"], "requirement.id")
    kind = fields["type"]
    if not isinstance(kind, str) or kind not in t.REQUIREMENT_TYPES:
        raise SidecarError(
            "requirement.type", f"must be one of {t.REQUIREMENT_TYPES}, got {kind!r}"
        )
    named = fields["parts"]
    if isinstance(named, str) or not isinstance(named, list) or len(named) != 2:
        raise SidecarError("requirement.parts", f"must name two parts, got {named!r}")
    first = _identifier(named[0], "requirement.parts[0]")
    second = _identifier(named[1], "requirement.parts[1]")
    minimum = _converted(
        [_number(fields["minimum_mm"], "requirement.minimum_mm")],
        "requirement.minimum_mm",
        lambda x: units.length_to_mm(x, length),
    )[0]
    return _build(
        "requirement",
        lambda: t.RequirementSpec(requirement_id, kind, (first, second), minimum),
    )


def _check_references(
    parts: tuple[PartRef, ...],
    joint: t.JointSpec,
    deviation: t.DeviationSpec,
    requirement: t.RequirementSpec,
) -> None:
    known = [part.id for part in parts]
    for field, name in (
        ("joint.fixed_part", joint.fixed_part),
        ("joint.moving_part", joint.moving_part),
        ("deviation.part", deviation.part),
        ("requirement.parts[0]", requirement.parts[0]),
        ("requirement.parts[1]", requirement.parts[1]),
    ):
        if name not in known:
            raise SidecarError(field, f"unknown part id {name!r}; the parts are {', '.join(known)}")


def parse_sidecar(text: str) -> Sidecar:
    """The validated sidecar in ``text``. Touches no file."""
    if len(text.encode("utf-8")) > MAX_SIDECAR_BYTES:
        raise SidecarError("sidecar", f"is larger than {MAX_SIDECAR_BYTES} bytes")
    fields = _mapping(_load_document(text), "sidecar", _TOP_KEYS)
    version = fields["schema_version"]
    if isinstance(version, bool) or not isinstance(version, int) or version != SCHEMA_VERSION:
        raise SidecarError(
            "schema_version", f"must be the integer {SCHEMA_VERSION}, got {version!r}"
        )
    length, angle = _units(fields["units"])
    parts = _parts(fields["parts"])
    joint = _joint(fields["joint"], length, angle)
    deviation = _deviation(fields["deviation"], length)
    requirement = _requirement(fields["requirement"], length)
    _check_references(parts, joint, deviation, requirement)
    return Sidecar(parts, joint, deviation, requirement)


def parse_sidecar_bytes(data: bytes) -> Sidecar:
    """:func:`parse_sidecar` for the bytes of a file, which must be UTF-8."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SidecarError("sidecar", f"is not UTF-8: {exc.reason}") from None
    return parse_sidecar(text)


# --- files ----------------------------------------------------------------------------------

Reader = Callable[[Path], step_import.StepContent]


@dataclass(frozen=True)
class LoadedPart:
    """A part as loaded: its file, pinned hash, the solid chosen from it and the file's unit."""

    id: str
    file: str
    sha256: str
    solid: step_import.StepSolid
    length_unit: str


@dataclass(frozen=True)
class LoadedAssembly:
    """The assembly with the facts a report needs about where each part came from."""

    assembly: t.Assembly
    parts: tuple[LoadedPart, ...]
    sidecar_sha256: str


def resolve_part_path(folder: Path, relative: str, field: str) -> Path:
    """The path of a part file inside ``folder``, or a refusal naming ``field``.

    The text rules run first. Then each directory component below ``folder`` is checked with
    ``lstat``, one at a time, so a refusal comes before anything outside ``folder`` is touched. The
    last component is checked when the file is read.
    """
    if relative.startswith("/"):
        raise SidecarError(
            field, f"must be relative to the sidecar, got the absolute path {relative!r}"
        )
    if "\x00" in relative:
        raise SidecarError(field, "must not hold a NUL character")
    if "\\" in relative:
        raise SidecarError(field, f"must use '/' and no backslash, got {relative!r}")
    segments = relative.split("/")
    for segment in segments:
        if segment == "":
            raise SidecarError(field, f"must not hold an empty path segment, got {relative!r}")
        if segment in (".", ".."):
            raise SidecarError(field, f"must not hold a {segment!r} segment, got {relative!r}")
    current = folder
    for segment in segments[:-1]:
        current = current / segment
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            raise SidecarError(field, f"directory {segment!r} not found") from None
        except OSError as exc:
            raise SidecarError(
                field, f"directory {segment!r} cannot be inspected: {exc.strerror}"
            ) from None
        if stat.S_ISLNK(info.st_mode):
            raise SidecarError(field, f"directory {segment!r} is a symbolic link")
        if not stat.S_ISDIR(info.st_mode):
            raise SidecarError(field, f"{segment!r} is not a directory")
    return current / segments[-1]


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _choose(
    selector: int | str, content: step_import.StepContent, field: str
) -> tuple[step_import.StepSolid, Any]:
    listed = content.inspection.solids
    if isinstance(selector, int):
        if selector >= len(listed):
            raise SidecarError(
                field,
                f"index {selector} is out of range: the file holds {_plural(len(listed), 'solid')}",
            )
        position = selector
    else:
        matches = [i for i, solid in enumerate(listed) if solid.name == selector]
        if not matches:
            names = ", ".join(repr(solid.name) for solid in listed)
            raise SidecarError(
                field, f"the file has no solid named {selector!r}; its names are {names}"
            )
        if len(matches) > 1:
            raise SidecarError(
                field,
                f"the file has {_plural(len(matches), 'solid')} named {selector!r}; "
                "select by index",
            )
        position = matches[0]
    chosen = listed[position]
    problem = step_import.solid_problem(chosen)
    if problem is not None:
        raise SidecarError(field, problem)
    return chosen, content.solids[position]


def load_assembly_detailed(path: str | Path, reader: Reader | None = None) -> LoadedAssembly:
    """Load the sidecar at ``path`` and the STEP files beside it, or refuse naming the field.

    Every file is checked and hashed before any STEP file is passed to ``reader``, so a refusal
    never follows kernel work on a file of the same sidecar. ``reader`` defaults to
    :func:`step_import.read_step`.
    """
    sidecar_path = Path(path)
    try:
        data = step_import.read_bounded(sidecar_path, MAX_SIDECAR_BYTES)
    except step_import.StepImportError as exc:
        raise SidecarError("sidecar", str(exc)) from None
    parsed = parse_sidecar_bytes(data)
    folder = sidecar_path.parent
    files: list[Path] = []
    for index, part in enumerate(parsed.parts):
        field = f"parts[{index}].step"
        file_path = resolve_part_path(folder, part.file, f"{field}.file")
        try:
            raw = step_import.read_bounded(file_path, step_import.MAX_STEP_BYTES)
        except step_import.StepImportError as exc:
            raise SidecarError(f"{field}.file", str(exc)) from None
        digest = hashlib.sha256(raw).hexdigest()
        if digest != part.sha256:
            raise SidecarError(
                f"{field}.sha256",
                f"does not match the file: the sidecar pins {part.sha256}, "
                f"the file hashes to {digest}",
            )
        files.append(file_path)
    read: Reader = reader if reader is not None else step_import.read_step
    solids: dict[str, Any] = {}
    loaded: list[LoadedPart] = []
    for index, (part, file_path) in enumerate(zip(parsed.parts, files, strict=True)):
        field = f"parts[{index}].step"
        try:
            content = read(file_path)
        except step_import.StepImportError as exc:
            raise SidecarError(f"{field}.file", str(exc)) from None
        if len(content.solids) != len(content.inspection.solids):
            raise SidecarError(
                f"{field}.file", "the reader returned a different number of solids than it listed"
            )
        chosen, solid = _choose(part.solid, content, f"{field}.solid")
        solids[part.id] = solid
        loaded.append(
            LoadedPart(part.id, part.file, part.sha256, chosen, content.inspection.length_unit)
        )
    sidecar_digest = hashlib.sha256(data).hexdigest()
    assembly = _build(
        "sidecar",
        lambda: t.Assembly(
            id=sidecar_path.stem,
            parts=solids,
            joint=parsed.joint,
            deviation=parsed.deviation,
            requirement=parsed.requirement,
            source=f"sidecar {sidecar_path.name} sha256 {sidecar_digest}",
        ),
    )
    return LoadedAssembly(assembly, tuple(loaded), sidecar_digest)


def load_assembly(path: str | Path, reader: Reader | None = None) -> t.Assembly:
    """The :class:`Assembly` of the sidecar at ``path``. See :func:`load_assembly_detailed`."""
    return load_assembly_detailed(path, reader).assembly
