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

export interface Tessellation {
  linearToleranceMm: number;
  angularDeflectionRad: number;
}

export interface Manifest {
  schemaVersion: string;
  unit: "mm";
  viewFrame: ViewFrame;
  cadToView: Mat4;
  pieces: Piece[];
  tessellation?: Tessellation;
  pose?: Pose;
}

export type ManifestErrorCode =
  | "invalid_manifest"
  | "unknown_unit"
  | "invalid_matrix"
  | "invalid_sha256"
  | "missing_piece"
  | "duplicate_piece"
  | "invalid_piece";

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

/**
 * Parse the manifest written by `arena export-meshes`.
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

  for (const required of REQUIRED_PIECES) {
    if (!seen.has(required)) {
      fail("missing_piece", `the manifest has no ${required} piece`);
    }
  }

  const manifest: Manifest = {
    schemaVersion: typeof value.schema_version === "string" ? value.schema_version : "1",
    unit: "mm",
    viewFrame,
    cadToView,
    pieces,
  };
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
  const pose = readPose(value.pose);
  if (pose) manifest.pose = pose;
  return manifest;
}