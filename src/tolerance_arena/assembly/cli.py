# SPDX-License-Identifier: EUPL-1.2
"""``arena assembly validate`` and ``arena assembly inspect``.

``validate`` loads a sidecar and the STEP files beside it and prints what it loaded. It measures
nothing. ``inspect`` prints what one STEP file declares and holds, so a sidecar can be written by
hand. Both have a ``--json`` form. A refusal exits 2 and names the field; success exits 0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path

from tolerance_arena.assembly import sidecar, step_import
from tolerance_arena.assembly import types as t
from tolerance_arena.verify import printable_ascii

FAIL_CLOSED = 2
SCOPE_STATEMENT = (
    "Nothing was measured: this command checks that the sidecar and its STEP files load, "
    "not a clearance, a pose or a requirement."
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arena assembly",
        description="Load a STEP assembly from a sidecar file, or inspect one STEP file.",
    )
    commands = parser.add_subparsers(dest="command", required=True, metavar="{validate,inspect}")
    validate = commands.add_parser(
        "validate", help="load a sidecar and its STEP files; print what loaded, measure nothing"
    )
    validate.add_argument("sidecar", help="the sidecar YAML file, beside its STEP files")
    validate.add_argument("--json", action="store_true", help="print one JSON document")
    inspect = commands.add_parser(
        "inspect", help="print the declared unit, the solids, volumes, boxes and validity"
    )
    inspect.add_argument("step", help="a STEP file")
    inspect.add_argument("--json", action="store_true", help="print one JSON document")
    return parser


def _g(value: float) -> str:
    return "none" if not math.isfinite(value) else format(value, ".10g")


def _vector(values: Sequence[float]) -> str:
    return "(" + ", ".join(_g(value) for value in values) + ")"


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def _solid_json(solid: step_import.StepSolid) -> dict[str, object]:
    return {
        "index": solid.index,
        "name": solid.name,
        "volume_mm3": _finite(solid.volume_mm3),
        "bbox_min_mm": [_finite(value) for value in solid.bbox_min_mm],
        "bbox_max_mm": [_finite(value) for value in solid.bbox_max_mm],
        "valid": solid.valid,
    }


def _solid_text(solid: step_import.StepSolid) -> str:
    return (
        f"[{solid.index}] name={printable_ascii(repr(solid.name))} "
        f"volume_mm3={_g(solid.volume_mm3)} bbox_min_mm={_vector(solid.bbox_min_mm)} "
        f"bbox_max_mm={_vector(solid.bbox_max_mm)} valid={'yes' if solid.valid else 'no'}"
    )


def _joint_json(joint: t.JointSpec) -> dict[str, object]:
    return {
        "id": joint.id,
        "kind": joint.kind,
        "fixed_part": joint.fixed_part,
        "moving_part": joint.moving_part,
        "axis": list(joint.axis),
        "origin_mm": list(joint.origin_mm),
        "range": list(joint.range),
        "range_unit": "deg" if joint.kind == "revolute" else "mm",
    }


def _validate_document(loaded: sidecar.LoadedAssembly) -> dict[str, object]:
    assembly = loaded.assembly
    return {
        "valid": True,
        "assembly_id": assembly.id,
        "source": assembly.source,
        "sidecar_sha256": loaded.sidecar_sha256,
        "parts": [
            {
                "id": part.id,
                "file": part.file,
                "sha256": part.sha256,
                "length_unit": part.length_unit,
                "solid": _solid_json(part.solid),
            }
            for part in loaded.parts
        ],
        "joint": _joint_json(assembly.joint),
        "deviation": {
            "id": assembly.deviation.id,
            "part": assembly.deviation.part,
            "direction": list(assembly.deviation.direction),
            "range_mm": list(assembly.deviation.range_mm),
        },
        "requirement": {
            "id": assembly.requirement.id,
            "type": assembly.requirement.type,
            "parts": list(assembly.requirement.parts),
            "minimum_mm": assembly.requirement.minimum_mm,
        },
        "scope_statement": SCOPE_STATEMENT,
    }


def _validate_text(loaded: sidecar.LoadedAssembly) -> str:
    assembly = loaded.assembly
    joint, deviation, requirement = assembly.joint, assembly.deviation, assembly.requirement
    unit = "deg" if joint.kind == "revolute" else "mm"
    lines = [
        f"assembly: {printable_ascii(assembly.id)}",
        f"source: {printable_ascii(assembly.source)}",
        "parts:",
    ]
    for part in loaded.parts:
        lines.append(
            f"  {part.id}: file={printable_ascii(part.file)} sha256={part.sha256} "
            f"unit={part.length_unit}"
        )
        lines.append(f"    {_solid_text(part.solid)}")
    lines += [
        f"joint: {joint.id} {joint.kind} fixed_part={joint.fixed_part} "
        f"moving_part={joint.moving_part} axis={_vector(joint.axis)} "
        f"origin_mm={_vector(joint.origin_mm)} range={_vector(joint.range)} {unit}",
        f"deviation: {deviation.id} part={deviation.part} direction={_vector(deviation.direction)} "
        f"range={_vector(deviation.range_mm)} mm",
        f"requirement: {requirement.id} {requirement.type} {' '.join(requirement.parts)} "
        f"minimum={_g(requirement.minimum_mm)} mm",
        SCOPE_STATEMENT,
    ]
    return "\n".join(lines)


def _emit(document: dict[str, object]) -> None:
    print(json.dumps(document, indent=2, allow_nan=False))


def _validate(args: argparse.Namespace, reader: sidecar.Reader | None) -> int:
    try:
        loaded = sidecar.load_assembly_detailed(args.sidecar, reader)
    except sidecar.SidecarError as exc:
        if args.json:
            _emit({"valid": False, "field": exc.field, "error": exc.reason})
        else:
            print(f"refused: {printable_ascii(str(exc))}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(_validate_document(loaded))
    else:
        print(_validate_text(loaded))
    return 0


def _inspect(args: argparse.Namespace, reader: sidecar.Reader | None) -> int:
    path = Path(args.step)
    try:
        data = step_import.read_bounded(path, step_import.MAX_STEP_BYTES)
        content = (reader if reader is not None else step_import.read_step)(path)
    except step_import.StepImportError as exc:
        if args.json:
            _emit({"readable": False, "error": str(exc)})
        else:
            print(f"refused: {printable_ascii(str(exc))}", file=sys.stderr)
        return FAIL_CLOSED
    inspection = content.inspection
    digest = hashlib.sha256(data).hexdigest()
    if args.json:
        _emit(
            {
                "file": path.name,
                "size_bytes": len(data),
                "sha256": digest,
                "length_unit": inspection.length_unit,
                "unit_mm": inspection.unit_mm,
                "solids": [_solid_json(solid) for solid in inspection.solids],
            }
        )
        return 0
    print(f"file: {printable_ascii(path.name)}")
    print(f"size_bytes: {len(data)}")
    print(f"sha256: {digest}")
    print(f"length_unit: {inspection.length_unit} (1 unit = {_g(inspection.unit_mm)} mm)")
    print(f"solids: {len(inspection.solids)}")
    for solid in inspection.solids:
        print(f"  {_solid_text(solid)}")
    return 0


def main(argv: Sequence[str], *, reader: sidecar.Reader | None = None) -> int:
    """Run ``validate`` or ``inspect``. ``reader`` replaces the STEP importer in tests."""
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as exc:  # argparse: 0 for --help, 2 for a usage error
        return exc.code if isinstance(exc.code, int) else FAIL_CLOSED
    if args.command == "validate":
        return _validate(args, reader)
    return _inspect(args, reader)
