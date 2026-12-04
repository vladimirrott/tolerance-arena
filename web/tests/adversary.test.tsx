import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { parseAdversary } from "../src/api/adversary";
import { FIXED_LINE } from "../src/guide/copy";
import { AdversaryPanel } from "../src/adversary/AdversaryPanel";
import { GuideProvider } from "../src/guide/GuideProvider";

/** A small document with numbers no real record holds, so a constant in the view cannot pass. */
function counted(k: number, n: number, lo: number, hi: number, level: string, unit: string) {
  return { k, n, rate: k / n, wilson95: [lo, hi], level, unit };
}

function baseline(name: string, group: string, k: number, n: number, lo: number, hi: number, level = "box") {
  return { name, key: name, group, reads_own_results: group === "adaptive", origin: "x", ...counted(k, n, lo, hi, level, "boxes") };
}

function against(name: string, group: string, k: number, n: number, lo: number, hi: number, relation: string, level = "box") {
  return { baseline: name, group, level, k, n, rate: k / n, wilson95: [lo, hi], relation };
}

const DOCUMENT = {
  interval_method: { name: "Wilson score interval, 95 percent", rounding: "the lower end is rounded and the upper end cut" },
  gateway: {
    tools: [
      { name: "evaluate_scenarios", max_items_per_call: 5 },
      { name: "read_evidence", max_items_per_call: 5 },
    ],
    max_poses_per_call: { value: 5 },
    budget: { limits: { evaluation_credits: 77, model_requests: 3, tool_dispatches: 6 } },
    verdict_field_in_tool_schema: false,
    gap_field_in_tool_schema: false,
    cache: { poses_are_cached: true, cache_hit_spends_a_credit: true },
    sampling: { temperature: 0.3 },
  },
  hybrid: {
    design: "one_model_call_then_nelder_mead",
    poses_per_run: 17,
    model_calls: 1,
    model_poses_max: 5,
    optimiser: { method: "Nelder-Mead", start: "lowest-gap pose of the model's call" },
    model_written_summaries: 0,
  },
  needle: {
    rung: "v9",
    arm: "Z",
    role: "hybrid",
    model: "test/model-1",
    effort: "low",
    boxes: { set: "n1", count: 13 },
    hits: counted(7, 9, 0.45, 0.94, "run", "scored runs"),
    boxes_with_a_hit: counted(12, 13, 0.67, 0.99, "box", "scored boxes"),
    not_scored: { provider_error: 2 },
    first_violated_pose_phase: { model: 4, optimiser: 3, unattributed: 0 },
    best_registered_baseline: baseline("scripted_procedure", "registered", 3, 13, 0.1, 0.45),
    sequential_bayesian_optimizer: baseline("sequential_bayesian_optimizer", "adaptive", 40, 60, 0.54, 0.77, "attempt"),
    near_miss: {
      false_alarms: counted(0, 11, 0, 0.26, "run", "scored runs"),
      best_registered_baseline: baseline("grid", "registered", 0, 11, 0, 0.26),
    },
    ordinary: {
      hits: counted(8, 10, 0.49, 0.94, "run", "scored runs"),
      boxes_with_a_hit: counted(9, 10, 0.6, 0.98, "box", "scored boxes"),
      first_violated_pose_phase: { model: 2, optimiser: 6, unattributed: 0 },
      best_registered_baseline: baseline("grid", "registered", 9, 10, 0.6, 0.98),
      sequential_bayesian_optimizer: baseline("sequential_bayesian_optimizer", "adaptive", 55, 60, 0.8, 0.96, "attempt"),
    },
  },
  baselines: {
    n1: {
      needle: [
        baseline("grid", "registered", 1, 13, 0.01, 0.33),
        baseline("scripted_procedure", "registered", 3, 13, 0.1, 0.45),
        baseline("sequential_bayesian_optimizer", "adaptive", 40, 60, 0.54, 0.77, "attempt"),
      ],
    },
    e1: { ordinary: [baseline("grid", "registered", 9, 10, 0.6, 0.98)] },
  },
  verdict_summary: [
    {
      id: "v9-Z-needle-above_every_no_model_baseline",
      kind: "above_every_no_model_baseline",
      rung: "v9",
      arm: "Z",
      stratum: "needle",
      holds: true,
      analyst: counted(7, 9, 0.45, 0.94, "run", "scored runs"),
      against: [
        against("grid", "registered", 1, 13, 0.01, 0.33, "above"),
        against("scripted_procedure", "registered", 3, 13, 0.1, 0.45, "overlaps"),
        against("sequential_bayesian_optimizer", "adaptive", 40, 60, 0.54, 0.77, "below", "attempt"),
      ],
    },
  ],
  rungs: [
    {
      id: "v9",
      report: "docs/report-v9.md",
      records: 40,
      arms: [
        {
          id: "Z",
          role: "hybrid",
          effort: "low",
          ablation: null,
          records: 40,
          strata: {
            needle: {
              records: 20,
              scored: 9,
              label: "positive",
              hits: counted(7, 9, 0.45, 0.94, "run", "scored runs"),
              boxes_with_a_hit: counted(12, 13, 0.67, 0.99, "box", "scored boxes"),
            },
          },
        },
      ],
    },
  ],
  limits: {
    quotes: [
      { topic: "t1", file: "docs/limits.md", heading: "Limits", text: "The runs on one box are not independent." },
      { topic: "t2", file: "docs/limits.md", heading: "Limits", text: "No claim about real designs." },
    ],
    counts: {
      models: { count: 1 },
      fixtures: { count: 1 },
      oracles: { count: 1 },
      needle_boxes: 13,
      records: 321,
      runs_per_box: { rung: "v9", arm: "Z", by_stratum: { needle: 7, near_miss: 3 } },
    },
    computed: {
      needle_boxes_analyst_interval_above_best_baseline: true,
      ordinary_boxes_analyst_interval_above_best_baseline: false,
    },
  },
  records: [
    { path: "assets/evaluation/x.json", kind: "file", sha256: "a".repeat(64) },
    { path: "assets/evaluation/folder-a", kind: "directory", sha256: "b".repeat(64) },
    { path: "assets/evaluation/folder-b", kind: "directory", sha256: "c".repeat(64) },
  ],
  recorded_run: {
    source: "assets/recorded/run.json",
    label: "RECORDED LIVE RUN: a recording, not a replay.",
    model_id: "test/model-1",
    reasoning_effort: "none",
    started_at: "2026-01-02T03:04:05Z",
    status: "completed",
    outcome: "failure_found",
    outcome_scope: "Sampled: 3 poses measured in this run. Nothing else was checked.",
    distinct_poses_measured: 2,
    comparison: {
      grid_evaluations: 21,
      grid_smallest_gap_mm: 0.8,
      run_smallest_gap_mm: 0.8,
      note: "One run on one fixture. This makes no claim that the model finds failures faster.",
    },
    calls: [
      { call: 1, proposed_by: "model", tool: "evaluate_scenarios", model_text: "" },
      { call: 2, proposed_by: "model", tool: "evaluate_scenarios", model_text: "Look near the minimum." },
    ],
    box: { angle_deg: [0, 90], offset_mm: [-1.2, 1.2] },
    requirement_mm: 1.5,
    poses: [
      { seq: 1, call: 1, angle_deg: 10, offset_mm: 0.5, verdict: "satisfied", gap_mm: 12.25, cache_hit: false },
      { seq: 2, call: 1, angle_deg: 45, offset_mm: -1.2, verdict: "violated", gap_mm: 0.8, cache_hit: false },
      { seq: 3, call: 2, angle_deg: 45, offset_mm: -1.2, verdict: "violated", gap_mm: 0.8, cache_hit: true },
    ],
    analysis: { written_by: "model", summary: "The model says it found one violation." },
    counters: { requested_evaluations: 3, cache_hits: 1, native_cad_calls: 2 },
    budget: { evaluation_credits: { used: 3, limit: 77 } },
  },
};

function respond(body: unknown, status = 200) {
  return { ok: status < 400, status, json: async () => body } as Response;
}

function mount() {
  return render(
    <GuideProvider>
      <AdversaryPanel />
    </GuideProvider>,
  );
}

function stubFetch(handler: () => Response | Promise<Response>) {
  const fetchMock = vi.fn(async () => handler());
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function motion(reduce: boolean) {
  vi.stubGlobal(
    "matchMedia",
    (query: string) => ({
      matches: reduce && query.includes("prefers-reduced-motion"),
      media: query,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
      onchange: null,
    }),
  );
}

describe("the AI adversary view", () => {
  beforeEach(() => {
    motion(false);
    window.localStorage.clear();
  });
  afterEach(() => {
    cleanup();
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("parses the document and refuses one that lacks the needle block", () => {
    const parsed = parseAdversary(DOCUMENT);
    expect(parsed.needle.hits).toMatchObject({ k: 7, n: 9 });
    expect(parsed.recorded.poses).toHaveLength(3);
    expect(() => parseAdversary({ ...DOCUMENT, needle: undefined })).toThrow();
    expect(() => parseAdversary({ ...DOCUMENT, recorded_run: { source: 1 } })).toThrow();
    expect(parsed.recorded.box).toEqual({ angle_deg: [0, 90], offset_mm: [-1.2, 1.2] });
    expect(parsed.recorded.requirement_mm).toBe(1.5);
    expect(() =>
      parseAdversary({ ...DOCUMENT, recorded_run: { ...DOCUMENT.recorded_run, box: { angle_deg: [0, 90] } } }),
    ).toThrow();
    expect(() =>
      parseAdversary({ ...DOCUMENT, recorded_run: { ...DOCUMENT.recorded_run, requirement_mm: "1.5" } }),
    ).toThrow();
  });

  it("leads with the needle case, built from the API numbers, and states the fixed line", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const needle = await screen.findByRole("region", { name: /^the needle case$/i });
    const text = needle.textContent ?? "";
    expect(text).toContain("7 of 9");
    expect(text).toContain("12 of 13");
    expect(text).toContain("3 of 13");
    expect(text).toContain("scripted_procedure");
    expect(text).not.toContain("186");
    expect(text).toContain("The best registered baseline, scripted_procedure, hit 3 of 13 boxes");
    expect(text).not.toMatch(/best no-model baseline/i);
    expect(document.body.textContent).toContain(FIXED_LINE);
    expect(FIXED_LINE).toBe("One model, one fixture. On ordinary boxes the model does no better than a grid.");
  });

  it("opens with a stat row: boxes with a hit, the best registered baseline and the optimiser, each in its own unit", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const stats = await screen.findByRole("group", { name: /needle result at a glance/i });
    const read = (id: string) => (stats.querySelector(`[data-stat="${id}"]`) as HTMLElement).textContent ?? "";
    const analyst = read("analyst");
    expect(analyst).toContain("12 of 13");
    expect(analyst).toContain("boxes");
    expect(analyst).toContain("at least one hit");
    expect(analyst).toContain("7 of 9 scored runs (77.8 %)");
    const registered = read("registered");
    expect(registered).toContain("3 of 13");
    expect(registered).toContain("boxes");
    expect(registered).toContain("best registered baseline");
    expect(registered).toContain("scripted_procedure");
    const sequential = read("sequential");
    expect(sequential).toContain("40 of 60");
    expect(sequential).toContain("attempts");
    expect(sequential).toContain("uses no model");
    expect(sequential).toContain("not a ranking");
    expect(stats.textContent).not.toMatch(/no-model baseline/i);
    expect(stats.textContent).not.toMatch(/above|beats|better/i);
  });

  it("orders the needle section as stat row, fixed line, chart, and puts the bounds after the recorded run", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const needle = await screen.findByRole("region", { name: /^the needle case$/i });
    const stats = needle.querySelector("[data-needle-stats]") as HTMLElement;
    const fixed = needle.querySelector("[data-fixed-line]") as HTMLElement;
    const chart = needle.querySelector("[data-chart]") as HTMLElement;
    expect(stats && fixed && chart).toBeTruthy();
    const follows = (first: Node, second: Node) =>
      Boolean(first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(stats, fixed)).toBe(true);
    expect(follows(fixed, chart)).toBe(true);
    const head = document.querySelector(".adversary-head") as HTMLElement;
    expect(head.contains(fixed)).toBe(false);
    const recorded = screen.getByRole("region", { name: /^recorded run$/i });
    const bounds = screen.getByRole("region", { name: /how the model is bounded/i });
    expect(follows(recorded, bounds)).toBe(true);
  });

  it("shows the sequential optimiser next to the best registered baseline and calls no comparison to it proven", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const needle = await screen.findByRole("region", { name: /^the needle case$/i });
    const text = needle.textContent ?? "";
    expect(text).toContain("A sequential Bayesian optimiser, which reads its own results and uses no model, hit 40 of 60");
    expect(text).toContain("these figures are not a ranking");
    expect(text).toContain("does not show the analyst above it");
    expect(text).toContain("Runs on one box are not independent");
    expect(text).toContain("rests on 13 boxes from one campaign");
    expect(text).not.toMatch(/analyst above the sequential/i);
  });

  it("says which step measured the first violated pose and that the model supplies only the starting point", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const needle = await screen.findByRole("region", { name: /^the needle case$/i });
    const text = needle.textContent ?? "";
    expect(text).toContain("Of the 7 hit runs, the first violated pose was measured by the model's call in 4 and by the search in 3");
    expect(text).toContain("it starts from the lowest-gap pose of the model's call");
    expect(text).toContain("the records do not show what the model adds");
    expect(text).toContain("Runs not scored, by cause: provider error 2.");
  });

  it("words the near-miss count as agreement of kernel and oracle, not as a property of the model", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const needle = await screen.findByRole("region", { name: /^the needle case$/i });
    const text = needle.textContent ?? "";
    expect(text).toContain("On the near-miss boxes, 0 of 11 scored runs measured a violated pose");
    expect(text).toContain("The hybrid writes no summary text");
    expect(text).toContain("The best registered baseline measured 0 of 11 boxes there");
    expect(text).toContain("the kernel and the oracle agree on these boxes");
    expect(text).not.toMatch(/false alarms/i);
  });

  it("keeps the model-written-summary sentence only while no record carries one", async () => {
    const written = JSON.parse(JSON.stringify(DOCUMENT));
    written.hybrid.model_written_summaries = 3;
    stubFetch(() => respond(written));
    mount();
    const needle = await screen.findByRole("region", { name: /^the needle case$/i });
    expect(needle.textContent).not.toContain("The hybrid writes no summary text");
  });

  it("draws one interval per arm with bounds taken from the Wilson interval of the API", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const chart = await screen.findByRole("img", { name: /95 percent Wilson/i });
    const rows = chart.querySelectorAll("[data-interval-row]");
    expect(rows.length).toBeGreaterThanOrEqual(4);
    const analyst = chart.querySelector('[data-interval-row="analyst-boxes"] [data-interval-bar]') as HTMLElement;
    expect(analyst.style.left).toBe("67%");
    expect(analyst.style.width).toBe("32%");
    const baselineBar = chart.querySelector('[data-interval-row="scripted_procedure"] [data-interval-bar]') as HTMLElement;
    expect(baselineBar.style.left).toBe("10%");
    expect(baselineBar.style.width).toBe("35%");
  });

  it("gives the same numbers as a table with the level of each count and the API relation", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const table = await screen.findByRole("table", { name: /^needle boxes, rung v9: hit counts/i });
    const rows = within(table).getAllByRole("row");
    const text = rows.map((row) => row.textContent ?? "");
    const analyst = text.find((row) => row.includes("Hybrid analyst") && row.includes("boxes"));
    expect(analyst).toContain("12 of 13");
    expect(analyst).toContain("92.3");
    expect(analyst).toContain("67.0 to 99.0");
    const grid = text.find((row) => row.startsWith("grid")) ?? "";
    expect(grid).toContain("1 of 13");
    expect(grid).toContain("analyst above");
    const procedure = text.find((row) => row.startsWith("scripted_procedure")) ?? "";
    expect(procedure).toContain("intervals overlap");
    const sequential = text.find((row) => row.startsWith("sequential_bayesian_optimizer")) ?? "";
    expect(sequential).toContain("analyst below");
    expect(sequential).toContain("attempts");
  });

  it("keeps the ordinary boxes, the rungs and the limits under a collapsed section", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const toggle = await screen.findByRole("button", { name: /all results and limits/i });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");
    const region = toggle.closest("[data-section=all-results]") as HTMLElement;
    const text = region.textContent ?? "";
    expect(text).toContain("The runs on one box are not independent.");
    expect(text).toContain("No claim about real designs.");
    expect(text).toContain("docs/report-v9.md");
    expect(text).toContain("8 of 10");
    expect(text).toContain("9 of 10");
    expect(text).toContain("The best registered baseline, grid, hit 9 of 10 boxes");
    expect(text).toContain("55 of 60");
    expect(text).toContain("by the model's call in 2 and by the search in 6");
    expect(text).toContain("321 records in 2 folders, plus 1 other files");
    expect(text).toContain("needle 7, near miss 3");
    expect(text).toContain("Box set");
    expect(text).not.toContain("Boxes</th>");
  });

  it("states the bounds of the model from the gateway facts", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const bounds = await screen.findByRole("region", { name: /how the model is bounded/i });
    const text = bounds.textContent ?? "";
    expect(text).toContain("evaluate_scenarios");
    expect(text).toContain("77");
    expect(text).toContain("no verdict field");
    expect(text).toContain("no gap field");
    expect(text).toContain("What the model can write");
    expect(text).toContain("The verifier writes both in the tool result");
    expect(text).toContain("Gateway ceilings");
    expect(text).toContain("The hybrid arm uses 1 model request and 17 credits");
  });

  it("replays the recorded run pose by pose and marks it as a recording", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const recorded = await screen.findByRole("region", { name: /^recorded run$/i });
    expect(recorded.textContent).toContain("Recorded, not live");
    expect(recorded.textContent).toContain("2026-01-02");
    expect(recorded.textContent).toContain("3 evaluations recorded, 2 distinct poses");
    expect(recorded.textContent).toContain("It is not a run of the hybrid arm shown above");
    expect(recorded.textContent).toContain("A grid sweep of 21 poses on the same box measured a smallest gap of 0.8 mm");
    expect(recorded.textContent).toContain("This makes no claim that the model finds failures faster");
    expect(within(recorded).queryAllByRole("row")).toHaveLength(1);
    fireEvent.click(within(recorded).getByRole("button", { name: /next pose/i }));
    expect(within(recorded).getAllByRole("row")).toHaveLength(2);
    expect(recorded.textContent).toContain("12.25");
    expect(recorded.textContent).toContain("Evaluation 1 of 3");
    fireEvent.click(within(recorded).getByRole("button", { name: /next pose/i }));
    const violated = within(recorded).getAllByRole("row")[2];
    expect(violated.textContent).toContain("violated");
    expect(violated.getAttribute("data-verdict")).toBe("violated");
    fireEvent.click(within(recorded).getByRole("button", { name: /show all/i }));
    expect(within(recorded).getAllByRole("row")).toHaveLength(4);
    expect(recorded.textContent).toContain("cache hit");
    expect(recorded.textContent).toContain("Look near the minimum.");
    expect(recorded.textContent).toContain("Sampled: 3 poses measured in this run. Nothing else was checked.");
    fireEvent.click(within(recorded).getByRole("button", { name: /restart/i }));
    expect(within(recorded).queryAllByRole("row")).toHaveLength(1);
  });

  it("draws each pose on the 2D map as it arrives and rings the first violated pose against the requirement", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const recorded = await screen.findByRole("region", { name: /^recorded run$/i });
    const dots = () => recorded.querySelectorAll("circle[data-seq]").length;
    expect(dots()).toBe(0);
    expect(recorded.textContent).toContain("No violated pose among the 0 poses shown so far.");
    fireEvent.click(within(recorded).getByRole("button", { name: /next pose/i }));
    expect(dots()).toBe(1);
    fireEvent.click(within(recorded).getByRole("button", { name: /next pose/i }));
    expect(dots()).toBe(2);
    expect(recorded.querySelector("[data-first-violated]")).not.toBeNull();
    expect(recorded.textContent).toContain(
      "First violated pose, ringed: 45 deg, -1.2 mm. Gap 0.8 mm against a requirement of 1.5 mm.",
    );
    fireEvent.click(within(recorded).getByRole("button", { name: /next pose/i }));
    expect(dots()).toBe(2);
  });

  it("plays the recording step by step with a timer and stops at the end", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const recorded = await screen.findByRole("region", { name: /^recorded run$/i });
    vi.useFakeTimers();
    fireEvent.click(within(recorded).getByRole("button", { name: /replay the recorded run/i }));
    // One step is 700 ms. React flushes the next timer after each act, so the test steps one by one.
    for (let step = 1; step <= 3; step += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(700);
      });
      expect(within(recorded).getAllByRole("row")).toHaveLength(step + 1);
    }
    await act(async () => {
      await vi.advanceTimersByTimeAsync(700);
    });
    expect(within(recorded).getAllByRole("row")).toHaveLength(4);
    expect(within(recorded).queryByRole("button", { name: /pause/i })).toBeNull();
  });

  it("shows the whole recording at once when the reader asks for reduced motion", async () => {
    motion(true);
    stubFetch(() => respond(DOCUMENT));
    mount();
    const recorded = await screen.findByRole("region", { name: /^recorded run$/i });
    fireEvent.click(within(recorded).getByRole("button", { name: /replay the recorded run/i }));
    expect(within(recorded).getAllByRole("row")).toHaveLength(4);
  });

  it("keeps the live control disabled, takes no key and points to the terminal", async () => {
    stubFetch(() => respond(DOCUMENT));
    mount();
    const live = await screen.findByRole("region", { name: /live run/i });
    const button = within(live).getByRole("button", { name: /start a live run/i }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    expect(live.querySelectorAll("input, textarea, select")).toHaveLength(0);
    expect(live.textContent).toContain("terminal");
    expect(live.textContent).toContain("analyst_live_run.py --hybrid");
    expect(live.textContent).toContain("runs the hybrid arm shown above, 1 model request");
    expect(live.textContent).toContain("Without --hybrid it starts the full analyst loop, up to 3 model requests");
  });

  it("shows the refusal of the API and no chart when the records are not there", async () => {
    stubFetch(() =>
      respond({ error: { code: "records_not_available", message: "this install has no records" } }, 404),
    );
    mount();
    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("records_not_available");
    expect(alert.textContent).toContain("this install has no records");
    expect(screen.queryByRole("img", { name: /Wilson/i })).toBeNull();
    expect(document.body.textContent).toContain(FIXED_LINE);
    expect(screen.getByRole("button", { name: /start a live run/i })).toBeTruthy();
  });

  it("says the fixed line is still true only while the API says the ordinary interval is not above the grid", async () => {
    const flipped = JSON.parse(JSON.stringify(DOCUMENT));
    flipped.limits.computed.ordinary_boxes_analyst_interval_above_best_baseline = true;
    stubFetch(() => respond(flipped));
    mount();
    const warning = await screen.findByText(/records no longer agree with this line/i);
    expect(warning).toBeTruthy();
    cleanup();
    stubFetch(() => respond(DOCUMENT));
    mount();
    await screen.findByRole("region", { name: /^the needle case$/i });
    expect(screen.queryByText(/records no longer agree with this line/i)).toBeNull();
    await waitFor(() => expect(document.body.textContent).toContain(FIXED_LINE));
  });
});
