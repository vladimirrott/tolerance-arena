# SPDX-License-Identifier: EUPL-1.2
"""``arena assembly`` commands: ``validate``, ``inspect`` and ``export-meshes``, then the five
measuring commands.

``validate`` loads a sidecar and the STEP files beside it and prints what it loaded. It measures
nothing. ``inspect`` prints what one STEP file declares and holds, so a sidecar can be written by
hand. ``export-meshes`` writes one glTF per part of a sidecar assembly or a named family at one
pose, with a manifest that holds the measured gap (``assembly/export.py``). Each has a ``--json``
form. A refusal exits 2 and names the field; success exits 0.

``verify``, ``sweep``, ``search``, ``replay`` and ``report`` (issue 53) are defined in
``commands.py`` and added to this parser, so ``arena assembly`` keeps one entry point.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from tolerance_arena import meshes
from tolerance_arena.assembly import commands, export, families, sidecar, step_import
from tolerance_arena.assembly import types as t
from tolerance_arena.kernel_types import NativeQueryError
from tolerance_arena.verify import printable_ascii

FAIL_CLOSED = 2
SCOPE_STATEMENT = (
    "Nothing was measured: this command checks that the sidecar and its STEP files load, "
    "not a clearance, a pose or a requirement."
)
EXPORT_SCOPE_STATEMENT = (
    "The gap is measured at this pose only: no verdict was computed and no other pose was measured."
)
_DECIMAL = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")


def _number(text: str) -> float:
    # float() also accepts '4_5', ' 45' and 'nan'; take plain decimals only.
    if not _DECIMAL.fullmatch(text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a plain decimal number")
    return float(text)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="arena assembly",
        description=(
            "Load a STEP assembly from a sidecar file, inspect one STEP file, or run the clearance "
            "checks on a sidecar or a family."
        ),
    )
    names = "{validate,inspect,export-meshes," + ",".join(commands.NAMES) + "}"
    sub = parser.add_subparsers(dest="command", required=True, metavar=names)
    validate = sub.add_parser(
        "validate", help="load a sidecar and its STEP files; print what loaded, measure nothing"
    )
    validate.add_argument("sidecar", help="the sidecar YAML file, beside its STEP files")
    validate.add_argument("--json", action="store_true", help="print one JSON document")
    inspect = sub.add_parser(
        "inspect", help="print the declared unit, the solids, volumes, boxes and validity"
    )
    inspect.add_argument("step", help="a STEP file")
    inspect.add_argument("--json", action="store_true", help="print one JSON document")
    exported = sub.add_parser(
        "export-meshes",
        help="write one glTF per part of a pose, plus a manifest with the measured gap",
    )
    source = exported.add_mutually_exclusive_group(required=True)
    source.add_argument("--sidecar", help="a sidecar YAML file, beside its STEP files")
    family_names = ", ".join(families.family_ids())
    source.add_argument(
        "--family", help=f"a mechanism family, built at its planted parameters: {family_names}"
    )
    exported.add_argument(
        "--q",
        type=_number,
        required=True,
        help="joint coordinate: degrees for a revolute joint, millimetres for a prismatic one",
    )
    exported.add_argument(
        "--delta-mm",
        type=_number,
        required=True,
        help="deviation in mm (a negative value works as --delta-mm=-1.2)",
    )
    exported.add_argument(
        "--output", required=True, help="directory for the .glb files and manifest.json"
    )
    exported.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="with --family: replace one planted parameter; repeat for more",
    )
    exported.add_argument(
        "--tessellation-mm",
        type=_number,
        default=meshes.DEFAULT_TESSELLATION_TOLERANCE_MM,
        help=(
            "linear tessellation tolerance in mm "
            f"(default: {meshes.DEFAULT_TESSELLATION_TOLERANCE_MM:g})"
        ),
    )
    exported.add_argument("--json", action="store_true", help="print the manifest as JSON")
    commands.add_parsers(sub)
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


def _family_params(family_id: str, pairs: Sequence[str]) -> dict[str, float]:
    """The planted parameters of ``family_id`` with each ``NAME=VALUE`` in ``pairs`` applied."""
    values = dict(families.planted(family_id).params)
    seen: set[str] = set()
    for pair in pairs:
        name, separator, text = pair.partition("=")
        if not separator or not name or not text:
            raise families.FamilyError(f"--param needs NAME=VALUE, got {pair!r}")
        if name in seen:
            raise families.FamilyError(f"--param {name} was given twice")
        seen.add(name)
        try:
            values[name] = _number(text)
        except argparse.ArgumentTypeError as exc:
            raise families.FamilyError(f"--param {name}: {exc}") from None
    return values


def _assembly_to_export(
    args: argparse.Namespace, reader: sidecar.Reader | None
) -> tuple[t.Assembly, str]:
    """The assembly named by ``--sidecar`` or ``--family``, and a line that says what was built."""
    if args.sidecar is not None:
        if args.param:
            raise families.FamilyError("--param applies to --family, not to --sidecar")
        return sidecar.load_assembly(args.sidecar, reader), f"sidecar {Path(args.sidecar).name}"
    family = families.family(args.family)
    params = _family_params(family.id, args.param)
    note = "planted parameters" if not args.param else f"{len(args.param)} parameter(s) replaced"
    return families.build(family.id, params), f"family {family.id}, {note}"


def _export(
    args: argparse.Namespace, reader: sidecar.Reader | None, measure: export.MeasureFn | None
) -> int:
    try:
        assembly, built = _assembly_to_export(args, reader)
        manifest = export.export_pose(
            assembly,
            args.q,
            args.delta_mm,
            args.output,
            tessellation_tolerance_mm=args.tessellation_mm,
            measure_fn=measure,
        )
    except (
        sidecar.SidecarError,
        t.AssemblyError,
        NativeQueryError,
        meshes.MeshExportError,
        OSError,
    ) as exc:
        print(f"refused: {printable_ascii(str(exc))}", file=sys.stderr)
        return FAIL_CLOSED
    if args.json:
        _emit(manifest)
        return 0
    block = manifest["pose"]
    joint, measurement = block["joint"], block["measurement"]
    requirement = block["requirement"]
    print(f"assembly: {block['assembly_id']}")
    print(f"built from: {built}")
    print(f"source: {block['source']}")
    print(f"pose: q={_g(joint['q'])} {joint['unit']} delta_mm={_g(block['deviation']['delta_mm'])}")
    overlap = " (the parts touch or overlap)" if measurement["overlap"] else ""
    print(f"measured_gap_mm: {_g(measurement['distance_mm'])}{overlap}")
    print(
        f"requirement: {requirement['id']} {requirement['type']} {' '.join(requirement['parts'])} "
        f"minimum={_g(requirement['minimum_mm'])} mm"
    )
    print(f"unit: {meshes.CAD_UNIT}; view unit: {meshes.VIEW_UNIT}, +Y up")
    print("cad_to_view: 0.001 * (x, z, -y), one 4 by 4 matrix in the manifest")
    for piece in manifest["pieces"]:
        print(f"wrote {Path(args.output) / piece['file_name']} sha256={piece['sha256']}")
    print(f"wrote {Path(args.output) / meshes.MANIFEST_NAME}")
    print(EXPORT_SCOPE_STATEMENT)
    return 0


def main(
    argv: Sequence[str],
    *,
    reader: sidecar.Reader | None = None,
    measure: export.MeasureFn | None = None,
    measurer_factory: Callable[[Any], Any] | None = None,
) -> int:
    """Run one ``arena assembly`` command.

    ``reader`` replaces the STEP importer, ``measure`` the kernel query of ``export-meshes`` and
    ``measurer_factory`` the kernel measurer of the measuring commands, in tests.
    """
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as exc:  # argparse: 0 for --help, 2 for a usage error
        return exc.code if isinstance(exc.code, int) else FAIL_CLOSED
    if args.command == "validate":
        return _validate(args, reader)
    if args.command == "export-meshes":
        return _export(args, reader, measure)
    if args.command == "inspect":
        return _inspect(args, reader)
    return commands.run(args, reader=reader, measurer_factory=measurer_factory)
