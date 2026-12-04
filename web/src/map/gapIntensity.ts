const MIN_OPACITY = 0.25;
const MAX_OPACITY = 1;
// The ramp reaches its faintest strength at four times the declared requirement.
export const RAMP_SPAN_MULTIPLE = 4;

/**
 * The display opacity of a measured, non-violated gap map cell: full strength at no gap, faint at
 * `RAMP_SPAN_MULTIPLE` times the requirement. A cell that only just clears the limit is the one
 * to look at, so it is the strongest; a cell far above it fades. Only opacity varies; the colour
 * itself is always the one neutral token, so no hex or rgb literal is computed here.
 */
export function gapOpacity(gapMm: number, minimumClearanceMm: number): number {
  if (!(minimumClearanceMm > 0)) return MAX_OPACITY;
  const ratio = Math.max(0, Math.min(1, gapMm / (minimumClearanceMm * RAMP_SPAN_MULTIPLE)));
  return MAX_OPACITY - ratio * (MAX_OPACITY - MIN_OPACITY);
}
