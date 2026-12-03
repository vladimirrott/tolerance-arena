// @vitest-environment node
import { describe, expect, it } from "vitest";
import {
  ManifestError,
  parseManifest,
  type Manifest,
} from "../src/manifest/parseManifest";

const MATRIX = [
  [0.001, 0, 0, 0],
  [0, 0, 0.001, 0],
  [0, -0.001, 0, 0],
  [0, 0, 0, 1],
];

function piece(name: string, overrides: Record<string, unknown> = {}) {
  return {
    name,
    file_name: `${name}.glb`,
    sha256: "a".repeat(64),
    unit: "mm",
    cad_to_view: MATRIX,
    ...overrides,
  };
}

function manifest(overrides: Record<string, unknown> = {}) {
  return {
    schema_version: "1",
    unit: "mm",
    view_frame: { unit: "m", up_axis: "+Y", handedness: "right" },
    cad_to_view: MATRIX,
    pieces: [piece("pin"), piece("obstacle")],
    pose: { fixture: "rotating_pin_v1", angle_deg: 0, offset_mm: 0 },
    ...overrides,
  };
}

function expectCode(value: unknown, code: string) {
  try {
    parseManifest(value);
  } catch (error) {
    expect(error).toBeInstanceOf(ManifestError);
    expect((error as ManifestError).code).toBe(code);
    return;
  }
  throw new Error(`expected parseManifest to refuse with ${code}`);
}

describe("parseManifest", () => {
  it("parses one valid manifest into typed pieces and one matrix", () => {
    const parsed: Manifest = parseManifest(manifest());
    expect(parsed.unit).toBe("mm");
    expect(parsed.viewFrame).toEqual({ unit: "m", upAxis: "+Y", handedness: "right" });
    expect(parsed.cadToView).toEqual(MATRIX);
    expect(parsed.pieces.map((item) => item.name)).toEqual(["pin", "obstacle"]);
    expect(parsed.pieces[0]).toMatchObject({
      fileName: "pin.glb",
      sha256: "a".repeat(64),
      unit: "mm",
    });
    expect(parsed.pose).toEqual({ fixture: "rotating_pin_v1", angleDeg: 0, offsetMm: 0 });
  });

  it("refuses a manifest that is missing a required piece", () => {
    expectCode(manifest({ pieces: [piece("pin")] }), "missing_piece");
  });

  it("refuses a piece without a file name", () => {
    expectCode(
      manifest({ pieces: [piece("pin", { file_name: undefined }), piece("obstacle")] }),
      "invalid_piece",
    );
  });

  it("refuses a piece file name that leaves the pose directory", () => {
    expectCode(
      manifest({ pieces: [piece("pin", { file_name: "../pin.glb" }), piece("obstacle")] }),
      "invalid_piece",
    );
  });

  it("refuses a duplicate piece", () => {
    expectCode(manifest({ pieces: [piece("pin"), piece("pin")] }), "duplicate_piece");
  });

  it("refuses a short SHA-256", () => {
    expectCode(
      manifest({ pieces: [piece("pin", { sha256: "abc" }), piece("obstacle")] }),
      "invalid_sha256",
    );
  });

  it("refuses a SHA-256 with a non-hexadecimal character", () => {
    expectCode(
      manifest({ pieces: [piece("pin", { sha256: `${"a".repeat(63)}g` }), piece("obstacle")] }),
      "invalid_sha256",
    );
  });

  it("refuses an unknown top-level unit", () => {
    expectCode(manifest({ unit: "cm" }), "unknown_unit");
  });

  it("refuses an unknown piece unit", () => {
    expectCode(
      manifest({ pieces: [piece("pin", { unit: "m" }), piece("obstacle")] }),
      "unknown_unit",
    );
  });

  it("refuses an unknown view unit", () => {
    expectCode(
      manifest({ view_frame: { unit: "mm", up_axis: "+Y", handedness: "right" } }),
      "unknown_unit",
    );
  });

  it("refuses a NaN matrix entry", () => {
    const bad = MATRIX.map((row) => [...row]);
    bad[1][2] = Number.NaN;
    expectCode(manifest({ cad_to_view: bad }), "invalid_matrix");
  });

  it("refuses an infinite matrix entry", () => {
    const bad = MATRIX.map((row) => [...row]);
    bad[0][0] = Number.POSITIVE_INFINITY;
    expectCode(manifest({ cad_to_view: bad }), "invalid_matrix");
  });

  it("refuses a string matrix entry", () => {
    const bad: unknown[][] = MATRIX.map((row) => [...row]);
    bad[2][1] = "-0.001";
    expectCode(manifest({ cad_to_view: bad }), "invalid_matrix");
  });

  it("refuses a matrix with the wrong shape", () => {
    expectCode(manifest({ cad_to_view: [[1, 0, 0], [0, 1, 0]] }), "invalid_matrix");
  });

  it("refuses a piece matrix with a non-finite entry", () => {
    const bad = MATRIX.map((row) => [...row]);
    bad[3][3] = Number.NaN;
    expectCode(
      manifest({ pieces: [piece("pin", { cad_to_view: bad }), piece("obstacle")] }),
      "invalid_matrix",
    );
  });

  it("refuses a non-object manifest", () => {
    expectCode(null, "invalid_manifest");
    expectCode([], "invalid_manifest");
    expectCode("manifest", "invalid_manifest");
  });
});
describe("obstacle radius", () => {
  it("reads the realized radius in millimetres", () => {
    expect(parseManifest(manifest({ obstacle_radius_mm: 46.25 }))).toMatchObject({ obstacleRadiusMm: 46.25 });
  });

  it.each([0, -1, NaN, Infinity, "46", null])("refuses an invalid radius %s", (radius) => {
    expectCode(manifest({ obstacle_radius_mm: radius }), "invalid_manifest");
  });
});
