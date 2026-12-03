import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ApiError, type VerificationResult } from "../src/api/client";
import { useScrubber } from "../src/scrub/useScrubber";

function verification(overrides: Record<string, unknown> = {}): VerificationResult {
  return {
    result_id: "result-1",
    execution: "completed",
    scenario: { angle_deg: 10, offset_mm: 0 },
    query: {
      minimum_distance_mm: 2.5,
      witness_points_mm: null,
      relation: "separated",
    },
    constraints: [
      {
        verdict: "satisfied",
        measured_distance_mm: 2.5,
        threshold_mm: 1.5,
        reason_codes: [],
      },
    ],
    scope: {
      checked_pair: ["pin", "obstacle"],
      statement: "Checked the pair pin/obstacle at this one pose only.",
    },
    ...overrides,
  } as VerificationResult;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("useScrubber", () => {
  it("sends one query and shows the result the engine returned", async () => {
    const first = deferred<VerificationResult>();
    const evaluate = vi.fn(() => first.promise);
    const { result } = renderHook(() => useScrubber(evaluate));
    act(() => result.current.request({ angleDeg: 10, offsetMm: 0 }));
    expect(evaluate).toHaveBeenCalledWith(10, 0);
    expect(result.current.state.inFlight).toEqual({ angleDeg: 10, offsetMm: 0 });
    await act(async () => {
      first.resolve(verification());
      await first.promise;
    });
    expect(result.current.state.inFlight).toBeNull();
    expect(result.current.state.last?.gapMm).toBe(2.5);
    expect(result.current.state.last?.verdict).toBe("satisfied");
  });

  it("coalesces a drag to one follow-up with the latest pose", async () => {
    const calls: ReturnType<typeof deferred<VerificationResult>>[] = [];
    const evaluate = vi.fn(() => {
      const next = deferred<VerificationResult>();
      calls.push(next);
      return next.promise;
    });
    const { result } = renderHook(() => useScrubber(evaluate));
    act(() => {
      result.current.request({ angleDeg: 10, offsetMm: 0 });
      result.current.request({ angleDeg: 20, offsetMm: 0.1 });
      result.current.request({ angleDeg: 30, offsetMm: 0.2 });
    });
    expect(evaluate).toHaveBeenCalledTimes(1);
    expect(result.current.state.target).toEqual({ angleDeg: 30, offsetMm: 0.2 });
    await act(async () => {
      calls[0].resolve(verification({ scenario: { angle_deg: 10, offset_mm: 0 } }));
      await calls[0].promise;
    });
    expect(evaluate).toHaveBeenCalledTimes(2);
    expect(evaluate).toHaveBeenLastCalledWith(30, 0.2);
    expect(result.current.state.last?.pose).toEqual({ angleDeg: 10, offsetMm: 0 });
    await act(async () => {
      calls[1].resolve(
        verification({
          scenario: { angle_deg: 30, offset_mm: 0.2 },
          query: { minimum_distance_mm: 0.4, witness_points_mm: null, relation: "separated" },
        }),
      );
      await calls[1].promise;
    });
    expect(result.current.state.last?.gapMm).toBe(0.4);
    expect(result.current.state.inFlight).toBeNull();
  });

  it("keeps the last value and exposes the reason code on failure", async () => {
    const calls: ReturnType<typeof deferred<VerificationResult>>[] = [];
    const evaluate = vi.fn(() => {
      const next = deferred<VerificationResult>();
      calls.push(next);
      return next.promise;
    });
    const { result } = renderHook(() => useScrubber(evaluate));
    act(() => result.current.request({ angleDeg: 10, offsetMm: 0 }));
    await act(async () => {
      calls[0].resolve(verification());
      await calls[0].promise;
    });
    const measured = result.current.state.last;
    act(() => result.current.request({ angleDeg: 11, offsetMm: 0 }));
    await act(async () => {
      calls[1].reject(new ApiError(429, "query_in_flight", "one query is already running"));
      await calls[1].promise.catch(() => undefined);
    });
    expect(result.current.state.last).toBe(measured);
    expect(result.current.state.error).toEqual({
      code: "query_in_flight",
      message: "one query is already running",
    });
  });
});