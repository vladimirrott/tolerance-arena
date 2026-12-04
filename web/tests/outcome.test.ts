import { describe, expect, it } from "vitest";
import type { RunStatus } from "../src/api/client";
import { describeOutcome, formatPoses } from "../src/lib/outcome";

function status(overrides: Partial<RunStatus> = {}): RunStatus {
  return {
    run_id: "run-0123456789ab",
    kind: "assembly",
    mechanism: "hinged-flap-post",
    analysis: "sweep",
    status: "completed",
    verdict: "violated",
    result_id: "abc",
    conclusion: "failure_found",
    scope: "Sampled grid only: 12 points for the pair flap/post.",
    search_status: null,
    artifacts: [],
    fixture: null,
    progress: { measured: 12, planned: 12, budget: null },
    summary: {
      poses: 12,
      violated: 2,
      indeterminate: 0,
      satisfied: 10,
      minimum_gap_mm: 0.8,
      threshold_mm: 1.5,
      native_error: null,
      native_detail: null,
    },
    request: {},
    created_at: null,
    error: null,
    mesh_error: null,
    ...overrides,
  };
}

describe("the verdict header", () => {
  it("states a violation with the measured numbers and the API scope", () => {
    const outcome = describeOutcome(status());
    expect(outcome.tone).toBe("violation");
    expect(outcome.headline).toBe("Violation found");
    expect(outcome.facts).toContain("Smallest measured gap: 0.8 mm against a requirement of 1.5 mm.");
    expect(outcome.facts).toContain("12 poses measured, 2 violated.");
    expect(outcome.scope).toBe("Sampled grid only: 12 points for the pair flap/post.");
  });

  it("shows the smallest gap to four decimals, as the gap map does", () => {
    const outcome = describeOutcome(
      status({
        summary: {
          poses: 12,
          violated: 0,
          indeterminate: 0,
          satisfied: 12,
          minimum_gap_mm: 7.807107763,
          threshold_mm: 1.5,
          native_error: null,
          native_detail: null,
        },
      }),
    );
    expect(outcome.facts).toContain("Smallest measured gap: 7.8071 mm against a requirement of 1.5 mm.");
  });

  it("does not turn a clean run into a claim about unchecked poses", () => {
    const outcome = describeOutcome(
      status({ conclusion: "no_failure_found", verdict: "satisfied" }),
    );
    expect(outcome.tone).toBe("clear");
    expect(outcome.headline).toBe("No violation found in what was checked");
  });

  it("reports an inconclusive run as such", () => {
    const outcome = describeOutcome(status({ conclusion: "inconclusive", verdict: "indeterminate" }));
    expect(outcome.tone).toBe("unknown");
    expect(outcome.headline).toMatch(/Inconclusive/);
  });

  it("shows an error and no verdict when the kernel query failed", () => {
    const outcome = describeOutcome(
      status({
        analysis: "verify",
        verdict: "indeterminate",
        conclusion: "inconclusive",
        summary: {
          poses: 1,
          violated: 0,
          indeterminate: 1,
          satisfied: 0,
          minimum_gap_mm: null,
          threshold_mm: 1.5,
          native_error: "worker_timeout",
          native_detail: "no reply within 10.0 s; worker stopped (-15)",
        },
      }),
    );
    expect(outcome.tone).toBe("error");
    expect(outcome.headline).toBe("No verdict: the kernel query failed");
    expect(outcome.facts.join(" ")).toContain("worker_timeout");
    expect(outcome.facts.join(" ")).toContain("no reply within 10.0 s");
    expect(outcome.facts.join(" ")).not.toMatch(/Smallest measured gap/);
  });

  it("says a cancelled run has no verdict and keeps the count it measured", () => {
    const outcome = describeOutcome(
      status({
        status: "cancelled",
        verdict: null,
        conclusion: null,
        scope: null,
        summary: null,
        progress: { measured: 5, planned: 12, budget: null },
      }),
    );
    expect(outcome.tone).toBe("cancelled");
    expect(outcome.headline).toBe("Run cancelled: no verdict");
    expect(outcome.facts).toContain("5 poses measured before the stop.");
    expect(outcome.scope).toBeNull();
  });

  it("says a cancelled sweep or single pose stores none of the poses it measured", () => {
    for (const analysis of ["sweep", "verify"]) {
      const outcome = describeOutcome(
        status({
          analysis,
          status: "cancelled",
          verdict: null,
          conclusion: null,
          scope: null,
          summary: null,
          progress: { measured: 3, planned: 12, budget: null },
        }),
      );
      expect(outcome.facts).toEqual([
        "3 poses measured before the stop.",
        "A cancelled sweep or single pose stores none of them.",
      ]);
    }
  });

  it("does not say that a cancelled search stores no pose, because its ledger is kept", () => {
    const outcome = describeOutcome(
      status({
        analysis: "search",
        status: "cancelled",
        verdict: null,
        conclusion: "inconclusive",
        scope: "Bounded search only: 2 candidate scenarios with 2 of 500 evaluation credits.",
        progress: { measured: 2, planned: null, budget: 500 },
      }),
    );
    expect(outcome.facts).toEqual(["2 poses measured before the stop."]);
  });

  it("keeps the scope sentence of a cancelled run that has one", () => {
    const outcome = describeOutcome(
      status({
        analysis: "search",
        status: "cancelled",
        verdict: null,
        conclusion: "inconclusive",
        scope: "Bounded search only: 1 candidate scenarios with 1 of 500 evaluation credits.",
        progress: { measured: 1, planned: null, budget: 500 },
      }),
    );
    expect(outcome.headline).toBe("Run cancelled: no verdict");
    expect(outcome.scope).toBe(
      "Bounded search only: 1 candidate scenarios with 1 of 500 evaluation credits.",
    );
  });

  it("keeps a violation the run measured before it was cancelled", () => {
    const outcome = describeOutcome(
      status({
        analysis: "search",
        status: "cancelled",
        search_status: "cancelled",
        scope: "Bounded search only: 7 candidate scenarios with 8 of 500 evaluation credits.",
        progress: { measured: 8, planned: null, budget: 500 },
        summary: {
          poses: 8,
          violated: 1,
          indeterminate: null,
          satisfied: null,
          minimum_gap_mm: 0.7999999999999959,
          threshold_mm: 1.5,
          native_error: null,
          native_detail: null,
        },
      }),
    );
    expect(outcome.tone).toBe("violation");
    expect(outcome.headline).toBe("Run cancelled, but it already found a violation");
    expect(outcome.facts).toContain("Smallest measured gap: 0.8 mm against a requirement of 1.5 mm.");
    expect(outcome.facts).toContain("8 poses measured, 1 violated.");
    expect(outcome.scope).toBe("Bounded search only: 7 candidate scenarios with 8 of 500 evaluation credits.");
  });

  it("does not call a cancelled run clear when it measured no violation", () => {
    const outcome = describeOutcome(
      status({
        status: "cancelled",
        conclusion: "no_failure_found",
        verdict: "satisfied",
        progress: { measured: 5, planned: 12, budget: null },
      }),
    );
    expect(outcome.tone).toBe("cancelled");
    expect(outcome.headline).toBe("Run cancelled: no verdict");
  });

  it("names a failed or interrupted run and carries its error", () => {
    const failed = describeOutcome(
      status({
        status: "failed",
        verdict: null,
        conclusion: null,
        error: { code: "run_failed", message: "SourceError: refused" },
      }),
    );
    expect(failed.tone).toBe("error");
    expect(failed.headline).toBe("No verdict: the run failed");
    expect(failed.facts).toContain("run_failed: SourceError: refused");
    const interrupted = describeOutcome(status({ status: "interrupted", verdict: null }));
    expect(interrupted.headline).toBe("No verdict: the run was interrupted");
  });
});

describe("pose counts", () => {
  it("uses the singular for one pose", () => {
    expect(formatPoses(1)).toBe("1 pose");
    expect(formatPoses(0)).toBe("0 poses");
    expect(formatPoses(40)).toBe("40 poses");
  });
});
