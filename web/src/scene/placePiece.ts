import { Group, Matrix4, Vector3, type Object3D } from "three";
import type { Mat4 } from "../manifest/parseManifest";

export type Point3 = readonly [number, number, number];

/** The manifest matrix in Three.js order. Three stores a matrix column-major. */
export function toMatrix4(matrix: Mat4): Matrix4 {
  const [r0, r1, r2, r3] = matrix;
  return new Matrix4().set(
    r0[0], r0[1], r0[2], r0[3],
    r1[0], r1[1], r1[2], r1[3],
    r2[0], r2[1], r2[2], r2[3],
    r3[0], r3[1], r3[2], r3[3],
  );
}

/**
 * Put a loaded piece under one group that carries the manifest matrix.
 *
 * This is the only transform the viewer applies. The piece keeps its own glTF
 * node transforms as a child, and no scale, axis swap or unit conversion is
 * added here.
 */
export function placePiece(object: Object3D, matrix: Mat4): Group {
  const placed = new Group();
  placed.name = "manifest-placement";
  placed.matrix.copy(toMatrix4(matrix));
  placed.matrixAutoUpdate = false;
  placed.add(object);
  return placed;
}

/** A CAD point in millimetres mapped to the view frame by the manifest matrix alone. */
export function transformPoint(point: Point3, matrix: Mat4): [number, number, number] {
  const transformed = new Vector3(point[0], point[1], point[2]).applyMatrix4(toMatrix4(matrix));
  return [transformed.x, transformed.y, transformed.z];
}

const VIEW_FRAME_IDENTITY: Mat4 = [
  [1, 0, 0, 0],
  [0, 1, 0, 0],
  [0, 0, 1, 0],
  [0, 0, 0, 1],
];

/**
 * Put a piece that the exporter wrote under the one group the scene uses for every piece.
 *
 * `arena export-meshes` and `arena assembly export-meshes` write each glTF file already in the view
 * frame: the node holds `C * L_cad` in metres (`src/tolerance_arena/meshes.py`), so the manifest
 * conversion has been applied once, by the writer. The group therefore carries the identity. The
 * manifest matrix converts CAD-frame numbers that the manifest holds, such as the witness points.
 */
export function placeExportedPiece(object: Object3D): Group {
  return placePiece(object, VIEW_FRAME_IDENTITY);
}
