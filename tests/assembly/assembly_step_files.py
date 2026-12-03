# SPDX-License-Identifier: EUPL-1.2
"""Write STEP files that declare a chosen length unit, for the tests of issue 50.

``build123d.export_step`` always declares millimetres, so a file in inches or metres comes from the
OCP writer with its ``write.step.unit`` setting. The setting only takes effect after a writer
exists, and it is process-wide, so it is put back to ``MM`` after every write.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from build123d import Box, Compound, Location, export_step
from OCP.Interface import Interface_Static
from OCP.Message import Message, Message_Gravity
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

FIXED_TIMESTAMP = "2026-01-01T00:00:00"

# writer unit -> (the name OCCT reads back, millimetres per declared unit)
UNITS: dict[str, tuple[str, float]] = {
    "MM": ("millimetre", 1.0),
    "CM": ("centimetre", 10.0),
    "M": ("metre", 1000.0),
    "UM": ("micrometre", 0.001),
    "INCH": ("INCH", 25.4),
    "FT": ("FOOT", 304.8),
}


def _quiet() -> None:
    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Gravity.Message_Fail)


def write_step_in_unit(shape: Any, path: Path, unit: str = "MM") -> Path:
    """Write ``shape`` (millimetres in memory) to ``path`` declaring ``unit``."""
    _quiet()
    writer = STEPControl_Writer()
    try:
        if not Interface_Static.SetCVal_s("write.step.unit", unit):
            raise ValueError(f"the STEP writer refused the unit {unit!r}")
        writer.Transfer(shape.wrapped, STEPControl_AsIs)
        writer.Write(str(path))
    finally:
        Interface_Static.SetCVal_s("write.step.unit", "MM")
    return path


def write_named_step(path: Path, *named: tuple[str, Any]) -> Path:
    """A millimetre file that holds one labelled solid per ``(name, solid)``, in order."""
    parts = []
    for name, solid in named:
        solid.label = name
        parts.append(solid)
    export_step(Compound(children=parts), path, timestamp=FIXED_TIMESTAMP)
    return path


def box_at(x: float, size: tuple[float, float, float] = (10.0, 10.0, 10.0)) -> Any:
    return Box(*size).move(Location((x, 0.0, 0.0)))
