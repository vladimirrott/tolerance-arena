const MIN_OPACITY = 0.25;
const MAX_OPACITY = 1;
// The neutral ramp reaches full strength at four times the declared requirement, so a cell well
// clear of the limit stands out from one that only just clears it.
const RAMP_SPAN_MULTIPLE = 4;

/**
 * The display opacity of a measured, non-violated gap map cell: faint near the requirement,
 * full strength at `RAMP_SPAN_MULTIPLE` times it. Only opacity varies; the colour itself is
 * always the one neutral token, so no hex or rgb literal is computed here.
 */
export function gapOpacity(gapMm: number, minimumClearanceMm: number): number {
  if (!(minimumClearanceMm > 0)) return MAX_OPACITY;
  const ratio = Math.max(0, Math.min(1, gapMm / (minimumClearanceMm * RAMP_SPAN_MULTIPLE)));
  return MIN_OPACITY + ratio * (MAX_OPACITY - MIN_OPACITY);
}
