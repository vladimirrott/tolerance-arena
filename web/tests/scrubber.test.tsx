import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, type VerificationResult } from "../src/api/client";
import { Scrubber } from "../src/scrub/Scrubber";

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

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

describe("Scrubber", () => {
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("starts with no measured value", () => {
    render(<Scrubber evaluate={vi.fn(() => new Promise<VerificationResult>(() => {}))} />);
    expect(screen.getByText("No measurement yet")).toBeTruthy();
    expect(screen.getAllByText(/none/).length).toBeGreaterThan(0);
    expect(screen.queryByTestId("ghost-pin")).toBeNull();
  });

  it("sends the dragged pose and renders the engine result", async () => {
    const calls: ReturnType<typeof deferred<VerificationResult>>[] = [];
    const evaluate = vi.fn(() => {
      const next = deferred<VerificationResult>();
      calls.push(next);
      return next.promise;
    });
    const onPoseChange = vi.fn();
    render(<Scrubber evaluate={evaluate} onPoseChange={onPoseChange} />);
    fireEvent.change(screen.getByLabelText("Scrub angle (deg)"), { target: { value: "45" } });
    fireEvent.change(screen.getByLabelText("Scrub offset (mm)"), { target: { value: "-1.2" } });
    expect(onPoseChange).toHaveBeenLastCalledWith({ angleDeg: 45, offsetMm: -1.2 });
    expect(evaluate).toHaveBeenCalledTimes(1);
    expect(evaluate).toHaveBeenLastCalledWith(45, 0);
    expect(screen.getByText(/Measuring/)).toBeTruthy();
    await act(async () => {
      calls[0].resolve(verification({ scenario: { angle_deg: 45, offset_mm: 0 } }));
      await calls[0].promise;
    });
    expect(evaluate).toHaveBeenCalledTimes(2);
    expect(evaluate).toHaveBeenLastCalledWith(45, -1.2);
    await act(async () => {
      calls[1].resolve(verification());
      await calls[1].promise;
    });
    expect(screen.getByText(/0\.8 mm/)).toBeTruthy();
    expect(screen.getByText(/1\.5 mm/)).toBeTruthy();
    expect(screen.getByText(/result-1/)).toBeTruthy();
    expect(screen.getByText(/Checked the pair pin\/obstacle/)).toBeTruthy();
    const ribbon = screen.getByTestId("gap-ribbon");
    expect(ribbon.getAttribute("data-gap-mm")).toBe("0.8");
    expect(ribbon.getAttribute("data-signal")).toBe("violation");
    const fill = ribbon.querySelector<HTMLElement>(".gap-ribbon-fill");
    expect(fill?.style.height).toContain("%");
    expect(fill?.style.transform).toBe("");
    expect(screen.getByTestId("ghost-pin").getAttribute("aria-label")).toMatch(/45 deg/);
    expect(screen.getByTestId("ghost-pin").style.left).toContain("%");
  });

  it("keeps the last value on screen when a later query fails", async () => {
    const calls: ReturnType<typeof deferred<VerificationResult>>[] = [];
    const evaluate = vi.fn(() => {
      const next = deferred<VerificationResult>();
      calls.push(next);
      return next.promise;
    });
    render(<Scrubber evaluate={evaluate} />);
    fireEvent.change(screen.getByLabelText("Scrub angle (deg)"), { target: { value: "45" } });
    await act(async () => {
      calls[0].resolve(verification());
      await calls[0].promise;
    });
    fireEvent.change(screen.getByLabelText("Scrub angle (deg)"), { target: { value: "46" } });
    await act(async () => {
      calls[1].reject(new ApiError(429, "rate_limited", "the evaluate rate limit is exhausted"));
      await calls[1].promise.catch(() => undefined);
    });
    expect(screen.getByRole("alert").textContent).toContain("rate_limited");
    expect(screen.getByText(/0\.8 mm/)).toBeTruthy();
    expect(screen.getByTestId("gap-ribbon").getAttribute("data-gap-mm")).toBe("0.8");
  });

  it("reads none and draws no ribbon length when the engine has no gap", async () => {
    const pending = deferred<VerificationResult>();
    render(<Scrubber evaluate={vi.fn(() => pending.promise)} />);
    fireEvent.change(screen.getByLabelText("Scrub offset (mm)"), { target: { value: "0.5" } });
    await act(async () => {
      pending.resolve(
        verification({
          query: { minimum_distance_mm: null, witness_points_mm: null, relation: "other" },
          constraints: [],
        }),
      );
      await pending.promise;
    });
    const ribbon = screen.getByTestId("gap-ribbon");
    expect(ribbon.getAttribute("data-gap-mm")).toBe("");
    expect(ribbon.getAttribute("data-signal")).toBe("none");
    expect(ribbon.querySelector(".gap-ribbon-fill")).toBeNull();
    expect(screen.getAllByText(/none/).length).toBeGreaterThan(0);
  });

  it("shows the ghost only for a returned violation", async () => {
    const calls: ReturnType<typeof deferred<VerificationResult>>[] = [];
    const evaluate = vi.fn(() => {
      const next = deferred<VerificationResult>();
      calls.push(next);
      return next.promise;
    });
    render(<Scrubber evaluate={evaluate} />);
    fireEvent.change(screen.getByLabelText("Scrub angle (deg)"), { target: { value: "45" } });
    await act(async () => {
      calls[0].resolve(
        verification({
          constraints: [
            {
              verdict: "satisfied",
              measured_distance_mm: 2.5,
              threshold_mm: 1.5,
              reason_codes: [],
            },
          ],
          query: { minimum_distance_mm: 2.5, witness_points_mm: null, relation: "separated" },
        }),
      );
      await calls[0].promise;
    });
    expect(screen.queryByTestId("ghost-pin")).toBeNull();
    expect(screen.getByTestId("gap-ribbon").getAttribute("data-signal")).toBe("gap");
    fireEvent.change(screen.getByLabelText("Scrub angle (deg)"), { target: { value: "46" } });
    await act(async () => {
      calls[1].resolve(verification({ scenario: { angle_deg: 46, offset_mm: -1.2 } }));
      await calls[1].promise;
    });
    expect(screen.getByTestId("ghost-pin")).toBeTruthy();
  });

  it("jumps to the pose a jumpTo prop names, as if it had been dragged there", async () => {
    const calls: ReturnType<typeof deferred<VerificationResult>>[] = [];
    const evaluate = vi.fn(() => {
      const next = deferred<VerificationResult>();
      calls.push(next);
      return next.promise;
    });
    const onPoseChange = vi.fn();
    const { rerender } = render(
      <Scrubber evaluate={evaluate} onPoseChange={onPoseChange} jumpTo={null} />,
    );
    expect(evaluate).not.toHaveBeenCalled();
    rerender(
      <Scrubber
        evaluate={evaluate}
        onPoseChange={onPoseChange}
        jumpTo={{ angleDeg: 45, offsetMm: -1.2 }}
      />,
    );
    expect(evaluate).toHaveBeenCalledTimes(1);
    expect(evaluate).toHaveBeenLastCalledWith(45, -1.2);
    expect(onPoseChange).toHaveBeenLastCalledWith({ angleDeg: 45, offsetMm: -1.2 });
    expect((screen.getByLabelText("Scrub angle (deg)") as HTMLInputElement).value).toBe("45");
    expect((screen.getByLabelText("Scrub offset (mm)") as HTMLInputElement).value).toBe("-1.2");
    await act(async () => {
      calls[0].resolve(verification());
      await calls[0].promise;
    });
    expect(screen.getByText(/0\.8 mm/)).toBeTruthy();

    // A second jump to the same pose, a new object each time, jumps again rather than being
    // ignored as an unchanged value.
    rerender(
      <Scrubber
        evaluate={evaluate}
        onPoseChange={onPoseChange}
        jumpTo={{ angleDeg: 45, offsetMm: -1.2 }}
      />,
    );
    expect(evaluate).toHaveBeenCalledTimes(2);
  });
});