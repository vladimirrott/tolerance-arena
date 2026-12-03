// SPDX-License-Identifier: EUPL-1.2
import { Box3, Matrix4, MathUtils, Vector3 } from "three";

/**
 * The matrix that turns the exported pin from the recorded pose to another recorded angle.
 * The fixture rotates the pin about CAD +Z through the origin, and CAD +Z is view +Y, so the
 * placement is one rotation about +Y by the difference of the two angles.
 */
export function pinPlacement(angleDeg: number, exportedAngleDeg: number): Matrix4 {
  if (!Number.isFinite(angleDeg) || !Number.isFinite(exportedAngleDeg)) throw new RangeError("angle must be finite");
  return new Matrix4().makeRotationY(MathUtils.degToRad(angleDeg - exportedAngleDeg));
}

/**
 * The box that holds the exported pin box after each recorded angle, so a camera can frame the whole
 * sweep. The pin is a cylinder about the vertical axis, so a turn about the origin moves its box
 * without changing its shape: the box is translated by the move of its centre.
 */
export function sweepBounds(pinBox: Box3, anglesDeg: readonly number[], exportedAngleDeg: number): Box3 {
  const swept = pinBox.clone();
  const centre = pinBox.getCenter(new Vector3());
  for (const angle of anglesDeg) {
    const moved = centre.clone().applyMatrix4(pinPlacement(angle, exportedAngleDeg));
    swept.union(pinBox.clone().translate(moved.sub(centre)));
  }
  return swept;
}
