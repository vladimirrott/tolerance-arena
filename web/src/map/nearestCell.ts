export interface CursorPose {
  angleDeg: number;
  offsetMm: number;
}

export interface CellIndex {
  angleIndex: number;
  offsetIndex: number;
}

function nearestIndex(values: readonly number[], target: number): number {
  let bestIndex = 0;
  let bestDistance = Math.abs(values[0] - target);
  for (let index = 1; index < values.length; index += 1) {
    const distance = Math.abs(values[index] - target);
    if (distance < bestDistance) {
      bestDistance = distance;
      bestIndex = index;
    }
  }
  return bestIndex;
}

/**
 * The grid cell indices closest to `pose`, by independent nearest value on each axis.
 *
 * A pose outside the declared bounds clamps to the nearest edge cell, since the nearest value on
 * each axis is still well defined there. This is the only way the cursor prop is read; no other
 * entry point moves the gap map's highlight.
 */
export function nearestCellIndex(
  angles: readonly number[],
  offsets: readonly number[],
  pose: CursorPose,
): CellIndex {
  return {
    angleIndex: nearestIndex(angles, pose.angleDeg),
    offsetIndex: nearestIndex(offsets, pose.offsetMm),
  };
}
