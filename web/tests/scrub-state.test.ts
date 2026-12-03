// @vitest-environment node
import { describe, expect, it } from "vitest";
import type { VerificationResult } from "../src/api/client";
import {
  INITIAL_SCRUB_STATE,
  reduceScrub,
  sampleFromResult,
  type ScrubAction,
  type ScrubSample,
  type ScrubState,
} from "../src/scrub/scrubState";

function sample(overrides: Partial<ScrubSample> = {}): ScrubSample {
  return {
    pose: { angleDeg: 45, offsetMm: -1.2 },
    gapMm: 0.8,
    verdict: "violated",
    thresholdMm: 1.5,
    resultId: "result-1",
    scope: "Checked the pair pin/obstacle at this one pose only.",
    relation: "separated",
    ...overrides,
  };
}

function verification(overrides: Record<string, unknown> = {}): VerificationResult {
  return {
    result_id: "result-1",
    execution: "completed",
    scenario: { angle_deg: 45, offset_mm: -1.2 },
    query: {
      minimum_distance_mm: 0.8,
      witness_points_mm: null,
      relation: "separated",
    },
    constraints: [
      {
        verdict: "violated",
        measured_distance_mm: 0.8,
        threshold_mm: 1.5,
        reason_codes: ["clearance_below_minimum"],
      },
    ],
    scope: {
      checked_pair: ["pin", "obstacle"],
      statement: "Checked the pair pin/obstacle at this one pose only.",
    },
    ...overrides,
  } as VerificationResult;
}

function seeded(seed: number): () => number {
  let value = seed >>> 0;
  return () => {
    value = (value * 1664525 + 1013904223) >>> 0;
    return value / 0x100000000;
  };
}

function apply(
  state: ScrubState,
  action: ScrubAction,
): { state: ScrubState; send: { angleDeg: number; offsetMm: number } | null } {
  return reduceScrub(state, action);
}

describe("scrub state", () => {
  it("starts empty and sends the first requested pose", () => {
    const first = apply(INITIAL_SCRUB_STATE, {
      type: "request",
      pose: { angleDeg: 10, offsetMm: 0.2 },
    });
    expect(first.send).toEqual({ angleDeg: 10, offsetMm: 0.2 });
    expect(first.state.inFlight).toEqual({ angleDeg: 10, offsetMm: 0.2 });
    expect(first.state.last).toBeNull();
  });

  it("keeps one query in flight and coalesces to the latest pose", () => {
    let state = apply(INITIAL_SCRUB_STATE, {
      type: "request",
      pose: { angleDeg: 10, offsetMm: 0 },
    }).state;
    const second = apply(state, { type: "request", pose: { angleDeg: 20, offsetMm: 0.1 } });
    expect(second.send).toBeNull();
    const third = apply(second.state, {
      type: "request",
      pose: { angleDeg: 30, offsetMm: 0.2 },
    });
    expect(third.send).toBeNull();
    expect(third.state.inFlight).toEqual({ angleDeg: 10, offsetMm: 0 });
    expect(third.state.target).toEqual({ angleDeg: 30, offsetMm: 0.2 });

    const resolved = apply(third.state, {
      type: "resolve",
      revision: third.state.inFlightRevision as number,
      sample: sample({ pose: { angleDeg: 10, offsetMm: 0 } }),
    });
    expect(resolved.send).toEqual({ angleDeg: 30, offsetMm: 0.2 });
    expect(resolved.state.inFlight).toEqual({ angleDeg: 30, offsetMm: 0.2 });
    expect(resolved.state.last?.pose).toEqual({ angleDeg: 10, offsetMm: 0 });
    state = resolved.state;
    expect(state.inFlight).not.toBeNull();
  });

  it("only changes the displayed sample on a resolution", () => {
    let state = apply(INITIAL_SCRUB_STATE, {
      type: "request",
      pose: { angleDeg: 10, offsetMm: 0 },
    }).state;
    const before = state.last;
    state = apply(state, { type: "request", pose: { angleDeg: 20, offsetMm: 0 } }).state;
    expect(state.last).toBe(before);
    state = apply(state, {
      type: "reject",
      revision: state.inFlightRevision as number,
      error: { code: "network_error", message: "offline" },
    }).state;
    expect(state.last).toBe(before);
    expect(state.error?.code).toBe("network_error");
  });

  it("keeps the last value and the error after a failure", () => {
    const first = apply(INITIAL_SCRUB_STATE, {
      type: "request",
      pose: { angleDeg: 10, offsetMm: 0 },
    });
    const measured = sample();
    const resolved = apply(first.state, {
      type: "resolve",
      revision: first.state.inFlightRevision as number,
      sample: measured,
    });
    expect(resolved.send).toBeNull();
    const next = apply(resolved.state, {
      type: "request",
      pose: { angleDeg: 11, offsetMm: 0 },
    });
    const failed = apply(next.state, {
      type: "reject",
      revision: next.state.inFlightRevision as number,
      error: { code: "rate_limited", message: "slow down" },
    });
    expect(failed.state.last).toBe(measured);
    expect(failed.state.error).toEqual({ code: "rate_limited", message: "slow down" });
    expect(failed.send).toBeNull();
  });

  it("ignores a late reply from a superseded in-flight token", () => {
    const first = apply(INITIAL_SCRUB_STATE, {
      type: "request",
      pose: { angleDeg: 10, offsetMm: 0 },
    });
    const stale = apply(first.state, {
      type: "resolve",
      revision: (first.state.inFlightRevision as number) + 99,
      sample: sample(),
    });
    expect(stale.state).toBe(first.state);
    expect(stale.send).toBeNull();
  });

  it("holds one query in flight for any action sequence", () => {
    const random = seeded(20261203);
    for (let run = 0; run < 300; run += 1) {
      let state = INITIAL_SCRUB_STATE;
      let outstanding = 0;
      let last = state.last;
      for (let step = 0; step < 40; step += 1) {
        const pick = random();
        const revision = state.inFlightRevision;
        let action: ScrubAction;
        if (pick < 0.55 || revision === null) {
          action = {
            type: "request",
            pose: { angleDeg: Math.floor(random() * 91), offsetMm: random() * 2.4 - 1.2 },
          };
        } else if (pick < 0.8) {
          action = {
            type: "resolve",
            revision: random() < 0.15 ? revision + 7 : revision,
            sample: sample({
              pose: { angleDeg: Math.floor(random() * 91), offsetMm: 0 },
              gapMm: random() * 3,
            }),
          };
        } else {
          action = {
            type: "reject",
            revision: random() < 0.15 ? revision + 7 : revision,
            error: { code: "network_error", message: "offline" },
          };
        }
        const completed =
          (action.type === "resolve" || action.type === "reject") &&
          action.revision === revision;
        const transition = apply(state, action);
        if (completed) outstanding -= 1;
        if (transition.send) {
          outstanding += 1;
          expect(transition.state.inFlight).toEqual(transition.send);
        }
        expect(outstanding).toBeLessThanOrEqual(1);
        expect(outstanding).toBeGreaterThanOrEqual(0);
        if (action.type !== "resolve" || !completed) {
          expect(transition.state.last).toBe(last);
        } else {
          expect(transition.state.last).toBe(action.type === "resolve" ? action.sample : last);
          last = transition.state.last;
        }
        if (transition.state.inFlight === null) {
          expect(transition.state.inFlightRevision).toBeNull();
        }
        state = transition.state;
      }
    }
  });

  it("reads only engine values into a sample", () => {
    const measured = sampleFromResult(
      verification({
        query: { minimum_distance_mm: 9.9, witness_points_mm: null, relation: "other" },
        constraints: [
          {
            verdict: "indeterminate",
            measured_distance_mm: 9.9,
            threshold_mm: 1.5,
            reason_codes: ["relation_unclassified"],
          },
        ],
      }),
    );
    expect(measured.gapMm).toBe(9.9);
    expect(measured.verdict).toBe("indeterminate");
    expect(measured.thresholdMm).toBe(1.5);
    expect(sampleFromResult(verification({ constraints: [] })).verdict).toBeNull();
  });
});