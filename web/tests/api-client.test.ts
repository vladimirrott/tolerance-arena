import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, apiUrl, artifactUrl, evaluatePose } from "../src/api/client";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("same-origin API URLs", () => {
  it("resolves a relative API path against the document origin", () => {
    expect(apiUrl("api/v1/runs")).toBe(`${window.location.origin}/api/v1/runs`);
    expect(artifactUrl("run-abc123", "pin.glb")).toBe(
      `${window.location.origin}/api/v1/runs/run-abc123/artifacts/pin.glb`,
    );
  });

  it("refuses an absolute path, an absolute URL and a scheme", () => {
    expect(() => apiUrl("/api/v1/runs")).toThrow(/invalid_asset_path/);
    expect(() => apiUrl("https://elsewhere.example/api")).toThrow(/invalid_asset_path/);
    expect(artifactUrl("run-abc", "../secret")).toContain("..%2Fsecret");
  });
});

describe("evaluate response validation", () => {
  it("refuses a value the engine did not return as a finite number", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        json: async () => ({
          result: {
            result_id: "abc",
            execution: "completed",
            scenario: { angle_deg: 45, offset_mm: 0 },
            query: { minimum_distance_mm: "0.8", witness_points_mm: null, relation: "unknown" },
            constraints: [
              {
                verdict: "violated",
                measured_distance_mm: "0.8",
                threshold_mm: 1.5,
                reason_codes: [],
              },
            ],
            scope: { checked_pair: ["pin", "obstacle"], statement: "scope" },
          },
        }),
      })),
    );
    await expect(evaluatePose(45, 0)).rejects.toMatchObject({
      code: "invalid_response",
    } satisfies Partial<ApiError>);
  });
});