// @vitest-environment node
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ManifestError, parseManifest } from "../src/manifest/parseManifest";

const DATA_DIR = path.resolve(__dirname, "../public/data");

const MATRIX = [
  [0.001, 0, 0, 0],
  [0, 0, 0.001, 0],
  [0, -0.001, 0, 0],
  [0, 0, 0, 1],
];

type Json = Record<string, unknown>;

function piece(name: string) {
  return {
    name,
    file_name: `${name}.glb`,
    sha256: "a".repeat(64),
    unit: "mm",
    cad_to_view: MATRIX,
  };
}

function assemblyPose(overrides: Json = {}): Json {
  return {
    kind: "assembly",
    assembly_id: "demo",
    source: "family demo version 1",
    joint: {
      id: "hinge",
      type: "revolute",
      q: 45,
      unit: "deg",
      range: [0, 90],
      fixed_part: "post",
      moving_part: "flap",
      axis: [0, 0, 1],
      origin_mm: [0, 0, 0],
    },
    deviation: {
      id: "shift",
      part: "post",
      delta_mm: -1.2,
      range_mm: [-1.2, 1.2],
      direction: [1, 0, 0],
    },
    requirement: {
      id: "minimum_gap",
      type: "minimum_clearance",
      parts: ["flap", "post"],
      minimum_mm: 1.5,
    },
    measurement: {
      distance_mm: 3,
      overlap: false,
      witness_points_mm: { first: [0, 0, 0], second: [0, 3, 0] },
    },
    ...overrides,
  };
}

function manifest(poseOverrides: Json = {}, overrides: Json = {}): Json {
  return {
    schema_version: "1",
    unit: "mm",
    view_frame: { unit: "m", up_axis: "+Y", handedness: "right" },
    cad_to_view: MATRIX,
    pieces: [piece("flap"), piece("post"), piece("cover")],
    pose: assemblyPose(poseOverrides),
    ...overrides,
  };
}

function section(name: string, changes: Json): Json {
  return { [name]: { ...(assemblyPose()[name] as Json), ...changes } };
}

function expectCode(value: unknown, code: string, mention?: string) {
  try {
    parseManifest(value);
  } catch (error) {
    expect(error).toBeInstanceOf(ManifestError);
    expect((error as ManifestError).code).toBe(code);
    if (mention) expect((error as ManifestError).detail).toContain(mention);
    return;
  }
  throw new Error(`expected parseManifest to refuse with ${code}`);
}

describe("an assembly pose in the manifest", () => {
  it("parses the joint, the deviation, the requirement and the measured gap", () => {
    const parsed = parseManifest(manifest());
    expect(parsed.pose).toBeUndefined();
    expect(parsed.pieces.map((item) => item.name)).toEqual(["flap", "post", "cover"]);
    expect(parsed.assembly).toEqual({
      assemblyId: "demo",
      source: "family demo version 1",
      joint: {
        id: "hinge",
        type: "revolute",
        q: 45,
        unit: "deg",
        range: [0, 90],
        fixedPart: "post",
        movingPart: "flap",
        axis: [0, 0, 1],
        originMm: [0, 0, 0],
      },
      deviation: {
        id: "shift",
        part: "post",
        deltaMm: -1.2,
        rangeMm: [-1.2, 1.2],
        direction: [1, 0, 0],
      },
      requirement: {
        id: "minimum_gap",
        type: "minimum_clearance",
        parts: ["flap", "post"],
        minimumMm: 1.5,
      },
      measurement: {
        distanceMm: 3,
        overlap: false,
        witnessPointsMm: { first: [0, 0, 0], second: [0, 3, 0] },
      },
    });
  });

  it("does not require a piece named pin or obstacle", () => {
    expect(() => parseManifest(manifest())).not.toThrow();
  });

  it("parses an overlap with no witness points", () => {
    const parsed = parseManifest(
      manifest({ measurement: { distance_mm: 0, overlap: true, witness_points_mm: null } }),
    );
    expect(parsed.assembly?.measurement).toEqual({
      distanceMm: 0,
      overlap: true,
      witnessPointsMm: null,
    });
  });

  it("parses a prismatic joint in millimetres", () => {
    const parsed = parseManifest(
      manifest(section("joint", { type: "prismatic", unit: "mm", q: 30, range: [0, 120] })),
    );
    expect(parsed.assembly?.joint).toMatchObject({ type: "prismatic", unit: "mm", q: 30 });
  });

  it("accepts a coordinate on the end of its range", () => {
    expect(() => parseManifest(manifest(section("joint", { q: 90 })))).not.toThrow();
    expect(() => parseManifest(manifest(section("joint", { q: 0 })))).not.toThrow();
    expect(() => parseManifest(manifest(section("deviation", { delta_mm: 1.2 })))).not.toThrow();
  });

  it.each(["flap", "post"])("refuses a manifest with no piece for the requirement part %s", (name) => {
    expectCode(
      manifest({}, { pieces: [piece("flap"), piece("post"), piece("cover")].filter((p) => p.name !== name) }),
      "missing_piece",
      name,
    );
  });

  it("refuses a joint part that has no piece", () => {
    expectCode(manifest(section("joint", { moving_part: "lever" })), "missing_piece", "lever");
    expectCode(manifest(section("joint", { fixed_part: "frame" })), "missing_piece", "frame");
  });

  it("refuses a deviation part that has no piece", () => {
    expectCode(manifest(section("deviation", { part: "wall" })), "missing_piece", "wall");
  });

  it("keeps the pin and obstacle rule for a manifest without an assembly pose", () => {
    expectCode(
      manifest({}, { pose: { fixture: "rotating_pin_v1", angle_deg: 0, offset_mm: 0 } }),
      "missing_piece",
      "pin",
    );
  });

  it.each([
    ["a joint type", section("joint", { type: "screw" })],
    ["a revolute joint in millimetres", section("joint", { unit: "mm" })],
    ["a prismatic joint in degrees", section("joint", { type: "prismatic", unit: "deg" })],
    ["a coordinate that is not a number", section("joint", { q: "45" })],
    ["a coordinate that is not finite", section("joint", { q: null })],
    ["a coordinate below its range", section("joint", { q: -0.5 })],
    ["a coordinate above its range", section("joint", { q: 90.5 })],
    ["a reversed joint range", section("joint", { range: [90, 0] })],
    ["a joint axis of two numbers", section("joint", { axis: [0, 1] })],
    ["a joint origin with a string", section("joint", { origin_mm: [0, "0", 0] })],
    ["a joint id that is empty", section("joint", { id: "" })],
    ["a deviation below its range", section("deviation", { delta_mm: -1.3 })],
    ["a deviation above its range", section("deviation", { delta_mm: 1.3 })],
    ["a deviation that is not finite", section("deviation", { delta_mm: Number.NaN })],
    ["a deviation direction that is not a vector", section("deviation", { direction: "x" })],
    ["a requirement type", section("requirement", { type: "maximum_clearance" })],
    ["one requirement part", section("requirement", { parts: ["flap"] })],
    ["the same requirement part twice", section("requirement", { parts: ["flap", "flap"] })],
    ["a minimum of zero", section("requirement", { minimum_mm: 0 })],
    ["a negative minimum", section("requirement", { minimum_mm: -1 })],
    ["a missing joint", { joint: undefined }],
    ["a missing measurement", { measurement: undefined }],
    ["a missing source", { source: undefined }],
    ["an assembly id that is empty", { assembly_id: "" }],
  ])("refuses %s", (_label, change) => {
    expectCode(manifest(change as Json), "invalid_assembly_pose");
  });

  it.each([
    ["a negative distance", { distance_mm: -1, overlap: false, witness_points_mm: { first: [0, 0, 0], second: [0, 1, 0] } }],
    ["a distance that is not finite", { distance_mm: null, overlap: false, witness_points_mm: { first: [0, 0, 0], second: [0, 3, 0] } }],
    ["an overlap flag that is text", { distance_mm: 3, overlap: "no", witness_points_mm: { first: [0, 0, 0], second: [0, 3, 0] } }],
    ["an overlap with a distance", { distance_mm: 2, overlap: true, witness_points_mm: null }],
    ["an overlap with witness points", { distance_mm: 0, overlap: true, witness_points_mm: { first: [0, 0, 0], second: [0, 0, 0] } }],
    ["a gap with no witness points", { distance_mm: 3, overlap: false, witness_points_mm: null }],
    ["witness points that do not span the distance", { distance_mm: 3, overlap: false, witness_points_mm: { first: [0, 0, 0], second: [0, 4, 0] } }],
    ["witness points that miss the distance by 10 nanometres", { distance_mm: 3 + 1e-5, overlap: false, witness_points_mm: { first: [0, 0, 0], second: [0, 3, 0] } }],
    ["a distance below zero that the witness points hide within the tolerance", { distance_mm: -1e-7, overlap: false, witness_points_mm: { first: [0, 0, 0], second: [0, 0, 0] } }],
    ["an overlap flag of text on a zero distance", { distance_mm: 0, overlap: "yes", witness_points_mm: null }],
    ["an overlap flag of zero on a gap", { distance_mm: 3, overlap: 0, witness_points_mm: { first: [0, 0, 0], second: [0, 3, 0] } }],
    ["a witness point with two numbers", { distance_mm: 3, overlap: false, witness_points_mm: { first: [0, 0], second: [0, 3, 0] } }],
    ["a witness point that is not finite", { distance_mm: 3, overlap: false, witness_points_mm: { first: [0, 0, null], second: [0, 3, 0] } }],
  ])("refuses a measurement with %s", (_label, measurement) => {
    expectCode(manifest({ measurement }), "invalid_assembly_pose", "measurement");
  });

  it("names the field that is wrong", () => {
    expectCode(manifest(section("joint", { q: 91 })), "invalid_assembly_pose", "joint.q");
    expectCode(manifest(section("deviation", { delta_mm: 2 })), "invalid_assembly_pose", "deviation.delta_mm");
    expectCode(manifest(section("requirement", { minimum_mm: 0 })), "invalid_assembly_pose", "requirement.minimum_mm");
    expectCode(manifest(section("joint", { range: [90, 0] })), "invalid_assembly_pose", "joint.range");
    expectCode(
      manifest(section("deviation", { range_mm: [1.2, -1.2] })),
      "invalid_assembly_pose",
      "deviation.range_mm",
    );
  });

  it("refuses a requirement part that has no piece even when no joint or deviation names it", () => {
    expectCode(manifest(section("requirement", { parts: ["flap", "lid"] })), "missing_piece", "lid");
    expectCode(manifest(section("requirement", { parts: ["lid", "post"] })), "missing_piece", "lid");
  });

  it("accepts a distance that matches its witness points within a nanometre", () => {
    expect(() =>
      parseManifest(
        manifest({
          measurement: {
            distance_mm: 3 + 1e-9,
            overlap: false,
            witness_points_mm: { first: [0, 0, 0], second: [0, 3, 0] },
          },
        }),
      ),
    ).not.toThrow();
  });

  it("refuses a pose block that is not an object", () => {
    expectCode(manifest({}, { pose: { kind: "assembly" } }), "invalid_assembly_pose");
  });
});

describe("the committed sample poses", () => {
  const cases = [
    {
      dir: "family-hinged-flap-post",
      pieces: ["flap", "post"],
      joint: { type: "revolute", unit: "deg", q: 45 },
      deltaMm: -1.2,
    },
    {
      dir: "step-hinge",
      pieces: ["pin", "block"],
      joint: { type: "revolute", unit: "deg", q: 85 },
      deltaMm: -0.5,
    },
  ];

  it.each(cases)("parses $dir with its parts, joint and measured gap", (item) => {
    const raw = JSON.parse(readFileSync(path.join(DATA_DIR, item.dir, "manifest.json"), "utf8"));
    const parsed = parseManifest(raw);
    expect(parsed.pieces.map((entry) => entry.name)).toEqual(item.pieces);
    expect(parsed.assembly?.joint).toMatchObject(item.joint);
    expect(parsed.assembly?.deviation.deltaMm).toBe(item.deltaMm);
    expect(parsed.assembly?.requirement.parts).toEqual(item.pieces);
    expect(parsed.assembly?.measurement.overlap).toBe(false);
    expect(parsed.assembly?.measurement.witnessPointsMm).not.toBeNull();
  });
});
