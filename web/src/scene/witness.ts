import { BufferGeometry, Line, LineBasicMaterial, Vector3 } from "three";
import type { Mat4 } from "../manifest/parseManifest";
import { transformPoint, type Point3 } from "./placePiece";

export interface GapRibbon {
  object: Line;
  lengthM: number;
}

/**
 * The no-op transform, for a point that is already in the view frame (metres), such as a stored
 * lattice cell's `witness_points_view_m`. `buildGapRibbon` always applies a matrix, so this lets
 * the same function serve both a CAD-millimetre point (with the manifest matrix) and an
 * already-converted view point (with this constant), with no second code path.
 */
export const IDENTITY_MATRIX: Mat4 = [
  [1, 0, 0, 0],
  [0, 1, 0, 0],
  [0, 0, 1, 0],
  [0, 0, 0, 1],
];

/**
 * The gap ribbon between two stored CAD witness points, transformed by the manifest matrix.
 *
 * The ribbon's rendered length is the Euclidean distance between the two transformed points; no
 * gap is computed here, only the display of the two points the engine already measured. `color`
 * is chosen by the caller (the violation or the gap signal token), so this module stays free of
 * any DOM or token lookup and is testable with no WebGL context.
 */
/** The distance between two CAD witness points after the manifest matrix, in view units (metres). */
export function gapLengthM(pointA: Point3, pointB: Point3, matrix: Mat4): number {
  return new Vector3(...transformPoint(pointA, matrix)).distanceTo(new Vector3(...transformPoint(pointB, matrix)));
}

export function buildGapRibbon(
  pointA: Point3,
  pointB: Point3,
  matrix: Mat4,
  color: string,
): GapRibbon {
  const a = transformPoint(pointA, matrix);
  const b = transformPoint(pointB, matrix);
  const lengthM = gapLengthM(pointA, pointB, matrix);
  const geometry = new BufferGeometry().setFromPoints([
    new Vector3(...a),
    new Vector3(...b),
  ]);
  const material = new LineBasicMaterial({ color });
  const line = new Line(geometry, material);
  line.name = "gap-ribbon";
  return { object: line, lengthM };
}
