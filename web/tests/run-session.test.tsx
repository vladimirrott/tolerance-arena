import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AnalysisRequest } from "../src/api/analyze";
import { ApiError, type RunStatus } from "../src/api/client";

const api = vi.hoisted(() => ({
  getStatus: vi.fn(),
  getFindings: vi.fn(),
  fetchRunManifest: vi.fn(),
  createAssemblyRun: vi.fn(),
  cancelRun: vi.fn(),
}));

vi.mock("../src/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/api/client")>()),
  getStatus: api.getStatus,
  getFindings: api.getFindings,
  fetchRunManifest: api.fetchRunManifest,
}));
vi.mock("../src/api/analyze", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/api/analyze")>()),
  createAssemblyRun: api.createAssemblyRun,
  cancelRun: api.cancelRun,
}));

import { POLL_RETRIES, useRunSession } from "../src/session/useRunSession";

const REQUEST = { mechanism: "latch-hook", analysis: "search", budget: 300, seed: 7 } as unknown as AnalysisRequest;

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
    progress: { measured: 0, planned: null, budget: 300 },
    summary: null,
    request: {},
    created_at: null,
    error: null,
    mesh_error: null,
    ...overrides,
  };
}

const networkError = () => new ApiError(0, "network_error", "Failed to fetch");

/** Answers each run id from a queue of replies; the last reply repeats. A reply that is an Error rejects. */
function reply(runId: string, ...replies: (RunStatus | Error)[]) {
  const queue = [...replies];
  return (id: string): Promise<RunStatus> | undefined => {
    if (id !== runId) return undefined;
    const next = (queue.length > 1 ? queue.shift() : queue[0]) as RunStatus | Error;
    return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
  };
}

function answer(...handlers: ((id: string) => Promise<RunStatus> | undefined)[]) {
  api.getStatus.mockImplementation((id: string) => {
    for (const handler of handlers) {
      const result = handler(id);
      if (result !== undefined) return result;
    }
    return Promise.reject(new Error(`unexpected poll of ${id}`));
  });
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("useRunSession", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-04T10:00:10Z"));
    for (const mock of Object.values(api)) mock.mockReset();
    api.getFindings.mockResolvedValue({ findings: [], focus: null });
    api.createAssemblyRun.mockResolvedValue({ run_id: "run-a" });
    api.cancelRun.mockResolvedValue(undefined);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  async function startRun(onSettled?: () => void) {
    const hook = renderHook(() => useRunSession(onSettled));
    await act(async () => {
      await hook.result.current.start(REQUEST);
    });
    await advance(0);
    return hook;
  }

  describe("a status poll that fails", () => {
    it("is tried again, and the run stays active with no error", async () => {
      answer(
        reply("run-a", status("run-a"), networkError(), status("run-a", { progress: { measured: 7, planned: null, budget: 300 } })),
      );
      const { result } = await startRun();
      expect(result.current.activeStatus?.progress?.measured).toBe(0);
      await advance(400 + 500);
      expect(api.getStatus).toHaveBeenCalledTimes(3);
      expect(result.current.error).toBeNull();
      expect(result.current.busy).toBe(true);
      expect(result.current.activeStatus?.progress?.measured).toBe(7);
    });

    it("gives up after the bounded number of tries, shows the error and frees Start", async () => {
      answer(reply("run-a", status("run-a"), networkError()));
      const { result } = await startRun();
      await advance(60_000);
      expect(api.getStatus).toHaveBeenCalledTimes(1 + POLL_RETRIES + 1);
      expect(result.current.error?.code).toBe("network_error");
      expect(result.current.error?.message).toContain("run-a");
      expect(result.current.busy).toBe(false);
      expect(result.current.activeStatus).toBeNull();
      // Nothing keeps polling once the session has given up.
      await advance(60_000);
      expect(api.getStatus).toHaveBeenCalledTimes(1 + POLL_RETRIES + 1);
    });

    it("is not tried again when the server refuses it", async () => {
      answer(reply("run-a", new ApiError(404, "unknown_run", "no such run")));
      const { result } = await startRun();
      expect(api.getStatus).toHaveBeenCalledTimes(1);
      expect(result.current.error?.code).toBe("unknown_run");
      expect(result.current.busy).toBe(false);
    });

    it("is tried again after a server error, which is as transient as a lost connection", async () => {
      answer(reply("run-a", status("run-a"), new ApiError(503, "unavailable", "busy"), status("run-a", { status: "completed", conclusion: "no_failure_found" })));
      const { result } = await startRun();
      await advance(400 + 500 + 10);
      expect(result.current.error).toBeNull();
      expect(result.current.status?.status).toBe("completed");
      expect(result.current.busy).toBe(false);
    });
  });

  describe("a running run", () => {
    it("is found again when it is opened, with the time since the server created it", async () => {
      answer(reply("run-x", status("run-x", { created_at: "2026-12-04T10:00:00Z" })));
      const hook = renderHook(() => useRunSession());
      act(() => hook.result.current.open("run-x"));
      await advance(0);
      expect(hook.result.current.busy).toBe(true);
      expect(hook.result.current.activeId).toBe("run-x");
      expect(hook.result.current.activeStatus?.run_id).toBe("run-x");
      // The clock shows the time since creation at once, not zero until the first tick.
      expect(hook.result.current.elapsedSeconds).toBeGreaterThanOrEqual(10);
      await advance(1000);
      expect(hook.result.current.elapsedSeconds).toBeGreaterThanOrEqual(11);
    });

    it("stays active, and can be cancelled, while a finished run is opened", async () => {
      const settled = vi.fn();
      answer(
        reply("run-a", status("run-a")),
        reply("run-b", status("run-b", { status: "completed", conclusion: "no_failure_found" })),
      );
      const { result } = await startRun(settled);
      act(() => result.current.open("run-b"));
      await advance(0);
      expect(result.current.status?.run_id).toBe("run-b");
      expect(result.current.busy).toBe(true);
      expect(result.current.activeStatus?.run_id).toBe("run-a");
      const polled = api.getStatus.mock.calls.length;
      await advance(1000);
      expect(api.getStatus.mock.calls.length).toBeGreaterThan(polled);

      await act(async () => {
        expect(await result.current.cancel()).toBe(true);
      });
      expect(api.cancelRun).toHaveBeenCalledWith("run-a");

      answer(reply("run-a", status("run-a", { status: "cancelled" })), reply("run-b", status("run-b", { status: "completed" })));
      await advance(1000);
      expect(result.current.busy).toBe(false);
      expect(result.current.activeStatus).toBeNull();
      expect(settled).toHaveBeenCalled();
      expect(result.current.status?.run_id).toBe("run-b");
    });

    it("reports a Cancel that failed, so the page can offer it again", async () => {
      answer(reply("run-a", status("run-a")));
      const { result } = await startRun();
      api.cancelRun.mockRejectedValue(networkError());
      await act(async () => {
        expect(await result.current.cancel()).toBe(false);
      });
      expect(result.current.error?.code).toBe("network_error");
      expect(result.current.busy).toBe(true);
    });
  });

  it("keeps Start disabled until the findings of a finished run have loaded", async () => {
    let release: (value: unknown) => void = () => {};
    api.getFindings.mockReturnValue(new Promise((resolve) => (release = resolve)));
    answer(reply("run-a", status("run-a", { status: "completed", conclusion: "no_failure_found" })));
    const { result } = await startRun();
    expect(result.current.status?.status).toBe("completed");
    expect(result.current.activeStatus).toBeNull();
    expect(result.current.busy).toBe(true);
    await act(async () => release({ findings: [], focus: null }));
    expect(result.current.busy).toBe(false);
  });
});
