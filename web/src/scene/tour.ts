// SPDX-License-Identifier: EUPL-1.2
export const TOUR_DURATION_MS = 12000;
type Vec3 = readonly [number, number, number];

/** The push-in toward the witness points runs from the moment the shell turns until the closing hold. */
const PUSH_START_MS = 5000;
const PUSH_END_MS = 10000;
/** Camera distance in units of the sweep size (wide opening shot) and of the failing-pose size (close hold). */
const WIDE_DISTANCE = 0.62;
const CLOSE_DISTANCE = 0.38;
/** Share of the centre-to-witness offset that the frame pans back, so the pieces stay centred in the hold. */
const RECENTRE_SHARE = 0.85;

function pushAt(ms: number): number {
  const push = Math.min(1, Math.max(0, (ms - PUSH_START_MS) / (PUSH_END_MS - PUSH_START_MS)));
  return push * push * (3 - 2 * push);
}

export function cameraAt(ms: number, centre: Vec3, witness: Vec3, size: number, closeSize = size): { position: Vec3; target: Vec3 } {
  const t = Math.max(0, Math.min(ms / TOUR_DURATION_MS, 1));
  const eased = pushAt(ms);
  const angle = 0.35 + t * Math.PI * 0.5;
  const target: Vec3 = centre.map((value, i) => value + (witness[i] - value) * eased) as unknown as Vec3;
  const distance = size * WIDE_DISTANCE * (1 - eased) + closeSize * CLOSE_DISTANCE * eased;
  return { position: [target[0] + Math.cos(angle) * distance, target[1] + distance * 0.55, target[2] + Math.sin(angle) * distance], target };
}

/** A pan added to the camera position and its target together, so the view direction holds while the pieces stay centred. */
export function framingShift(ms: number, centre: Vec3, witness: Vec3): Vec3 {
  const eased = pushAt(ms);
  return centre.map((value, i) => (value - witness[i]) * RECENTRE_SHARE * eased + 0) as unknown as Vec3;
}
