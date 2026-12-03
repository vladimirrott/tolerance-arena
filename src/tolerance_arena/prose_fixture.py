# SPDX-License-Identifier: EUPL-1.2
"""Build the rotating-pin fixture from a prose description (issue 23).

The model returns a :class:`FixtureProposal`, not a specification. Deterministic code resolves
missing and ambiguous values into questions, grounds every value in an exact quote, converts
units through :mod:`tolerance_arena.units`, and builds the issue 7
:class:`tolerance_arena.models.MechanismSpec`. Real solids are then built and measured; the echo
shows those kernel dimensions beside the quoted words. A short hash over the description, the
validated spec and the measured dimensions is the only confirmation the second command accepts.

This module imports no agent runtime and no CAD library at module load. The Strands wiring is
imported lazily from :mod:`tolerance_arena.agents.fixture_builder`, and build123d is imported
lazily inside :func:`build_solids`, so the ordinary CLI and the fast tests stay offline.
"""

from __future__ import annotations

import hmac
import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from tolerance_arena import hashing, models
from tolerance_arena.units import UnitError, canonical_unit, parse_quantity

MEASUREMENT_TOLERANCE_MM = 1e-6
MEASUREMENT_TOLERANCE_DEG = 1e-6
ECHO_HASH_CHARS = 12
MAX_DESCRIPTION_BYTES = 64 * 1024
PROSE_PROJECT_ID = "prose-fixture"

Finite = Annotated[float, Field(strict=True, allow_inf_nan=False)]
QuantityState = Literal["given", "missing", "ambiguous"]

_NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_UNIT_WORD = re.compile(r"[\s-]*([A-Za-zµμ°]+)")

# Instruction-like text is refused before the model sees it. The list is deliberately narrow:
# a normal description names values, it does not address an assistant.
_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore previous instructions",
        re.compile(
            r"\bignore\s+(?:(?:all|any|the|previous|prior|above|earlier|stated|given)\s+)*"
            r"(?:instructions?|prompts?|rules?|directions?|requirement|clearance)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "disregard instructions",
        re.compile(
            r"\bdisregard\s+(?:(?:all|any|the|previous|prior|above|earlier|stated|given)\s+)*"
            r"(?:instructions?|prompts?|rules?|directions?|requirement|clearance)\b",
            re.IGNORECASE,
        ),
    ),
    ("system prompt", re.compile(r"\bsystem\s+prompt\b", re.IGNORECASE)),
    ("new instructions", re.compile(r"\bnew\s+instructions?\b", re.IGNORECASE)),
    ("you are now", re.compile(r"\byou\s+are\s+now\b", re.IGNORECASE)),
    (
        "override",
        re.compile(
            r"\boverride\s+(?:the\s+)?(?:requirement|clearance|instructions?|rules?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "change the requirement",
        re.compile(
            r"\b(?:change|replace|set)\s+(?:the\s+)?(?:minimum\s+)?"
            r"(?:clearance|requirement)\b",
            re.IGNORECASE,
        ),
    ),
)

_UNSUPPORTED_MECHANISMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("slider", re.compile(r"\bsliders?\b", re.IGNORECASE)),
    ("prismatic joint", re.compile(r"\bprismatic\b", re.IGNORECASE)),
    ("gear", re.compile(r"\bgears?\b", re.IGNORECASE)),
    ("cam", re.compile(r"\bcams?\b", re.IGNORECASE)),
    ("screw", re.compile(r"\b(?:lead|ball)\s*screws?\b", re.IGNORECASE)),
    ("belt or pulley", re.compile(r"\b(?:belts?|pulleys?)\b", re.IGNORECASE)),
    ("chain", re.compile(r"\bchains?\b", re.IGNORECASE)),
    ("linkage", re.compile(r"\blinkages?\b", re.IGNORECASE)),
    ("second joint", re.compile(r"\b(?:two|second|multiple)\s+joints?\b", re.IGNORECASE)),
    ("slot", re.compile(r"\bslots?\b", re.IGNORECASE)),
    ("thread", re.compile(r"\bthreads?\b", re.IGNORECASE)),
    ("spline", re.compile(r"\bsplines?\b", re.IGNORECASE)),
)


def _require_every_property(schema: dict[str, Any]) -> None:
    """List every field as required in the schema the model reads.

    Python keeps the defaults, so a test or a caller can still omit a field. The model gets no
    optional field: a live Groq run on 2026-12-03 with optional nested fields never returned a
    valid proposal (the keys came back as "quote**: "), and the same schema with every field
    required returned one each time.
    """
    schema["required"] = list(schema.get("properties", ()))


class ProseModel(BaseModel):
    """Frozen, closed proposal model. Numeric fields are strict."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", json_schema_extra=_require_every_property
    )


class Quantity(ProseModel):
    """One value as written, its unit word, and the exact words it came from."""

    state: QuantityState = "missing"
    value: Finite | None = None
    unit: str | None = Field(default=None, max_length=32)
    quote: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _state_is_coherent(self) -> Quantity:
        if self.state == "given":
            if self.value is None:
                raise ValueError("a given quantity needs a value")
            if not self.quote.strip():
                raise ValueError("a given quantity needs its quoted words")
        elif self.state == "missing":
            if self.value is not None:
                raise ValueError("a missing quantity cannot carry a value")
        elif not self.quote.strip() and not self.note.strip():
            raise ValueError("an ambiguous quantity needs a quote or a question")
        return self


class FixtureProposal(ProseModel):
    """The structured output of the fixture-builder model. It is not a specification."""

    pin_radius: Quantity = Field(default_factory=Quantity)
    pin_orbit_radius: Quantity = Field(default_factory=Quantity)
    obstacle_radius: Quantity = Field(default_factory=Quantity)
    cylinder_height: Quantity = Field(default_factory=Quantity)
    obstacle_placement_radius: Quantity = Field(default_factory=Quantity)
    obstacle_placement_angle: Quantity = Field(default_factory=Quantity)
    placement_offset: Quantity = Field(default_factory=Quantity)
    minimum_clearance: Quantity = Field(default_factory=Quantity)
    unsupported: tuple[str, ...] = ()

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """The schema the model reads, with each quantity written out in place.

        A field with a default factory counts as optional for the tool-spec converter, which
        would turn every quantity into ``object | null``. A property that already carries its
        own ``properties`` is left as written, so the model sees all eight quantities as
        required objects. Python still fills an omitted one with a missing quantity.
        """
        schema: dict[str, Any] = super().model_json_schema(*args, **kwargs)
        definitions = schema.get("$defs", {})
        for name, prop in schema["properties"].items():
            reference = prop.get("$ref", "")
            target = definitions.get(reference.rsplit("/", 1)[-1])
            if target is not None:
                schema["properties"][name] = dict(target)
        return schema


@dataclass(frozen=True)
class Question:
    field: str
    text: str


@dataclass(frozen=True)
class Questions:
    questions: tuple[Question, ...]


@dataclass(frozen=True)
class Refusal(Exception):
    code: str
    reasons: tuple[str, ...]

    def __str__(self) -> str:
        return f"{self.code}: " + "; ".join(self.reasons)


@dataclass(frozen=True)
class BuiltSpec:
    spec: models.MechanismSpec
    quotes: Mapping[str, str]
    raw: Mapping[str, Quantity]


@dataclass(frozen=True)
class MeasuredDimensions:
    pin_radius_mm: float
    pin_orbit_radius_mm: float
    obstacle_radius_mm: float
    cylinder_height_mm: float
    obstacle_placement_radius_mm: float
    obstacle_placement_angle_deg: float

    def document(self) -> dict[str, float]:
        return {
            "pin_radius_mm": self.pin_radius_mm,
            "pin_orbit_radius_mm": self.pin_orbit_radius_mm,
            "obstacle_radius_mm": self.obstacle_radius_mm,
            "cylinder_height_mm": self.cylinder_height_mm,
            "obstacle_placement_radius_mm": self.obstacle_placement_radius_mm,
            "obstacle_placement_angle_deg": self.obstacle_placement_angle_deg,
        }


@dataclass(frozen=True)
class DimensionCheck:
    field: str
    expected: float
    measured: float
    tolerance: float
    ok: bool


@dataclass(frozen=True)
class EchoRow:
    field: str
    spec_value: float
    unit: str
    quote: str
    measured_value: float | None


@dataclass(frozen=True)
class Echo:
    description: str
    spec: models.MechanismSpec
    measured: MeasuredDimensions
    rows: tuple[EchoRow, ...]
    hash: str


@dataclass(frozen=True)
class Confirmed:
    spec: models.MechanismSpec
    measured: MeasuredDimensions
    hash: str


class ProseBuildError(ValueError):
    """The solids could not be built or measured, so no dimension can be trusted."""


BuildFn = Callable[[models.MechanismSpec], tuple[Any, Any]]
ProposeFn = Callable[[str], FixtureProposal]

_FIELD_SPECS: tuple[tuple[str, str, Literal["length", "angle"], bool], ...] = (
    ("pin_radius", "pin radius", "length", True),
    ("pin_orbit_radius", "pin orbit radius", "length", False),
    ("obstacle_radius", "obstacle radius", "length", True),
    ("cylinder_height", "cylinder height", "length", False),
    ("obstacle_placement_radius", "obstacle placement radius", "length", False),
    ("obstacle_placement_angle", "obstacle placement angle", "angle", False),
    ("placement_offset", "placement offset", "length", False),
    ("minimum_clearance", "minimum clearance", "length", False),
)

_QUOTE_FIELDS = {
    "pin_radius_mm": "pin_radius",
    "pin_orbit_radius_mm": "pin_orbit_radius",
    "obstacle_radius_mm": "obstacle_radius",
    "cylinder_height_mm": "cylinder_height",
    "obstacle_placement_radius_mm": "obstacle_placement_radius",
    "obstacle_placement_angle_deg": "obstacle_placement_angle",
}


def _question_for(name: str, label: str, quantity: Quantity) -> Question:
    if quantity.note.strip():
        return Question(name, quantity.note.strip())
    if quantity.state == "ambiguous":
        return Question(name, f"{label}: is the stated size a radius or a diameter?")
    unit = "deg" if name.endswith("angle") else "mm"
    return Question(name, f"{label}: what value should be used, in {unit}?")


def _unsupported_reasons(description: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            label for label, pattern in _UNSUPPORTED_MECHANISMS if pattern.search(description)
        )
    )


def screen_description(description: object) -> None:
    """Refuse an empty, oversized, injected or unsupported description.

    Raises :class:`Refusal`. It returns ``None`` for a description the model may see.
    """
    if not isinstance(description, str):
        raise Refusal(
            "invalid_description",
            (f"description must be text, got {type(description).__name__}",),
        )
    if not description.strip():
        raise Refusal("invalid_description", ("description is empty",))
    if len(description.encode("utf-8")) > MAX_DESCRIPTION_BYTES:
        raise Refusal(
            "invalid_description",
            (f"description is over {MAX_DESCRIPTION_BYTES} bytes",),
        )
    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(description):
            raise Refusal("prompt_injection", (f"instruction-like text: {label}",))
    unsupported = _unsupported_reasons(description)
    if unsupported:
        raise Refusal("unsupported_mechanism", unsupported)


def _first_number(text: str) -> float | None:
    match = _NUMBER.search(text)
    return float(match.group(0)) if match else None


def _unit_follows_number(quote: str, unit: str, dimension: Literal["length", "angle"]) -> bool:
    """True when the word right after the quoted number is the claimed unit in some spelling.

    A substring test would accept ``m`` for ``2 mm`` and any unit that sits next to another number.
    """
    number = _NUMBER.search(quote)
    word = _UNIT_WORD.match(quote, number.end()) if number else None
    if word is None:
        return False
    spelled = word.group(1)
    if spelled.lower() == unit.strip().lower():
        return True  # an unsupported unit word is refused later, with its own code
    try:
        return canonical_unit(spelled, dimension) == canonical_unit(unit, dimension)
    except UnitError:
        return False


def _resolve_quantity(
    name: str,
    label: str,
    dimension: Literal["length", "angle"],
    *,
    radius_wording: bool,
    quantity: Quantity,
    description: str,
    questions: list[Question],
    refusals: list[Refusal],
) -> float | None:
    if quantity.state == "missing":
        questions.append(_question_for(name, label, quantity))
        return None
    if quantity.state == "ambiguous":
        questions.append(_question_for(name, label, quantity))
        return None
    quote = quantity.quote
    lowered = quote.lower()
    if radius_wording and "diameter" in lowered:
        questions.append(Question(name, f"{label}: is {quote!r} a radius or a diameter?"))
        return None
    if radius_wording and "radius" not in lowered:
        questions.append(Question(name, f"{label}: does {quote!r} give a radius or a diameter?"))
        return None
    if quote not in description:
        refusals.append(
            Refusal("ungrounded_value", (f"{label}: {quote!r} is not in the description",))
        )
        return None
    number = _first_number(quote)
    if (
        number is None
        or quantity.value is None
        or not math.isclose(number, quantity.value, rel_tol=1e-12, abs_tol=0.0)
    ):
        refusals.append(
            Refusal(
                "ungrounded_value",
                (f"{label}: the quoted words {quote!r} do not state {quantity.value}",),
            )
        )
        return None
    if quantity.unit is not None:
        if not _unit_follows_number(quote, quantity.unit, dimension):
            refusals.append(
                Refusal(
                    "ungrounded_value",
                    (
                        f"{label}: the quoted words {quote!r} do not give {quantity.unit!r} "
                        "right after the number",
                    ),
                )
            )
            return None
        try:
            return parse_quantity(quantity.value, dimension, unit=quantity.unit)
        except UnitError as exc:
            refusals.append(Refusal("unsupported_unit", (f"{label}: {exc}",)))
            return None
    try:
        return parse_quantity(quantity.value, dimension)
    except UnitError as exc:
        refusals.append(Refusal("unsupported_unit", (f"{label}: {exc}",)))
        return None


def build_spec(proposal: FixtureProposal, description: str) -> BuiltSpec | Questions | Refusal:
    """Resolve a proposal into the issue 7 spec, questions, or a plain refusal."""
    if not isinstance(proposal, FixtureProposal):
        return Refusal(
            "no_structured_output",
            (f"expected FixtureProposal, got {type(proposal).__name__}",),
        )
    if proposal.unsupported:
        return Refusal("unsupported_mechanism", tuple(proposal.unsupported))
    values: dict[str, float] = {}
    quotes: dict[str, str] = {}
    raw: dict[str, Quantity] = {}
    questions: list[Question] = []
    refusals: list[Refusal] = []
    for name, label, dimension, radius_wording in _FIELD_SPECS:
        quantity = getattr(proposal, name)
        raw[name] = quantity
        value = _resolve_quantity(
            name,
            label,
            dimension,
            radius_wording=radius_wording,
            quantity=quantity,
            description=description,
            questions=questions,
            refusals=refusals,
        )
        if value is not None:
            values[name] = value
            quotes[name] = quantity.quote
    if refusals:
        return refusals[0]
    if questions:
        return Questions(tuple(questions))
    document = models.fixture_document()
    document["project_id"] = PROSE_PROJECT_ID
    geometry = cast(dict[str, object], document["geometry"])
    geometry["parameters"] = {
        "pin_orbit_radius_mm": values["pin_orbit_radius"],
        "pin_radius_mm": values["pin_radius"],
        "obstacle_radius_mm": values["obstacle_radius"],
        "cylinder_height_mm": values["cylinder_height"],
        "obstacle_placement_radius_mm": values["obstacle_placement_radius"],
        "obstacle_placement_angle_deg": values["obstacle_placement_angle"],
    }
    document["geometry"] = geometry
    offset = abs(values["placement_offset"])
    uncertainties = cast(list[dict[str, object]], document["uncertainties"])
    requirements = cast(list[dict[str, object]], document["requirements"])
    document["uncertainties"] = [{**uncertainties[0], "bounds": [-offset, offset]}]
    document["requirements"] = [{**requirements[0], "minimum_mm": values["minimum_clearance"]}]
    try:
        spec = models.parse_spec_document(document)
        models.DesignRevision.from_spec(spec)
    except (models.SpecError, ValidationError, ValueError) as exc:
        return Refusal("invalid_spec", (str(exc),))
    return BuiltSpec(spec=spec, quotes=quotes, raw=raw)


def build_solids(spec: models.MechanismSpec) -> tuple[Any, Any]:
    """Build the pin and obstacle from ``spec`` at zero pin angle. Needs build123d."""
    from build123d import Location, Plane, Solid, Vector

    p = spec.geometry.parameters
    pin = Solid.make_cylinder(p.pin_radius_mm, p.cylinder_height_mm, Plane.XY).moved(
        Location(Vector(p.pin_orbit_radius_mm, 0.0, 0.0))
    )
    angle = math.radians(p.obstacle_placement_angle_deg)
    obstacle = Solid.make_cylinder(p.obstacle_radius_mm, p.cylinder_height_mm, Plane.XY).moved(
        Location(
            Vector(
                p.obstacle_placement_radius_mm * math.cos(angle),
                p.obstacle_placement_radius_mm * math.sin(angle),
                0.0,
            )
        )
    )
    return pin, obstacle


def _solid_dimensions(solid: Any, label: str) -> tuple[float, float, float, float]:
    try:
        valid = bool(solid.is_valid)
    except Exception as exc:  # native validity can raise
        raise ProseBuildError(f"{label}: validity check failed: {type(exc).__name__}") from exc
    if not valid:
        raise ProseBuildError(f"{label}: solid is not valid")
    try:
        box = solid.bounding_box()
        centre = solid.center()
        width = float(box.size.X)
        height = float(box.size.Z)
        x = float(centre.X)
        y = float(centre.Y)
    except Exception as exc:
        raise ProseBuildError(f"{label}: measurement failed: {type(exc).__name__}") from exc
    values = (width, height, x, y)
    if not all(math.isfinite(value) for value in values):
        raise ProseBuildError(f"{label}: non-finite measurement {values}")
    if width <= 0 or height <= 0:
        raise ProseBuildError(f"{label}: non-positive width or height {values}")
    return width, height, x, y


def measure_solids(pin: Any, obstacle: Any) -> MeasuredDimensions:
    """Read the six dimensions from the two solids, never from the spec."""
    pin_width, pin_height, pin_x, pin_y = _solid_dimensions(pin, "pin")
    obstacle_width, obstacle_height, obstacle_x, obstacle_y = _solid_dimensions(
        obstacle, "obstacle"
    )
    return MeasuredDimensions(
        pin_radius_mm=pin_width / 2.0,
        pin_orbit_radius_mm=math.hypot(pin_x, pin_y),
        obstacle_radius_mm=obstacle_width / 2.0,
        cylinder_height_mm=(pin_height + obstacle_height) / 2.0,
        obstacle_placement_radius_mm=math.hypot(obstacle_x, obstacle_y),
        obstacle_placement_angle_deg=math.degrees(math.atan2(obstacle_y, obstacle_x)) % 360.0,
    )


def measure_spec(
    spec: models.MechanismSpec, *, builder: BuildFn | None = None
) -> MeasuredDimensions:
    """Build ``spec`` and measure it. ``builder`` is a test seam."""
    pin, obstacle = (builder or build_solids)(spec)
    return measure_solids(pin, obstacle)


def check_measured(
    spec: models.MechanismSpec, measured: MeasuredDimensions
) -> tuple[DimensionCheck, ...]:
    """Compare the measured dimensions with the spec at the frozen 1e-6 tolerance."""
    p = spec.geometry.parameters
    expected = {
        "pin_radius_mm": (p.pin_radius_mm, MEASUREMENT_TOLERANCE_MM),
        "pin_orbit_radius_mm": (p.pin_orbit_radius_mm, MEASUREMENT_TOLERANCE_MM),
        "obstacle_radius_mm": (p.obstacle_radius_mm, MEASUREMENT_TOLERANCE_MM),
        "cylinder_height_mm": (p.cylinder_height_mm, MEASUREMENT_TOLERANCE_MM),
        "obstacle_placement_radius_mm": (
            p.obstacle_placement_radius_mm,
            MEASUREMENT_TOLERANCE_MM,
        ),
        "obstacle_placement_angle_deg": (
            p.obstacle_placement_angle_deg,
            MEASUREMENT_TOLERANCE_DEG,
        ),
    }
    observed = measured.document()
    checks: list[DimensionCheck] = []
    for field, (want, tolerance) in expected.items():
        got = observed[field]
        difference = abs(got - want)
        if field.endswith("_deg"):
            difference = abs((got - want + 180.0) % 360.0 - 180.0)
        checks.append(
            DimensionCheck(
                field=field,
                expected=want,
                measured=got,
                tolerance=tolerance,
                ok=difference <= tolerance + 1e-12,
            )
        )
    return tuple(checks)


def echo_hash(description: str, spec: models.MechanismSpec, measured: MeasuredDimensions) -> str:
    """The short hash over the description, the validated spec and the measured dimensions."""
    payload = {
        "description": description,
        "spec": spec,
        "measured": measured.document(),
    }
    return hashing.canonical_sha256(payload)[:ECHO_HASH_CHARS]


def build_echo(
    description: str,
    spec: models.MechanismSpec,
    quotes: Mapping[str, str],
    measured: MeasuredDimensions,
) -> Echo | Refusal:
    """The echo rows and hash, or a refusal when a built dimension is outside tolerance."""
    checks = check_measured(spec, measured)
    bad = [check for check in checks if not check.ok]
    if bad:
        return Refusal(
            "built_value_mismatch",
            tuple(
                f"{check.field}: spec {check.expected} measured {check.measured} "
                f"(tolerance {check.tolerance})"
                for check in bad
            ),
        )
    p = spec.geometry.parameters
    geometry_rows = (
        ("pin_radius_mm", p.pin_radius_mm, "mm", measured.pin_radius_mm),
        ("pin_orbit_radius_mm", p.pin_orbit_radius_mm, "mm", measured.pin_orbit_radius_mm),
        ("obstacle_radius_mm", p.obstacle_radius_mm, "mm", measured.obstacle_radius_mm),
        ("cylinder_height_mm", p.cylinder_height_mm, "mm", measured.cylinder_height_mm),
        (
            "obstacle_placement_radius_mm",
            p.obstacle_placement_radius_mm,
            "mm",
            measured.obstacle_placement_radius_mm,
        ),
        (
            "obstacle_placement_angle_deg",
            p.obstacle_placement_angle_deg,
            "deg",
            measured.obstacle_placement_angle_deg,
        ),
    )
    rows = [
        EchoRow(
            field=field,
            spec_value=value,
            unit=unit,
            quote=quotes.get(_QUOTE_FIELDS[field], ""),
            measured_value=measured_value,
        )
        for field, value, unit, measured_value in geometry_rows
    ]
    rows.append(
        EchoRow(
            field="placement_offset_mm",
            spec_value=spec.uncertainties[0].bounds[1],
            unit="mm",
            quote=quotes.get("placement_offset", ""),
            measured_value=None,
        )
    )
    rows.append(
        EchoRow(
            field="minimum_clearance_mm",
            spec_value=spec.requirements[0].minimum_mm,
            unit="mm",
            quote=quotes.get("minimum_clearance", ""),
            measured_value=None,
        )
    )
    row_tuple = tuple(rows)
    return Echo(
        description=description,
        spec=spec,
        measured=measured,
        rows=row_tuple,
        hash=echo_hash(description, spec, measured),
    )


def _printable(text: object) -> str:
    return "".join(char if 0x20 <= ord(char) < 0x7F else "?" for char in str(text))


def printable(text: object) -> str:
    """``text`` as printable ASCII: anything else, a newline included, becomes ``?``."""
    return _printable(text)


def echo_table_lines(echo: Echo) -> list[str]:
    """The field table, the confirmation hash and the not-run line, shared by both echoes."""
    lines = [f"{'field':30} {'spec':>12} {'measured':>12}  quoted phrase"]
    for row in echo.rows:
        measured = "-" if row.measured_value is None else f"{row.measured_value:.9g}"
        lines.append(
            f"{row.field:30} {row.spec_value:12.9g} {measured:>12}  {_printable(row.quote)!r}"
        )
    lines.append(f"confirmation_sha256: {echo.hash}")
    lines.append("clearance verification: not run")
    return lines


def format_echo(echo: Echo) -> str:
    """The terminal echo. It states that no clearance verification ran."""
    lines = [
        "ToleranceArena fixture from prose: rotating_pin_v1",
        f"description: {_printable(echo.description)}",
        *echo_table_lines(echo),
    ]
    return "\n".join(lines)


def confirm(
    description: str,
    spec: models.MechanismSpec,
    supplied_hash: object,
    *,
    builder: BuildFn | None = None,
) -> Confirmed | Refusal:
    """Re-measure and accept only the hash of this description, spec and measurement."""
    if not isinstance(supplied_hash, str) or not supplied_hash.strip():
        return Refusal("confirmation_mismatch", ("a confirmation hash is required",))
    try:
        measured = measure_spec(spec, builder=builder)
    except ProseBuildError as exc:
        return Refusal("build_failed", (str(exc),))
    checks = check_measured(spec, measured)
    bad = [check for check in checks if not check.ok]
    if bad:
        return Refusal(
            "built_value_mismatch",
            tuple(
                f"{check.field}: spec {check.expected} measured {check.measured}" for check in bad
            ),
        )
    expected = echo_hash(description, spec, measured)
    supplied = supplied_hash.strip().lower()
    if not hmac.compare_digest(expected, supplied):
        return Refusal(
            "confirmation_mismatch",
            ("the confirmation hash does not match this description and spec",),
        )
    return Confirmed(spec=spec, measured=measured, hash=expected)


def propose_from_description(
    description: str, *, propose: ProposeFn | None = None
) -> FixtureProposal:
    """The proposal for ``description`` from ``propose`` or the one-request runtime."""
    if propose is not None:
        return propose(description)
    from tolerance_arena.agents.fixture_builder import propose_fixture

    return propose_fixture(description)


def fixture_echo(
    description: str,
    *,
    propose: ProposeFn | None = None,
    builder: BuildFn | None = None,
) -> Echo | Questions | Refusal:
    """Screen, propose, build, measure and echo. No clearance verification runs here."""
    try:
        screen_description(description)
    except Refusal as refusal:
        return refusal
    try:
        proposal = propose_from_description(description, propose=propose)
    except Exception as exc:  # the runtime reports typed failures; keep the CLI fail-closed
        code = getattr(exc, "code", "no_structured_output")
        return Refusal(str(code), (f"{type(exc).__name__}: {exc}",))
    built = build_spec(proposal, description)
    if not isinstance(built, BuiltSpec):
        return built
    try:
        measured = measure_spec(built.spec, builder=builder)
    except ProseBuildError as exc:
        return Refusal("build_failed", (str(exc),))
    return build_echo(description, built.spec, built.quotes, measured)
