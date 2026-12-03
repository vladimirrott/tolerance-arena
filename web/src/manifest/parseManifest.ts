export type Mat4 = readonly [
  readonly [number, number, number, number],
  readonly [number, number, number, number],
  readonly [number, number, number, number],
  readonly [number, number, number, number],
];

export interface ViewFrame {
  unit: "m";
  upAxis: "+Y";
  handedness: "right";
}

export interface Piece {
  name: string;
  fileName: string;
  sha256: string;
  unit: "mm";
  cadToView: Mat4;
}

export interface Pose {
  fixture: string;
  angleDeg: number;
  offsetMm: number;
}

export type Vec3 = readonly [number, number, number];
export type Range = readonly [number, number];

export interface AssemblyJoint {
  id: string;
  type: "revolute" | "prismatic";
  q: number;
  unit: "deg" | "mm";
  range: Range;
  fixedPart: string;
  movingPart: string;
  axis: Vec3;
  originMm: Vec3;
}

export interface AssemblyDeviation {
  id: string;
  part: string;
  deltaMm: number;
  rangeMm: Range;
  direction: Vec3;
}

export interface AssemblyRequirement {
  id: string;
  type: "minimum_clearance";
  parts: readonly [string, string];
  minimumMm: number;
}

export interface AssemblyMeasurement {
  distanceMm: number;
  overlap: boolean;
  /** CAD-frame millimetres in the world frame of the placed assembly; null when the parts overlap. */
  witnessPointsMm: { first: Vec3; second: Vec3 } | null;
}

/** The pose block written by `arena assembly export-meshes`. */
export interface AssemblyPose {
  assemblyId: string;
  source: string;
  joint: AssemblyJoint;
  deviation: AssemblyDeviation;
  requirement: AssemblyRequirement;
  measurement: AssemblyMeasurement;
}

export interface Tessellation {
  linearToleranceMm: number;
  angularDeflectionRad: number;
}

export interface Manifest {
  schemaVersion: string;
  obstacleRadiusMm?: number;
  unit: "mm";
  viewFrame: ViewFrame;
  cadToView: Mat4;
  pieces: Piece[];
  tessellation?: Tessellation;
  pose?: Pose;
  assembly?: AssemblyPose;
}

export type ManifestErrorCode =
  | "invalid_manifest"
  | "unknown_unit"
  | "invalid_matrix"
  | "invalid_sha256"
  | "missing_piece"
  | "duplicate_piece"
  | "invalid_piece"
  | "invalid_assembly_pose";

export class ManifestError extends Error {
  readonly code: ManifestErrorCode;
  readonly detail: string;

  constructor(code: ManifestErrorCode, detail: string) {
    super(`${code}: ${detail}`);
    this.name = "ManifestError";
    this.code = code;
    this.detail = detail;
  }
}

export const REQUIRED_PIECES = ["pin", "obstacle"] as const;

const SHA256 = /^[0-9a-fA-F]{64}$/;
const FILE_NAME = /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/;

function fail(code: ManifestErrorCode, detail: string): never {
  throw new ManifestError(code, detail);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function readMatrix(value: unknown, where: string): Mat4 {
  if (!Array.isArray(value) || value.length !== 4) {
    fail("invalid_matrix", `${where} must be a 4 by 4 matrix`);
  }
  const rows = value.map((row, rowIndex) => {
    if (!Array.isArray(row) || row.length !== 4) {
      fail("invalid_matrix", `${where} row ${rowIndex} must have four entries`);
    }
    return row.map((entry, columnIndex) => {
      if (typeof entry !== "number" || !Number.isFinite(entry)) {
        fail(
          "invalid_matrix",
          `${where} entry [${rowIndex}][${columnIndex}] is not a finite number`,
        );
      }
      return entry;
    });
  });
  return rows as unknown as Mat4;
}

function readPiece(value: unknown, index: number, manifestMatrix: Mat4): Piece {
  if (!isRecord(value)) {
    fail("invalid_piece", `pieces[${index}] is not an object`);
  }
  const name = value.name;
  if (typeof name !== "string" || name.length === 0) {
    fail("invalid_piece", `pieces[${index}] has no name`);
  }
  const fileName = value.file_name;
  if (
    typeof fileName !== "string" ||
    !FILE_NAME.test(fileName) ||
    fileName.includes("..")
  ) {
    fail("invalid_piece", `${name}: file_name must be one plain file name`);
  }
  const sha256 = value.sha256;
  if (typeof sha256 !== "string" || !SHA256.test(sha256)) {
    fail("invalid_sha256", `${name}: sha256 must be 64 hexadecimal characters`);
  }
  if (value.unit !== "mm") {
    fail("unknown_unit", `${name}: piece unit must be mm`);
  }
  const cadToView =
    value.cad_to_view === undefined
      ? manifestMatrix
      : readMatrix(value.cad_to_view, `${name}.cad_to_view`);
  return { name, fileName, sha256, unit: "mm", cadToView };
}

function readPose(value: unknown): Pose | undefined {
  if (value === undefined) return undefined;
  if (!isRecord(value)) fail("invalid_manifest", "pose must be an object");
  const { fixture, angle_deg: angleDeg, offset_mm: offsetMm } = value;
  if (
    typeof fixture !== "string" ||
    typeof angleDeg !== "number" ||
    !Number.isFinite(angleDeg) ||
    typeof offsetMm !== "number" ||
    !Number.isFinite(offsetMm)
  ) {
    fail("invalid_manifest", "pose needs a fixture and finite angle_deg and offset_mm");
  }
  return { fixture, angleDeg, offsetMm };
}

/** A witness distance may differ from the distance by this much (mm) before the pose is refused. */
const WITNESS_TOLERANCE_MM = 1e-6;

function invalidPose(detail: string): never {
  return fail("invalid_assembly_pose", detail);
}

function text(value: unknown, where: string): string {
  if (typeof value !== "string" || value.length === 0) {
    invalidPose(`${where} must be non-empty text`);
  }
  return value;
}

function finite(value: unknown, where: string): number {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    invalidPose(`${where} must be a finite number`);
  }
  return value;
}

function vector(value: unknown, where: string): Vec3 {
  if (!Array.isArray(value) || value.length !== 3) {
    invalidPose(`${where} must be three numbers`);
  }
  return [
    finite(value[0], `${where}[0]`),
    finite(value[1], `${where}[1]`),
    finite(value[2], `${where}[2]`),
  ];
}

function range(value: unknown, where: string): Range {
  if (!Array.isArray(value) || value.length !== 2) {
    invalidPose(`${where} must be a lower and an upper bound`);
  }
  const low = finite(value[0], `${where}[0]`);
  const high = finite(value[1], `${where}[1]`);
  if (low > high) invalidPose(`${where} is reversed: ${low} > ${high}`);
  return [low, high];
}

function section(value: unknown, where: string): Record<string, unknown> {
  if (!isRecord(value)) invalidPose(`${where} must be an object`);
  return value;
}

function within(value: number, bounds: Range, where: string): number {
  if (value < bounds[0] || value > bounds[1]) {
    invalidPose(`${where} ${value} lies outside its range [${bounds[0]}, ${bounds[1]}]`);
  }
  return value;
}

function readJoint(value: unknown): AssemblyJoint {
  const joint = section(value, "joint");
  const type = joint.type;
  if (type !== "revolute" && type !== "prismatic") {
    invalidPose("joint.type must be revolute or prismatic");
  }
  const unit = type === "revolute" ? "deg" : "mm";
  if (joint.unit !== unit) invalidPose(`joint.unit must be ${unit} for a ${type} joint`);
  const bounds = range(joint.range, "joint.range");
  return {
    id: text(joint.id, "joint.id"),
    type,
    q: within(finite(joint.q, "joint.q"), bounds, "joint.q"),
    unit,
    range: bounds,
    fixedPart: text(joint.fixed_part, "joint.fixed_part"),
    movingPart: text(joint.moving_part, "joint.moving_part"),
    axis: vector(joint.axis, "joint.axis"),
    originMm: vector(joint.origin_mm, "joint.origin_mm"),
  };
}

function readDeviation(value: unknown): AssemblyDeviation {
  const deviation = section(value, "deviation");
  const bounds = range(deviation.range_mm, "deviation.range_mm");
  return {
    id: text(deviation.id, "deviation.id"),
    part: text(deviation.part, "deviation.part"),
    deltaMm: within(finite(deviation.delta_mm, "deviation.delta_mm"), bounds, "deviation.delta_mm"),
    rangeMm: bounds,
    direction: vector(deviation.direction, "deviation.direction"),
  };
}

function readRequirement(value: unknown): AssemblyRequirement {
  const requirement = section(value, "requirement");
  if (requirement.type !== "minimum_clearance") {
    invalidPose("requirement.type must be minimum_clearance");
  }
  const parts = requirement.parts;
  if (!Array.isArray(parts) || parts.length !== 2) {
    invalidPose("requirement.parts must name two parts");
  }
  const first = text(parts[0], "requirement.parts[0]");
  const second = text(parts[1], "requirement.parts[1]");
  if (first === second) invalidPose(`requirement.parts must be distinct, got ${first} twice`);
  const minimumMm = finite(requirement.minimum_mm, "requirement.minimum_mm");
  if (minimumMm <= 0) invalidPose("requirement.minimum_mm must be positive");
  return {
    id: text(requirement.id, "requirement.id"),
    type: "minimum_clearance",
    parts: [first, second],
    minimumMm,
  };
}

function readMeasurement(value: unknown): AssemblyMeasurement {
  const measurement = section(value, "measurement");
  const distanceMm = finite(measurement.distance_mm, "measurement.distance_mm");
  if (distanceMm < 0) invalidPose("measurement.distance_mm must not be negative");
  if (typeof measurement.overlap !== "boolean") {
    invalidPose("measurement.overlap must be true or false");
  }
  const overlap = measurement.overlap;
  const raw = measurement.witness_points_mm;
  if (overlap) {
    if (distanceMm !== 0) invalidPose("measurement.distance_mm must be 0 for an overlap");
    if (raw !== null) invalidPose("measurement.witness_points_mm must be null for an overlap");
    return { distanceMm, overlap, witnessPointsMm: null };
  }
  const points = section(raw, "measurement.witness_points_mm");
  const first = vector(points.first, "measurement.witness_points_mm.first");
  const second = vector(points.second, "measurement.witness_points_mm.second");
  const spanned = Math.hypot(first[0] - second[0], first[1] - second[1], first[2] - second[2]);
  if (Math.abs(spanned - distanceMm) > WITNESS_TOLERANCE_MM) {
    invalidPose(
      `measurement.witness_points_mm span ${spanned} mm but measurement.distance_mm is ${distanceMm}`,
    );
  }
  return { distanceMm, overlap, witnessPointsMm: { first, second } };
}

function readAssemblyPose(value: Record<string, unknown>): AssemblyPose {
  return {
    assemblyId: text(value.assembly_id, "assembly_id"),
    source: text(value.source, "source"),
    joint: readJoint(value.joint),
    deviation: readDeviation(value.deviation),
    requirement: readRequirement(value.requirement),
    measurement: readMeasurement(value.measurement),
  };
}

/** The part ids that an assembly pose names; each one must be a piece of the manifest. */
function namedParts(assembly: AssemblyPose): string[] {
  const { joint, deviation, requirement } = assembly;
  return [
    ...new Set([
      ...requirement.parts,
      joint.movingPart,
      joint.fixedPart,
      deviation.part,
    ]),
  ];
}

/**
 * Parse the manifest written by `arena export-meshes` or by
 * `arena assembly export-meshes`.
 *
 * The parser is the one typed boundary between the static JSON file and the
 * viewer. It refuses a missing required piece, a malformed SHA-256, a
 * non-finite matrix entry and an unknown unit with a named `ManifestError`.
 */
export function parseManifest(value: unknown): Manifest {
  if (!isRecord(value)) {
    fail("invalid_manifest", "the manifest must be a JSON object");
  }
  if (value.unit !== "mm") {
    fail("unknown_unit", "the manifest unit must be mm");
  }

  let viewFrame: ViewFrame = { unit: "m", upAxis: "+Y", handedness: "right" };
  if (value.view_frame !== undefined) {
    if (!isRecord(value.view_frame)) {
      fail("invalid_manifest", "view_frame must be an object");
    }
    if (value.view_frame.unit !== "m") {
      fail("unknown_unit", "the view frame unit must be m");
    }
    viewFrame = { unit: "m", upAxis: "+Y", handedness: "right" };
  }

  const cadToView = readMatrix(value.cad_to_view, "cad_to_view");
  if (!Array.isArray(value.pieces)) {
    fail("invalid_manifest", "pieces must be an array");
  }

  const pieces: Piece[] = [];
  const seen = new Set<string>();
  value.pieces.forEach((entry, index) => {
    const piece = readPiece(entry, index, cadToView);
    if (seen.has(piece.name)) {
      fail("duplicate_piece", `${piece.name}: piece names must be unique`);
    }
    seen.add(piece.name);
    pieces.push(piece);
  });

  const poseValue = value.pose;
  const assembly =
    isRecord(poseValue) && poseValue.kind === "assembly"
      ? readAssemblyPose(poseValue)
      : undefined;
  const required = assembly ? namedParts(assembly) : REQUIRED_PIECES;
  for (const name of required) {
    if (!seen.has(name)) {
      fail("missing_piece", `the manifest has no ${name} piece`);
    }
  }

  const manifest: Manifest = {
    schemaVersion: typeof value.schema_version === "string" ? value.schema_version : "1",
    unit: "mm",
    viewFrame,
    cadToView,
    pieces,
  };
  if (value.obstacle_radius_mm !== undefined) {
    const radius = value.obstacle_radius_mm;
    if (typeof radius !== "number" || !Number.isFinite(radius) || radius <= 0) {
      fail("invalid_manifest", "obstacle_radius_mm must be a positive finite number");
    }
    manifest.obstacleRadiusMm = radius;
  }
  const tessellation = value.tessellation;
  if (isRecord(tessellation)) {
    const linear = tessellation.linear_tolerance_mm;
    const angular = tessellation.angular_deflection_rad;
    if (
      typeof linear === "number" &&
      Number.isFinite(linear) &&
      typeof angular === "number" &&
      Number.isFinite(angular)
    ) {
      manifest.tessellation = {
        linearToleranceMm: linear,
        angularDeflectionRad: angular,
      };
    }
  }
  if (assembly) {
    manifest.assembly = assembly;
  } else {
    const pose = readPose(poseValue);
    if (pose) manifest.pose = pose;
  }
  return manifest;
}
