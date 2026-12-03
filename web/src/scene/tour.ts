// SPDX-License-Identifier: EUPL-1.2
export const TOUR_DURATION_MS = 12000;
type Vec3 = readonly [number, number, number];

/** The camera leaves the sweep framing for the failing pose while the search runs, then pushes in toward the witness points. */
const APPROACH_START_MS = 3000;
const PUSH_START_MS = 5000;
const PUSH_END_MS = 10000;
/** Camera distance in units of the sweep size (opening shot) and of the failing-pose size (approach and close hold). */
const WIDE_DISTANCE = 1.0;
const APPROACH_DISTANCE = 1.9;
const CLOSE_DISTANCE = 1.3;
/** Share of the centre-to-witness offset that the frame pans back, so the pieces stay centred in the hold. */
const RECENTRE_SHARE = 0.85;

function smooth(from: number, to: number, ms: number): number {
  const x = Math.min(1, Math.max(0, (ms - from) / (to - from)));
  return x * x * (3 - 2 * x);
}

function pushAt(ms: number): number {
  return smooth(PUSH_START_MS, PUSH_END_MS, ms);
}

const lerp3 = (from: Vec3, to: Vec3, amount: number): Vec3 => from.map((value, i) => value + (to[i] - value) * amount) as unknown as Vec3;

/**
 * `centre` and `size` frame the whole sweep. `closeSize` and `focusCentre` frame the failing pose, which the
 * camera reaches by 5 s; both default to the sweep framing.
 */
export function cameraAt(ms: number, centre: Vec3, witness: Vec3, size: number, closeSize = size, focusCentre: Vec3 = centre): { position: Vec3; target: Vec3 } {
  const t = Math.max(0, Math.min(ms / TOUR_DURATION_MS, 1));
  const approach = smooth(APPROACH_START_MS, PUSH_START_MS, ms);
  const push = pushAt(ms);
  const target = lerp3(lerp3(centre, focusCentre, approach), witness, push);
  const away = size * WIDE_DISTANCE * (1 - approach) + closeSize * APPROACH_DISTANCE * approach;
  const distance = away * (1 - push) + closeSize * CLOSE_DISTANCE * push;
  const angle = 0.35 + t * Math.PI * 0.5;
  return { position: [target[0] + Math.cos(angle) * distance, target[1] + distance * 0.55, target[2] + Math.sin(angle) * distance], target };
}

/** A pan added to the camera position and its target together, so the view direction holds while the pieces stay centred. */
export function framingShift(ms: number, centre: Vec3, witness: Vec3): Vec3 {
  const eased = pushAt(ms);
  return centre.map((value, i) => (value - witness[i]) * RECENTRE_SHARE * eased + 0) as unknown as Vec3;
}
