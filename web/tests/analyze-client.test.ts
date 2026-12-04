import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/api/client";
import { cancelRun, createAssemblyRun, getCatalog, listRuns } from "../src/api/analyze";

afterEach(() => {
  vi.unstubAllGlobals();
});

function respond(status: number, body: unknown) {
  return vi.fn(async (_input: unknown, _init?: unknown) => ({
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  }));
}

const MECHANISM = {
  id: "hinged-flap-post",
  kind: "family",
  title: "Hinged flap post",
  summary: "A flap swings toward a post.",
  checked_pair: ["flap", "post"],
  requirement: {
    id: "gap",
    type: "minimum_clearance",
    parts: ["flap", "post"],
    minimum_mm: 1.5,
    text: "flap-post gap >= 1.5 mm",
  },
  joint: { id: "hinge", kind: "revolute", unit: "deg", range: [0, 90] },
  deviation: { id: "post_shift", range_mm: [-1.2, 1.2] },
  length_unit: "mm",
  analyses: ["verify", "sweep", "search"],
  parameters: [
    { name: "swing_deg", value: 90, unit: "deg", low: 5, high: 180, description: "range" },
  ],
};

const LIMITS = {
  q_count: [2, 9],
  delta_count: [1, 5],
  max_grid_points: 40,
  budget: [1, 500],
  seed: [0, 4294967295],
  strategies: ["seeded", "sobol", "differential-evolution"],
  defaults: { budget: 100, seed: 42, strategy: "seeded", q_count: 4, delta_count: 3 },
};

describe("the catalog", () => {
  it("reads every mechanism and the limits from the API", async () => {
    const fetchMock = respond(200, { mechanisms: [MECHANISM], limits: LIMITS });
    vi.stubGlobal("fetch", fetchMock);
    const catalog = await getCatalog();
    expect(catalog.mechanisms).toHaveLength(1);
    const flap = catalog.mechanisms[0];
    expect(flap.checked_pair).toEqual(["flap", "post"]);
    expect(flap.requirement.minimum_mm).toBe(1.5);
    expect(flap.joint.range).toEqual([0, 90]);
    expect(flap.parameters?.[0].name).toBe("swing_deg");
    expect(catalog.limits.budget).toEqual([1, 500]);
    expect(catalog.limits.defaults.seed).toBe(42);
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(/\/api\/v1\/mechanisms$/);
  });

  it("refuses a mechanism whose range is not two finite numbers", async () => {
    const broken = { ...MECHANISM, joint: { ...MECHANISM.joint, range: [0, "ninety"] } };
    vi.stubGlobal("fetch", respond(200, { mechanisms: [broken], limits: LIMITS }));
    await expect(getCatalog()).rejects.toMatchObject({
      code: "invalid_response",
    } satisfies Partial<ApiError>);
  });

  it("refuses a body without limits", async () => {
    vi.stubGlobal("fetch", respond(200, { mechanisms: [MECHANISM] }));
    await expect(getCatalog()).rejects.toMatchObject({ code: "invalid_response" });
  });
});

describe("starting and cancelling a run", () => {
  it("posts one assembly request as JSON and returns the run id", async () => {
    const fetchMock = respond(202, { run_id: "run-0123456789ab", status: "running" });
    vi.stubGlobal("fetch", fetchMock);
    const created = await createAssemblyRun({
      mechanism: "hinged-flap-post",
      analysis: "search",
      budget: 60,
      seed: 7,
      strategy: "sobol",
    });
    expect(created.run_id).toBe("run-0123456789ab");
    const init = fetchMock.mock.calls[0]?.[1] as RequestInit;
    expect(init.method).toBe("POST");
    expect(JSON.parse(String(init.body))).toEqual({
      kind: "assembly",
      mechanism: "hinged-flap-post",
      analysis: "search",
      budget: 60,
      seed: 7,
      strategy: "sobol",
    });
  });

  it("surfaces a refusal with its code and message", async () => {
    vi.stubGlobal(
      "fetch",
      respond(422, { error: { code: "invalid_budget", message: "budget must be an integer from 1 to 500" } }),
    );
    await expect(
      createAssemblyRun({
        mechanism: "lever-stop",
        analysis: "search",
        budget: 0,
        seed: 1,
        strategy: "seeded",
      }),
    ).rejects.toMatchObject({ status: 422, code: "invalid_budget" });
  });

  it("posts the cancel request to the run", async () => {
    const fetchMock = respond(200, { run_id: "run-0123456789ab", status: "cancelling" });
    vi.stubGlobal("fetch", fetchMock);
    await cancelRun("run-0123456789ab");
    expect(String(fetchMock.mock.calls[0]?.[0])).toMatch(/\/api\/v1\/runs\/run-0123456789ab\/cancel$/);
  });
});

describe("the run list", () => {
  it("reads the rows in the order the API gives them", async () => {
    vi.stubGlobal(
      "fetch",
      respond(200, {
        runs: [
          {
            run_id: "run-bbbbbbbbbbbb",
            kind: "assembly",
            mechanism: "lever-stop",
            analysis: "verify",
            status: "completed",
            verdict: "satisfied",
            conclusion: "no_failure_found",
            search_status: null,
            created_at: "2026-12-04T05:00:00+00:00",
            updated_at: "2026-12-04T05:00:01+00:00",
            progress: { measured: 1, planned: 1, budget: null },
            error: null,
          },
        ],
      }),
    );
    const rows = await listRuns();
    expect(rows).toHaveLength(1);
    expect(rows[0].mechanism).toBe("lever-stop");
    expect(rows[0].progress?.measured).toBe(1);
  });
});
