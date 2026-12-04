import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { RunStatus } from "../src/api/client";
import { RunPanel } from "../src/analyze/RunPanel";
import { GuideProvider } from "../src/guide/GuideProvider";

function running(overrides: Partial<RunStatus> = {}): RunStatus {
  return {
    run_id: "run-1",
    kind: "search",
    mechanism: "rotating-pin",
    analysis: "search",
    status: "running",
    verdict: null,
    result_id: null,
    conclusion: null,
    scope: null,
    search_status: null,
    artifacts: [],
    fixture: null,
    progress: { measured: 7, planned: null, budget: 100 },
    summary: null,
    request: {},
    created_at: null,
    error: null,
    mesh_error: null,
    ...overrides,
  } as RunStatus;
}

function panel(status: RunStatus | null, title: string, elapsed: number) {
  return (
    <GuideProvider>
      <RunPanel status={status} mechanismTitle={title} elapsedSeconds={elapsed} cancelling={false} onCancel={() => {}} />
    </GuideProvider>
  );
}

describe("the run panel", () => {
  afterEach(cleanup);

  it("keeps the elapsed seconds out of the live region, so a reader hears the count and not a clock", () => {
    const view = render(panel(running(), "Rotating pin", 1.2));
    const live = screen.getByRole("status");
    expect(live.textContent).toBe("Rotating pin, search: 7 kernel queries, budget 100 credits");
    expect(live.textContent).not.toMatch(/elapsed/);
    const clock = screen.getByText(/elapsed 1\.2 s/);
    expect(clock.getAttribute("aria-hidden")).toBe("true");
    expect(live.contains(clock)).toBe(false);
    view.rerender(panel(running(), "Rotating pin", 1.5));
    expect(screen.getByRole("status").textContent).toBe("Rotating pin, search: 7 kernel queries, budget 100 credits");
    expect(screen.getByText(/elapsed 1\.5 s/)).toBeTruthy();
  });

  it("does not open with a comma before the run names its mechanism", () => {
    render(panel(null, "", 0));
    expect(screen.getByRole("status").textContent).toBe("Starting the run");
  });

  it("names the mechanism alone when the status carries no analysis yet", () => {
    render(panel(running({ analysis: null }), "Rotating pin", 0.3));
    expect(screen.getByRole("status").textContent).toBe("Rotating pin: 7 kernel queries, budget 100 credits");
  });
});
