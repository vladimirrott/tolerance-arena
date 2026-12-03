// SPDX-License-Identifier: EUPL-1.2
export const TOUR_DURATION_MS = 12000;
type Vec3 = readonly [number, number, number];
export function cameraAt(ms: number, centre: Vec3, witness: Vec3, size: number): { position: Vec3; target: Vec3 } {
  const t = Math.max(0, Math.min(ms / TOUR_DURATION_MS, 1));
  const push = Math.min(1, Math.max(0, (t - 0.4) / 0.5));
  const eased = push * push * (3 - 2 * push);
  const angle = t * Math.PI * 0.55;
  const target: Vec3 = centre.map((value, i) => value + (witness[i] - value) * eased) as unknown as Vec3;
  const distance = size * (0.8 - 0.5 * eased);
  return { position: [target[0] + Math.cos(angle) * distance, target[1] + distance * 0.7, target[2] + Math.sin(angle) * distance], target };
}
