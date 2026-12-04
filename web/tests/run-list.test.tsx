import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RunRow } from "../src/api/analyze";
import { GuideProvider } from "../src/guide/GuideProvider";
import { RunList, VISIBLE_RUNS } from "../src/analyze/RunList";

function row(index: number, overrides: Partial<RunRow> = {}): RunRow {
  return {
    run_id: `run-${String(index).padStart(12, "0")}`,
    kind: "assembly",
    mechanism: "rotating-pin",
    analysis: "verify",
    status: "completed",
    verdict: "satisfied",
    conclusion: "no_failure_found",
    search_status: null,
    created_at: "2026-12-04T11:46:43.573818+00:00",
    progress: null,
    error: null,
    ...overrides,
  };
}

function show(rows: RunRow[]) {
  return render(
    <GuideProvider>
      <RunList rows={rows} mechanisms={[]} selected={null} error={null} onOpen={vi.fn()} />
    </GuideProvider>,
  );
}

afterEach(cleanup);

describe("the past runs list", () => {
  it("shows the newest runs and offers the rest on request", () => {
    const rows = Array.from({ length: VISIBLE_RUNS + 5 }, (_, index) => row(index));
    show(rows);
    expect(screen.getAllByRole("listitem")).toHaveLength(VISIBLE_RUNS);
    const more = screen.getByRole("button", { name: `Show all ${rows.length} runs` });
    fireEvent.click(more);
    expect(screen.getAllByRole("listitem")).toHaveLength(rows.length);
    expect(screen.getByRole("button", { name: "Show fewer runs" })).toBeTruthy();
    expect(screen.getAllByRole("listitem")[0].getAttribute("data-run-id")).toBe(rows[0].run_id);
  });

  it("offers no expander when every run fits", () => {
    show([row(1), row(2)]);
    expect(screen.queryByRole("button", { name: /Show all/ })).toBeNull();
  });

  it("keeps a violation the run measured before it was cancelled", () => {
    show([
      row(1, { status: "cancelled", conclusion: "failure_found", verdict: "violated" }),
      row(2, { status: "cancelled", conclusion: null, verdict: null }),
    ]);
    const [first, second] = screen.getAllByRole("listitem");
    expect(within(first).getByText("Violation found (cancelled)")).toBeTruthy();
    expect(within(second).getByText("No verdict (cancelled)")).toBeTruthy();
  });
});
