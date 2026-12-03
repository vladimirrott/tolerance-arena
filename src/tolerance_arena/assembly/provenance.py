# SPDX-License-Identifier: EUPL-1.2
"""Where an assembly came from, and the check that it is still the same (AP-07, AP-08).

A sidecar assembly is bound by the SHA-256 of the sidecar and of every STEP file it names. A family
assembly is bound by the family id, its version and its parameters. ``recheck`` runs before any
replay measurement and refuses the bundle, naming the file or the two versions, when one of them
differs. Nothing is searched for: a file that is not where the record says it is, is missing.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tolerance_arena.assembly import families, sidecar, step_import


class ProvenanceError(ValueError):
    """A recorded source file or family version differs from what is there now."""


class SidecarRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class StepRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    file: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FamilyRef(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    parameters: dict[str, float]


class Provenance(BaseModel):
    """The recorded source of one assembly: a sidecar with its files, or a family."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["sidecar", "family"]
    assembly_id: str = Field(min_length=1)
    sidecar: SidecarRef | None = None
    step_files: dict[str, StepRef] | None = None
    family: FamilyRef | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> Provenance:
        if self.kind == "sidecar":
            if self.sidecar is None or not self.step_files or self.family is not None:
                raise ValueError("a sidecar provenance has a sidecar and step files, no family")
        elif self.family is None or self.sidecar is not None or self.step_files is not None:
            raise ValueError("a family provenance has a family, no sidecar and no step files")
        return self


def capture_sidecar(path: str | Path, loaded: sidecar.LoadedAssembly) -> Provenance:
    """The provenance of the sidecar at ``path`` as ``loaded`` read it."""
    return Provenance(
        kind="sidecar",
        assembly_id=loaded.assembly.id,
        sidecar=SidecarRef(path=str(path), sha256=loaded.sidecar_sha256),
        step_files={part.id: StepRef(file=part.file, sha256=part.sha256) for part in loaded.parts},
    )


def capture_family(
    assembly_id: str, family_id: str, version: str, parameters: dict[str, float]
) -> Provenance:
    return Provenance(
        kind="family",
        assembly_id=assembly_id,
        family=FamilyRef(id=family_id, version=version, parameters=dict(parameters)),
    )


def _digest(path: Path, limit: int, label: str) -> str:
    try:
        return hashlib.sha256(step_import.read_bounded(path, limit)).hexdigest()
    except step_import.StepImportError as exc:
        if str(exc) == "file not found":
            raise ProvenanceError(f"{label} is missing at {path}") from None
        raise ProvenanceError(f"{label} cannot be read: {exc}") from None


def recheck(provenance: Provenance, *, sidecar_path: str | Path | None = None) -> None:
    """Refuse when the recorded source differs now. ``sidecar_path`` replaces the recorded path."""
    if provenance.kind == "family":
        _recheck_family(provenance)
        return
    assert provenance.sidecar is not None and provenance.step_files is not None
    path = Path(sidecar_path if sidecar_path is not None else provenance.sidecar.path)
    current = _digest(path, sidecar.MAX_SIDECAR_BYTES, f"sidecar {path.name}")
    if current != provenance.sidecar.sha256:
        raise ProvenanceError(
            f"sidecar {path.name} changed: recorded sha256 {provenance.sidecar.sha256}, "
            f"current {current}"
        )
    for part_id in sorted(provenance.step_files):
        ref = provenance.step_files[part_id]
        try:
            file_path = sidecar.resolve_part_path(
                path.parent, ref.file, f"step file of part {part_id}"
            )
        except sidecar.SidecarError as exc:
            raise ProvenanceError(str(exc)) from None
        label = f"STEP file {ref.file} of part {part_id}"
        found = _digest(file_path, step_import.MAX_STEP_BYTES, label)
        if found != ref.sha256:
            raise ProvenanceError(f"{label} changed: recorded sha256 {ref.sha256}, current {found}")


def _recheck_family(provenance: Provenance) -> None:
    assert provenance.family is not None
    ref = provenance.family
    try:
        current = families.family(ref.id)
    except families.FamilyError as exc:
        raise ProvenanceError(f"family {ref.id} is unknown: {exc}") from None
    if current.version != ref.version:
        raise ProvenanceError(
            f"family {ref.id} version changed: recorded {ref.version}, current {current.version}"
        )
    try:
        families.validate_params(ref.id, ref.parameters)
    except families.FamilyError as exc:
        raise ProvenanceError(f"family {ref.id} parameters are refused now: {exc}") from None
