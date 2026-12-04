import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Catalog, RunRow } from "../src/api/analyze";
import { ApiError, type RunStatus } from "../src/api/client";

const api = vi.hoisted(() => ({
  getStatus: vi.fn(),
  getFindings: vi.fn(),
  fetchRunManifest: vi.fn(),
  getCatalog: vi.fn(),
  listRuns: vi.fn(),
  createAssemblyRun: vi.fn(),
  cancelRun: vi.fn(),
}));

vi.mock("../src/scene/createScene", () => ({ createScene: vi.fn() }));
vi.mock("../src/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/api/client")>()),
  getStatus: api.getStatus,
  getFindings: api.getFindings,
  fetchRunManifest: api.fetchRunManifest,
}));
vi.mock("../src/api/analyze", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/api/analyze")>()),
  getCatalog: api.getCatalog,
  listRuns: api.listRuns,
  createAssemblyRun: api.createAssemblyRun,
  cancelRun: api.cancelRun,
}));

import { AnalyzePanel } from "../src/analyze/AnalyzePanel";
import { GuideProvider } from "../src/guide/GuideProvider";

const CATALOG = {
  mechanisms: [
    {
      id: "latch-hook",
      kind: "family",
      title: "Latch hook",
      summary: "A hook swings onto a latch.",
      checked_pair: ["hook", "latch"],
      requirement: {
        id: "gap",
        type: "minimum_clearance",
        parts: ["hook", "latch"],
        minimum_mm: 1.5,
        text: "hook-latch gap >= 1.5 mm",
      },
      joint: { id: "hinge", kind: "revolute", unit: "deg", range: [0, 90] },
      deviation: { id: "shift", range_mm: [-1.2, 1.2] },
      length_unit: "mm",
      analyses: ["verify", "sweep", "search"],
      parameters: [],
    },
  ],
  limits: {
    q_count: [2, 9],
    delta_count: [1, 5],
    max_grid_points: 40,
    budget: [1, 500],
    seed: [0, 4294967295],
    strategies: ["seeded", "sobol", "differential-evolution"],
    defaults: { budget: 100, seed: 42, strategy: "seeded", q_count: 4, delta_count: 3 },
  },
} as unknown as Catalog;

function row(runId: string, overrides: Partial<RunRow> = {}): RunRow {
  return {
    run_id: runId,
    kind: "assembly",
    mechanism: "latch-hook",
    analysis: "search",
    status: "running",
    verdict: null,
    conclusion: null,
    search_status: null,
    created_at: "2026-12-04T10:00:00Z",
    progress: { measured: 3, planned: null, budget: 300 },
    error: null,
    ...overrides,
  };
}

function status(runId: string, overrides: Partial<RunStatus> = {}): RunStatus {
  return {
    run_id: runId,
    kind: "assembly",
    mechanism: "latch-hook",
    analysis: "search",
    status: "running",
    verdict: null,
    result_id: null,
    conclusion: null,
    scope: null,
    search_status: null,
    artifacts: [],
    fixture: null,
    progress: { measured: 3, planned: null, budget: 300 },
    summary: null,
    request: {},
    created_at: "2026-12-04T10:00:00Z",
    error: null,
    mesh_error: null,
    ...overrides,
  };
}

function answer(by: Record<string, () => Promise<RunStatus>>) {
  api.getStatus.mockImplementation((id: string) => (by[id] ? by[id]() : Promise.reject(new Error(`poll of ${id}`))));
}

async function settle(ms = 0) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

function view() {
  return render(
    <GuideProvider>
      <AnalyzePanel theme="light" />
    </GuideProvider>,
  );
}

const start = () => screen.getByRole("button", { name: /^(Start|Running)/ }) as HTMLButtonElement;

describe("the Analyze panel while a run is going", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-04T10:00:10Z"));
    window.localStorage.clear();
    for (const mock of Object.values(api)) mock.mockReset();
    api.getCatalog.mockResolvedValue(CATALOG);
    api.getFindings.mockResolvedValue({ findings: [], focus: null });
    api.cancelRun.mockResolvedValue(undefined);
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it("finds a run that is still going after a reload: its progress and Cancel return, Start stays off", async () => {
    api.listRuns.mockResolvedValue([row("run-a")]);
    answer({ "run-a": () => Promise.resolve(status("run-a")) });
    view();
    await settle();
    expect(screen.getByRole("heading", { name: "Run in progress" })).toBeTruthy();
    expect((screen.getByRole("button", { name: "Cancel run" }) as HTMLButtonElement).disabled).toBe(false);
    expect(start().disabled).toBe(true);
    expect(document.querySelector("[data-section=progress] [role=status]")?.textContent).toContain("Latch hook, search");
    // Nothing takes the reader's focus when the page opens.
    expect(document.activeElement).toBe(document.body);
  });

  it("keeps its progress and Cancel when another run is opened from the list", async () => {
    api.listRuns.mockResolvedValue([row("run-a"), row("run-b", { status: "completed", conclusion: "no_failure_found" })]);
    answer({
      "run-a": () => Promise.resolve(status("run-a")),
      "run-b": () => Promise.resolve(status("run-b", { status: "completed", conclusion: "no_failure_found", progress: null })),
    });
    view();
    await settle();
    const rowB = document.querySelector('.run-row[data-run-id="run-b"]') as HTMLElement;
    fireEvent.click(within(rowB).getByRole("button", { name: /^Open run/ }));
    await settle();
    expect(screen.getByRole("heading", { level: 2, name: /No violation found/ })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Run in progress" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Cancel run" })).toBeTruthy();
    expect(start().disabled).toBe(true);
  });

  it("shows the error and brings Start back when the run cannot be followed any more", async () => {
    api.listRuns.mockResolvedValue([row("run-a")]);
    let poll = 0;
    answer({
      "run-a": () => (poll++ === 0 ? Promise.resolve(status("run-a")) : Promise.reject(new ApiError(0, "network_error", "Failed to fetch"))),
    });
    view();
    await settle();
    expect(start().disabled).toBe(true);
    await settle(60_000);
    expect(screen.getByText(/Request failed: network_error/)).toBeTruthy();
    expect(screen.getByText(/Lost contact with run run-a/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Run in progress" })).toBeNull();
    expect(start().disabled).toBe(false);
  });

  it("offers Cancel again when the Cancel request fails", async () => {
    api.listRuns.mockResolvedValue([row("run-a")]);
    answer({ "run-a": () => Promise.resolve(status("run-a")) });
    api.cancelRun.mockRejectedValue(new ApiError(0, "network_error", "Failed to fetch"));
    view();
    await settle();
    fireEvent.click(screen.getByRole("button", { name: "Cancel run" }));
    await settle();
    expect(screen.getByRole("button", { name: "Cancel run" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Cancelling..." })).toBeNull();
  });

  it("moves focus to the progress heading when the reader pressed Start", async () => {
    api.listRuns.mockResolvedValue([]);
    api.createAssemblyRun.mockResolvedValue({ run_id: "run-n" });
    answer({ "run-n": () => Promise.resolve(status("run-n", { progress: { measured: 0, planned: 1, budget: null } })) });
    view();
    await settle();
    fireEvent.click(start());
    await settle();
    const heading = screen.getByRole("heading", { name: "Run in progress" });
    expect(heading.getAttribute("tabindex")).toBe("-1");
    expect(document.activeElement).toBe(heading);
  });
});
