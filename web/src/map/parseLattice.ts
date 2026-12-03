import type { Mat4 } from "../manifest/parseManifest";

export type Verdict = "satisfied" | "violated" | "indeterminate";
const VERDICTS: readonly Verdict[] = ["satisfied", "violated", "indeterminate"];

export interface Axis {
  bounds: readonly [number, number];
  step: number;
  values: readonly number[];
}

export interface LatticeCell {
  angleDeg: number;
  offsetMm: number;
  verdict: Verdict;
  gapMm: number | null;
  reasonCodes: readonly string[];
  resultId: string;
  witnessPointsViewM: readonly [number, number, number][] | null;
  pinTransform: Mat4 | null;
}

export interface Lattice {
  schemaVersion: string;
  fixture: string;
  checkedPair: readonly string[];
  scopeStatement: string;
  axes: { angleDeg: Axis; offsetMm: Axis };
  requirement: { minimumClearanceMm: number; text: string };
  cells: readonly LatticeCell[];
}

export type LatticeErrorCode =
  | "invalid_lattice"
  | "invalid_axis"
  | "cell_count_mismatch"
  | "invalid_cell"
  | "unknown_verdict"
  | "invalid_result_id";

export class LatticeError extends Error {
  readonly code: LatticeErrorCode;
  readonly detail: string;

  constructor(code: LatticeErrorCode, detail: string) {
    super(`${code}: ${detail}`);
    this.name = "LatticeError";
    this.code = code;
    this.detail = detail;
  }
}

function fail(code: LatticeErrorCode, detail: string): never {
  throw new LatticeError(code, detail);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function finiteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function readAxis(value: unknown, label: string): Axis {
  if (!isRecord(value)) fail("invalid_axis", `${label} must be an object`);
  const { bounds, step, values, count } = value;
  if (
    !Array.isArray(bounds) ||
    bounds.length !== 2 ||
    !bounds.every(finiteNumber) ||
    !finiteNumber(step) ||
    step <= 0 ||
    !Array.isArray(values) ||
    values.length === 0 ||
    !values.every(finiteNumber) ||
    typeof count !== "number" ||
    count !== values.length
  ) {
    fail("invalid_axis", `${label} must carry finite bounds, a positive step, and values matching count`);
  }
  return { bounds: [bounds[0] as number, bounds[1] as number], step, values: values as number[] };
}

function readMatrix(value: unknown, label: string): Mat4 {
  if (!Array.isArray(value) || value.length !== 4) {
    fail("invalid_cell", `${label} must be a 4 by 4 matrix`);
  }
  const rows = value.map((row) => {
    if (!Array.isArray(row) || row.length !== 4 || !row.every(finiteNumber)) {
      fail("invalid_cell", `${label} row must have four finite entries`);
    }
    return row as number[];
  });
  return rows as unknown as Mat4;
}

function readWitnessPoints(value: unknown, label: string): readonly [number, number, number][] | null {
  if (value === null) return null;
  if (!Array.isArray(value)) fail("invalid_cell", `${label} must be an array or null`);
  return value.map((point) => {
    if (!Array.isArray(point) || point.length !== 3 || !point.every(finiteNumber)) {
      fail("invalid_cell", `${label} entry must hold three finite numbers`);
    }
    return point as [number, number, number];
  });
}

function readCell(value: unknown, index: number): LatticeCell {
  if (!isRecord(value)) fail("invalid_cell", `cells[${index}] is not an object`);
  const angleDeg = value.angle_deg;
  const offsetMm = value.offset_mm;
  if (!finiteNumber(angleDeg) || !finiteNumber(offsetMm)) {
    fail("invalid_cell", `cells[${index}] needs a finite angle_deg and offset_mm`);
  }
  const verdict = value.requirement_verdict;
  if (typeof verdict !== "string" || !VERDICTS.includes(verdict as Verdict)) {
    fail("unknown_verdict", `cells[${index}]: unknown requirement_verdict ${String(verdict)}`);
  }
  const gapRaw = value.minimum_distance_mm;
  if (gapRaw !== null && !finiteNumber(gapRaw)) {
    fail("invalid_cell", `cells[${index}]: minimum_distance_mm must be a finite number or null`);
  }
  const resultId = value.result_id;
  if (typeof resultId !== "string" || resultId.length === 0) {
    fail("invalid_result_id", `cells[${index}]: result_id must be a non-empty string`);
  }
  const reasonCodes = value.reason_codes;
  if (!Array.isArray(reasonCodes) || !reasonCodes.every((entry) => typeof entry === "string")) {
    fail("invalid_cell", `cells[${index}]: reason_codes must be an array of strings`);
  }
  const witnessPointsViewM = readWitnessPoints(
    value.witness_points_view_m,
    `cells[${index}].witness_points_view_m`,
  );
  const pinTransformRaw = value.pin_transform;
  const pinTransform =
    pinTransformRaw === null ? null : readMatrix(pinTransformRaw, `cells[${index}].pin_transform`);
  return {
    angleDeg,
    offsetMm,
    verdict: verdict as Verdict,
    gapMm: gapRaw === null ? null : (gapRaw as number),
    reasonCodes: reasonCodes as string[],
    resultId,
    witnessPointsViewM,
    pinTransform,
  };
}

/**
 * Parse the lattice JSON written by `arena export-lattice`.
 *
 * This is the one typed boundary between the stored lattice file and the gap map. It refuses a
 * missing or malformed axis, a cell count that disagrees with the declared axes, a non-finite
 * cell value, an unknown verdict string and a malformed result ID with a named `LatticeError`.
 */
export function parseLattice(value: unknown): Lattice {
  if (!isRecord(value)) fail("invalid_lattice", "the lattice must be a JSON object");
  const schemaVersion = typeof value.schema_version === "string" ? value.schema_version : "1";
  const fixture = value.fixture;
  if (typeof fixture !== "string" || fixture.length === 0) {
    fail("invalid_lattice", "fixture must be a non-empty string");
  }
  const checkedPair = value.checked_pair;
  if (!Array.isArray(checkedPair) || !checkedPair.every((entry) => typeof entry === "string")) {
    fail("invalid_lattice", "checked_pair must be an array of strings");
  }
  const scopeStatement = value.scope_statement;
  if (typeof scopeStatement !== "string" || scopeStatement.length === 0) {
    fail("invalid_lattice", "scope_statement must be a non-empty string");
  }
  const axesValue = value.axes;
  if (!isRecord(axesValue)) fail("invalid_axis", "axes must be an object");
  const angleAxis = readAxis(axesValue.angle_deg, "axes.angle_deg");
  const offsetAxis = readAxis(axesValue.offset_mm, "axes.offset_mm");
  const requirementValue = value.requirement;
  if (!isRecord(requirementValue)) fail("invalid_lattice", "requirement must be an object");
  const minimumClearanceMm = requirementValue.minimum_clearance_mm;
  if (!finiteNumber(minimumClearanceMm)) {
    fail("invalid_lattice", "requirement.minimum_clearance_mm must be a finite number");
  }
  const requirementText = requirementValue.text;
  if (typeof requirementText !== "string" || requirementText.length === 0) {
    fail("invalid_lattice", "requirement.text must be a non-empty string");
  }
  const cellsValue = value.cells;
  if (!Array.isArray(cellsValue)) fail("invalid_lattice", "cells must be an array");
  const expectedCount = angleAxis.values.length * offsetAxis.values.length;
  if (cellsValue.length !== expectedCount) {
    fail(
      "cell_count_mismatch",
      `cells has ${cellsValue.length} entries, the declared axes need ${expectedCount}`,
    );
  }
  const cells = cellsValue.map((entry, index) => readCell(entry, index));
  return {
    schemaVersion,
    fixture,
    checkedPair: checkedPair as string[],
    scopeStatement,
    axes: { angleDeg: angleAxis, offsetMm: offsetAxis },
    requirement: { minimumClearanceMm, text: requirementText },
    cells,
  };
}
