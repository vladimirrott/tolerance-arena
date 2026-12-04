import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Finding, Findings, ReplayResult, RunStatus } from "../src/api/client";
import { parseManifest } from "../src/manifest/parseManifest";

const scene = vi.hoisted(() => ({ createScene: vi.fn() }));
vi.mock("../src/scene/createScene", () => ({ createScene: scene.createScene }));

import { Results } from "../src/analyze/Results";
import { DeterminismProvider } from "../src/guide/DeterminismProvider";
import { GuideProvider } from "../src/guide/GuideProvider";

const MATRIX = [
  [0.001, 0, 0, 0],
  [0, 0, 0.001, 0],
  [0, -0.001, 0, 0],
  [0, 0, 0, 1],
];
const RAW_MANIFEST = {
  schema_version: "1",
  unit: "mm",
  view_frame: { unit: "m", up_axis: "+Y", handedness: "right" },
  cad_to_view: MATRIX,
  pieces: ["pin", "obstacle"].map((name) => ({
    name,
    file_name: `${name}.glb`,
    sha256: "a".repeat(64),
    unit: "mm",
    cad_to_view: MATRIX,
  })),
  pose: { fixture: "rotating_pin_v1", angle_deg: 0, offset_mm: 0 },
};

const STATEMENTS = {
  statements: [
    {
      id: "verdict",
      subject: "The verdict",
      class: "deterministic",
      reason: "Code classifies the measured gap against the requirement.",
      sources: [],
    },
  ],
};

const FOCUS: Finding = {
  scenario: { q: 45, delta_mm: -1.2, joint_unit: "deg" },
  verdict: "violated",
  distance_mm: 0.8,
  threshold_mm: 1.5,
  witness_points_mm: null,
  reason_codes: [],
  result_id: "res-1",
};

function status(overrides: Partial<RunStatus> = {}): RunStatus {
  return {
    run_id: "run-one",
    kind: "assembly",
    mechanism: "rotating-pin",
    analysis: "verify",
    status: "completed",
    verdict: "violated",
    result_id: "result-1",
    conclusion: "failure_found",
    scope: "Checked the pair pin/obstacle at this one pose only.",
    search_status: null,
    artifacts: [],
    fixture: null,
    progress: null,
    summary: null,
    request: {},
    created_at: null,
    error: null,
    mesh_error: null,
    ...overrides,
  };
}

const REPLAY: ReplayResult = {
  replay: "match",
  matched: true,
  result_id: "result-1",
  stored_verdict: "violated",
  replayed_verdict: "violated",
  stored_distance_mm: 0.8,
  replayed_distance_mm: 0.8,
  distance_difference_mm: 0,
  distance_tolerance_mm: 1e-9,
  scope: "Replayed the stored scenario for the pair pin/obstacle only. Nothing else was checked.",
};

function results(run: RunStatus, extra: { replay?: ReplayResult | null; findings?: Findings | null; withScene?: boolean } = {}) {
  const manifest = parseManifest(RAW_MANIFEST);
  return (
    <GuideProvider>
      <DeterminismProvider>
        <Results
          status={run}
          findings={extra.findings ?? null}
          replay={extra.replay ?? null}
          scene={extra.withScene ? { manifest, pieceUrl: (name: string) => `/${name}`, label: "Run run-one" } : null}
          theme="light"
          mechanism={undefined}
          storedLattice={null}
          onReplay={() => {}}
          onSceneError={() => {}}
        />
      </DeterminismProvider>
    </GuideProvider>
  );
}

function stubDeterminism() {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, status: 200, json: async () => STATEMENTS })));
}

describe("what a finished run shows", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, "", "/");
    scene.createScene.mockReset();
    stubDeterminism();
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  describe("the determinism badge of the verdict", () => {
    it("sits under a verdict", async () => {
      render(results(status()));
      await waitFor(() => expect(document.querySelector('[data-determinism-id="verdict"]')).not.toBeNull());
    });

    it("is absent under a run that has no verdict", async () => {
      const cancelled = status({ status: "cancelled", conclusion: null, verdict: null, result_id: null });
      const interrupted = status({ status: "interrupted", conclusion: null, verdict: null, result_id: null, scope: null });
      const failedKernel = status({
        verdict: "indeterminate",
        conclusion: "inconclusive",
        summary: {
          poses: 1,
          measured: 0,
          kernel_failures: 1,
          violated: 0,
          indeterminate: 1,
          satisfied: 0,
          minimum_gap_mm: null,
          threshold_mm: 1.5,
          native_error: "worker_timeout",
          native_detail: "no reply",
        },
      });
      for (const run of [cancelled, interrupted, failedKernel]) {
        const view = render(results(run));
        await waitFor(() => expect(fetch).toHaveBeenCalled());
        // The determinism statements arrive after the first render, so wait for another badge to prove the load.
        await new Promise((resolve) => setTimeout(resolve, 20));
        expect(view.container.querySelector('[data-determinism-id="verdict"]'), run.status).toBeNull();
        view.unmount();
      }
    });
  });

  describe("the replay panel", () => {
    it("states the scope the API returns and the pose it replayed, with the guide off", () => {
      window.history.replaceState(null, "", "/?guide=off");
      const findings = { run_id: "run-one", status: "completed", conclusion: "failure_found", scope: null, findings: [FOCUS], focus: FOCUS, grid: null };
      render(results(status(), { replay: REPLAY, findings }));
      const panel = document.querySelector("[data-section=replay]") as HTMLElement;
      expect(within(panel).getByText(REPLAY.scope as string)).toBeTruthy();
      expect(panel.textContent).toContain("Replayed pose: 45 deg, deviation -1.2 mm");
    });
  });

  describe("without WebGL", () => {
    it("says so inside the 3D frame and turns the piece buttons off", async () => {
      scene.createScene.mockRejectedValue(Object.assign(new Error("WebGL is not available"), { code: "scene_unavailable" }));
      const findings = { run_id: "run-one", status: "completed", conclusion: "failure_found", scope: null, findings: [FOCUS], focus: FOCUS, grid: null };
      render(results(status(), { findings, withScene: true }));
      const frame = document.querySelector(".scene-frame") as HTMLElement;
      const note = await within(frame).findByText(/3D view is not available/);
      expect(note.textContent).toContain("scene_unavailable");
      for (const name of [/^Hide /, /^Isolate /]) {
        for (const button of screen.getAllByRole("button", { name })) {
          expect((button as HTMLButtonElement).disabled).toBe(true);
        }
      }
    });
  });
});
