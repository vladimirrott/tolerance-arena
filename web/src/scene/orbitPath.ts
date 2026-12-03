import { BufferGeometry, Line, LineBasicMaterial, Vector3 } from "three";
import type { LatticeCell } from "../map/parseLattice";

export interface OrbitPath {
  object: Line;
  points: readonly Vector3[];
}

/**
 * The pin's orbit at one stored offset, built from the `pin_transform` of each lattice cell.
 *
 * No pose is computed: every point is the translation column of a cell's own stored transform.
 * The offset nearest to `offsetMm` among the cells present is used, and the points are ordered by
 * angle. A lattice with no cells produces an empty path.
 */
export function buildOrbitPath(cells: readonly LatticeCell[], offsetMm: number): OrbitPath {
  const withTransform = cells.filter((cell) => cell.pinTransform !== null);
  if (withTransform.length === 0) {
    const empty = new Line(new BufferGeometry(), new LineBasicMaterial());
    empty.name = "orbit-path";
    return { object: empty, points: [] };
  }
  let nearestOffset = withTransform[0].offsetMm;
  let bestDistance = Math.abs(nearestOffset - offsetMm);
  for (const cell of withTransform) {
    const distance = Math.abs(cell.offsetMm - offsetMm);
    if (distance < bestDistance) {
      bestDistance = distance;
      nearestOffset = cell.offsetMm;
    }
  }
  const atOffset = withTransform
    .filter((cell) => cell.offsetMm === nearestOffset)
    .sort((a, b) => a.angleDeg - b.angleDeg);
  const points = atOffset.map((cell) => {
    const matrix = cell.pinTransform!;
    return new Vector3(matrix[0][3], matrix[1][3], matrix[2][3]);
  });
  const geometry = new BufferGeometry().setFromPoints(points);
  const material = new LineBasicMaterial();
  const line = new Line(geometry, material);
  line.name = "orbit-path";
  return { object: line, points };
}
