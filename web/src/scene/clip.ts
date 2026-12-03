// SPDX-License-Identifier: EUPL-1.2
import { TOUR_DURATION_MS } from "./tour";
export function makeClip(draw: (ms: number) => void) {
  return {
    durationMs: TOUR_DURATION_MS,
    async seek(ms: number): Promise<void> {
      if (!Number.isFinite(ms)) throw new RangeError("time must be finite");
      draw(Math.max(0, Math.min(ms, TOUR_DURATION_MS)));
    },
  };
}
