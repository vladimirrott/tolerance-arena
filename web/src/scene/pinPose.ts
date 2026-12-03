// SPDX-License-Identifier: EUPL-1.2
import { Box3, Matrix4, MathUtils } from "three";

/**
 * The matrix that turns the exported pin from the recorded pose to another recorded angle.
 * The fixture rotates the pin about CAD +Z through the origin, and CAD +Z is view +Y, so the
 * placement is one rotation about +Y by the difference of the two angles.
 */
export function pinPlacement(angleDeg: number, exportedAngleDeg: number): Matrix4 {
  if (!Number.isFinite(angleDeg) || !Number.isFinite(exportedAngleDeg)) throw new RangeError("angle must be finite");
  return new Matrix4().makeRotationY(MathUtils.degToRad(angleDeg - exportedAngleDeg));
}

/** The box that holds the exported pin box after each recorded angle, so a camera can frame the whole sweep. */
export function sweepBounds(pinBox: Box3, anglesDeg: readonly number[], exportedAngleDeg: number): Box3 {
  const swept = pinBox.clone();
  for (const angle of anglesDeg) {
    swept.union(pinBox.clone().applyMatrix4(pinPlacement(angle, exportedAngleDeg)));
  }
  return swept;
}
