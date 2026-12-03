# SPDX-License-Identifier: EUPL-1.2
"""Read one STEP file: its declared length unit and its solids, in millimetres.

OCCT scales every coordinate to its target unit ``xstep.cascade.unit`` (``MM`` by default) using the
unit the file declares. This module reads the declared name, accepts the units in
:data:`LENGTH_UNITS_MM`, refuses a file that declares none, an unknown one or two different ones,
and refuses to run when the target unit is not ``MM``. It lists every solid with its volume,
bounding box and validity; deciding whether a solid is usable is :func:`solid_problem`.

The kernel libraries load inside :func:`read_step`, so importing this module (and the sidecar
parser that uses it) needs no CAD library. The file is parsed in the calling process.
"""

from __future__ import annotations

import math
import os
import stat
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_STEP_BYTES = 50_000_000
_STEP_MAGIC = b"ISO-10303-21"
_CHUNK = 1 << 20

# lower-case declared name -> (name reported, millimetres per unit)
LENGTH_UNITS_MM: dict[str, tuple[str, float]] = {
    "millimetre": ("millimetre", 1.0),
    "centimetre": ("centimetre", 10.0),
    "micrometre": ("micrometre", 0.001),
    "metre": ("metre", 1000.0),
    "inch": ("inch", 25.4),
    "foot": ("foot", 304.8),
}


class StepImportError(ValueError):
    """A file cannot be read safely, or its content cannot be used. The text says why."""


@dataclass(frozen=True)
class StepSolid:
    """One solid of a STEP file, as the kernel reports it, in millimetres."""

    index: int
    name: str
    volume_mm3: float
    bbox_min_mm: tuple[float, float, float]
    bbox_max_mm: tuple[float, float, float]
    valid: bool


@dataclass(frozen=True)
class StepInspection:
    """What a STEP file declares and holds. ``unit_mm`` is millimetres per declared unit."""

    length_unit: str
    unit_mm: float
    solids: tuple[StepSolid, ...]


@dataclass(frozen=True)
class StepContent:
    """The inspection and the kernel solids, in the same order."""

    inspection: StepInspection
    solids: tuple[Any, ...]


def read_bounded(path: str | Path, limit: int) -> bytes:
    """The bytes of a regular file of at most ``limit`` bytes that is not a symbolic link.

    The size comes from ``lstat`` before any read, and at most ``limit + 1`` bytes are read, so an
    oversized or growing file is refused without being read in full.
    """
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        raise StepImportError("file not found") from None
    except OSError as exc:
        raise StepImportError(f"cannot be inspected: {exc.strerror}") from None
    if stat.S_ISLNK(info.st_mode):
        raise StepImportError("is a symbolic link")
    if not stat.S_ISREG(info.st_mode):
        raise StepImportError("is not a regular file")
    if info.st_size > limit:
        raise StepImportError(f"is {info.st_size} bytes, larger than the limit of {limit} bytes")
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise StepImportError(f"cannot be opened: {exc.strerror}") from None
    chunks: list[bytes] = []
    total = 0
    try:
        while total <= limit:
            chunk = os.read(descriptor, min(_CHUNK, limit + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    except OSError as exc:
        raise StepImportError(f"cannot be read: {exc.strerror}") from None
    finally:
        os.close(descriptor)
    if total > limit:
        raise StepImportError(f"grew past the limit of {limit} bytes while it was read")
    return b"".join(chunks)


def length_unit(names: Sequence[str]) -> tuple[str, float]:
    """The one declared length unit as ``(name, millimetres per unit)``, or a refusal."""
    if not names or any(not name.strip() for name in names):
        raise StepImportError("declares no length unit, so its scale cannot be trusted")
    distinct = sorted({name.strip().lower() for name in names})
    if len(distinct) > 1:
        raise StepImportError(f"declares more than one length unit: {', '.join(distinct)}")
    key = distinct[0]
    if key not in LENGTH_UNITS_MM:
        raise StepImportError(
            f"declares the length unit {names[0].strip()!r}, which is not supported; "
            f"supported units are {', '.join(LENGTH_UNITS_MM)}"
        )
    return LENGTH_UNITS_MM[key]


def describe_solid(index: int, name: str, solid: Any) -> StepSolid:
    """The listed form of a kernel solid. A property that raises reads as invalid and non-finite."""
    nan = float("nan")
    try:
        volume = float(solid.volume)
        box = solid.bounding_box()
        low = (float(box.min.X), float(box.min.Y), float(box.min.Z))
        high = (float(box.max.X), float(box.max.Y), float(box.max.Z))
        valid = bool(solid.is_valid)
    except Exception:  # noqa: BLE001 - the kernel may raise anything; the solid is then unusable
        return StepSolid(index, name, nan, (nan, nan, nan), (nan, nan, nan), False)
    return StepSolid(index, name, volume, low, high, valid)


def solid_problem(solid: StepSolid) -> str | None:
    """Why a listed solid cannot be used as a part, or ``None`` when it can."""
    if not solid.valid:
        return "the solid is not valid (the kernel's shape check failed)"
    if not math.isfinite(solid.volume_mm3) or solid.volume_mm3 <= 0.0:
        return f"the solid has a volume that is not finite and positive: {solid.volume_mm3}"
    if not all(math.isfinite(value) for value in (*solid.bbox_min_mm, *solid.bbox_max_mm)):
        return "the solid has a bounding box that is not finite"
    return None


def _has_step_header(path: Path) -> bool:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return False
    try:
        return os.read(descriptor, 64).lstrip().startswith(_STEP_MAGIC)
    finally:
        os.close(descriptor)


def _leaf_solids(node: Any) -> Iterator[tuple[str, Any]]:
    from build123d import Solid

    if node.children:
        for child in node.children:
            yield from _leaf_solids(child)
    elif isinstance(node, Solid):
        yield (node.label or "", node)
    else:
        for solid in node.solids():
            yield ("", solid)


@contextmanager
def _silenced_kernel_messages() -> Iterator[None]:
    """Take the printers off the kernel messenger, then put them back.

    The STEP parser prints its syntax errors to standard output at the highest gravity, which
    would corrupt a ``--json`` document.
    """
    from OCP.Message import Message

    messenger = Message.DefaultMessenger_s()
    printers = list(messenger.Printers())
    for printer in printers:
        messenger.RemovePrinter(printer)
    try:
        yield
    finally:
        for printer in printers:
            messenger.AddPrinter(printer)


def _read_with_kernel(path: Path) -> StepContent:
    from build123d import import_step
    from OCP.collections import Sequence_TCollection_AsciiString
    from OCP.IFSelect import IFSelect_ReturnStatus
    from OCP.Interface import Interface_Static
    from OCP.STEPControl import STEPControl_Reader

    with _silenced_kernel_messages():
        reader = STEPControl_Reader()
        # FileUnits on a reader whose read failed crashes the process on the installed build
        # (measured 2026-12-02), so the status is checked first.
        if reader.ReadFile(str(path)) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise StepImportError("cannot be read as STEP: the reader reported a failure")
        lengths = Sequence_TCollection_AsciiString()
        angles = Sequence_TCollection_AsciiString()
        solid_angles = Sequence_TCollection_AsciiString()
        reader.FileUnits(lengths, angles, solid_angles)
        names = [lengths.Value(i + 1).ToCString() for i in range(lengths.Length())]
        unit_name, unit_mm = length_unit(names)
        target = Interface_Static.CVal_s("xstep.cascade.unit")
        if target != "MM":
            raise StepImportError(
                f"the reader's target unit xstep.cascade.unit is {target!r}, not 'MM'; "
                "coordinates would not be in millimetres"
            )
        found = list(_leaf_solids(import_step(str(path))))
    if not found:
        raise StepImportError("holds no solid")
    solids = tuple(solid for _, solid in found)
    listed = tuple(describe_solid(index, name, solid) for index, (name, solid) in enumerate(found))
    return StepContent(StepInspection(unit_name, unit_mm, listed), solids)


def read_step(path: str | Path) -> StepContent:
    """The declared unit and the solids of the STEP file at ``path``, or a refusal.

    The caller has already vetted the path (relative, no symbolic link, within the size cap).
    """
    target = Path(path)
    if not _has_step_header(target):
        raise StepImportError("is not a STEP file: it does not start with ISO-10303-21")
    try:
        return _read_with_kernel(target)
    except StepImportError:
        raise
    except Exception as exc:  # noqa: BLE001 - the kernel may raise anything; it is a refusal here
        raise StepImportError(f"the kernel could not read the file: {exc}") from None
