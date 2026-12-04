import { useCallback, useEffect, useRef, useState } from "react";
import { cancelRun, createAssemblyRun, type AnalysisRequest } from "../api/analyze";
import {
  ApiError,
  artifactUrl,
  fetchRunManifest,
  getFindings,
  getStatus,
  replayRun,
  type Findings,
  type ReplayResult,
  type RunStatus,
} from "../api/client";
import type { Manifest } from "../manifest/parseManifest";

export const TERMINAL_STATUSES: ReadonlySet<string> = new Set([
  "completed",
  "cancelled",
  "failed",
  "interrupted",
]);

export interface SceneSource {
  manifest: Manifest;
  pieceUrl: (fileName: string) => string;
  label: string;
}

export interface SessionError {
  code: string;
  message: string;
}

export interface RunSession {
  /** The run on screen: the one that was started, found again or opened from the list. */
  runId: string | null;
  status: RunStatus | null;
  findings: Findings | null;
  replay: ReplayResult | null;
  scene: SceneSource | null;
  error: SessionError | null;
  /** The refusal or failure of the last Start, shown beside the Start button. */
  startError: SessionError | null;
  /** The run that is being measured now, which is not always the one on screen. */
  activeId: string | null;
  activeStatus: RunStatus | null;
  /** True from the press of Start until the server has created the run. */
  starting: boolean;
  /** True while a run is being measured or its results are loading: Start stays off. */
  busy: boolean;
  elapsedSeconds: number;
  start: (request: AnalysisRequest) => Promise<void>;
  /** Cancels the active run. False when the request failed, and the error says why. */
  cancel: () => Promise<boolean>;
  open: (runId: string) => void;
  runReplay: () => Promise<void>;
  clear: () => void;
}

function describe(error: unknown): SessionError {
  if (error instanceof ApiError) return { code: error.code, message: error.message };
  if (error instanceof Error) {
    const code = (error as Error & { code?: unknown }).code;
    return { code: typeof code === "string" ? code : "request_failed", message: error.message };
  }
  return { code: "request_failed", message: String(error) };
}

const POLL_MS = 400;
/** Tries of one status poll after its first failure, with 0.5, 1, 2, 3 and 3 s between them. */
export const POLL_RETRIES = 4;
const RETRY_FIRST_MS = 500;
const RETRY_CAP_MS = 3000;

/** A lost connection or a server error may pass; a refusal (a run that does not exist) will not. */
function transient(error: unknown): boolean {
  return error instanceof ApiError && (error.code === "network_error" || error.status >= 500);
}

function lostContact(runId: string, error: unknown): SessionError {
  const cause = describe(error);
  if (!transient(error)) return cause;
  return {
    code: cause.code,
    message: `Lost contact with run ${runId}: ${cause.message}. The run may still be going on the server: open it from the list below.`,
  };
}

/**
 * One status poll that tries again after a failed request that may pass, a bounded number of
 * times. `wait` sleeps and `alive` says whether anyone still wants the answer.
 */
async function statusWithRetry(
  runId: string,
  alive: () => boolean,
  wait: (ms: number) => Promise<void>,
): Promise<RunStatus> {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await getStatus(runId);
    } catch (caught) {
      if (!transient(caught) || attempt >= POLL_RETRIES || !alive()) throw caught;
      await wait(Math.min(RETRY_FIRST_MS * 2 ** attempt, RETRY_CAP_MS));
      if (!alive()) throw caught;
    }
  }
}

/** A sleep whose timers all stop when the effect that made it ends. */
function timerSet() {
  const timers = new Set<ReturnType<typeof setTimeout>>();
  const later = (action: () => void, ms: number) => {
    const timer = setTimeout(() => {
      timers.delete(timer);
      action();
    }, ms);
    timers.add(timer);
  };
  return {
    later,
    wait: (ms: number) => new Promise<void>((resolve) => later(resolve, ms)),
    stop: () => {
      for (const timer of timers) clearTimeout(timer);
      timers.clear();
    },
  };
}

/**
 * The run on screen, and the run being measured. They are the same run until the reader opens
 * another one from the list; the measured run keeps its progress and its Cancel button, and Start
 * stays off, until the server says it has ended. Everything shown comes from the API responses.
 */
export function useRunSession(onSettled?: () => void): RunSession {
  const [runId, setRunId] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const [status, setStatus] = useState<RunStatus | null>(null);
  const [findings, setFindings] = useState<Findings | null>(null);
  const [replay, setReplay] = useState<ReplayResult | null>(null);
  const [scene, setScene] = useState<SceneSource | null>(null);
  const [error, setError] = useState<SessionError | null>(null);
  const [startError, setStartError] = useState<SessionError | null>(null);
  const [starting, setStarting] = useState(false);
  const [settling, setSettling] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [activeStatus, setActiveStatus] = useState<RunStatus | null>(null);
  const [elapsedSeconds, setElapsed] = useState(0);
  const activeRef = useRef<string | null>(null);
  const startedAt = useRef<number | null>(null);
  const settled = useRef(onSettled);
  settled.current = onSettled;

  const reset = useCallback(() => {
    setStatus(null);
    setFindings(null);
    setReplay(null);
    setScene(null);
    setError(null);
    setStartError(null);
  }, []);

  /** The run that the server is measuring is the active one; a run found already running is taken over. */
  const follow = useCallback((next: RunStatus) => {
    if (activeRef.current === null) {
      const created = next.created_at === null ? Number.NaN : Date.parse(next.created_at);
      startedAt.current = Number.isFinite(created) ? created : Date.now();
      setElapsed(Math.max(0, (Date.now() - startedAt.current) / 1000));
      activeRef.current = next.run_id;
      setActiveId(next.run_id);
    }
    if (activeRef.current === next.run_id) setActiveStatus(next);
  }, []);

  /** The active run has ended or cannot be followed: its panel goes and Start comes back. */
  const release = useCallback((id: string): boolean => {
    if (activeRef.current !== id) return false;
    activeRef.current = null;
    setActiveId(null);
    setActiveStatus(null);
    if (startedAt.current !== null) setElapsed((Date.now() - startedAt.current) / 1000);
    return true;
  }, []);

  // The run on screen: poll it while it runs, then read its findings and its 3D scene.
  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    const timers = timerSet();
    const poll = async () => {
      let wasActive = false;
      try {
        const next = await statusWithRetry(runId, () => !cancelled, timers.wait);
        if (cancelled) return;
        setStatus(next);
        if (!TERMINAL_STATUSES.has(next.status)) {
          follow(next);
          timers.later(() => void poll(), POLL_MS);
          return;
        }
        // The panel of the run and its verdict change in one render, so the page does not jump.
        wasActive = release(runId);
        if (wasActive) setSettling(true);
        if (next.status === "completed") {
          const found = await getFindings(runId);
          if (cancelled) return;
          setFindings(found);
          if (next.artifacts.includes("mesh-manifest.json")) {
            const manifest = await fetchRunManifest(runId);
            if (cancelled) return;
            setScene({
              manifest,
              pieceUrl: (fileName: string) => artifactUrl(runId, fileName),
              label: `Run ${runId}`,
            });
          }
        }
      } catch (caught) {
        if (cancelled) return;
        setError(lostContact(runId, caught));
        release(runId);
      } finally {
        if (wasActive) {
          setSettling(false);
          settled.current?.();
        }
      }
    };
    void poll();
    return () => {
      cancelled = true;
      timers.stop();
    };
  }, [runId, nonce, follow, release]);

  // The active run when it is not the one on screen: poll its status so its progress stays true.
  useEffect(() => {
    if (!activeId || activeId === runId) return;
    let cancelled = false;
    const timers = timerSet();
    const poll = async () => {
      try {
        const next = await statusWithRetry(activeId, () => !cancelled, timers.wait);
        if (cancelled) return;
        if (!TERMINAL_STATUSES.has(next.status)) {
          setActiveStatus(next);
          timers.later(() => void poll(), POLL_MS);
          return;
        }
        release(activeId);
        settled.current?.();
      } catch (caught) {
        if (cancelled) return;
        setError(lostContact(activeId, caught));
        release(activeId);
      }
    };
    void poll();
    return () => {
      cancelled = true;
      timers.stop();
    };
  }, [activeId, runId, release]);

  const ticking = starting || activeId !== null;
  useEffect(() => {
    if (!ticking) return;
    const timer = setInterval(() => {
      if (startedAt.current !== null) setElapsed((Date.now() - startedAt.current) / 1000);
    }, 250);
    return () => clearInterval(timer);
  }, [ticking]);

  const start = useCallback(
    async (request: AnalysisRequest) => {
      reset();
      setStarting(true);
      setElapsed(0);
      startedAt.current = Date.now();
      try {
        const created = await createAssemblyRun(request);
        activeRef.current = created.run_id;
        setActiveId(created.run_id);
        setRunId(created.run_id);
      } catch (caught) {
        setStartError(describe(caught));
      } finally {
        setStarting(false);
      }
    },
    [reset],
  );

  const cancel = useCallback(async (): Promise<boolean> => {
    const id = activeRef.current;
    if (!id) return false;
    try {
      await cancelRun(id);
      return true;
    } catch (caught) {
      setError(describe(caught));
      return false;
    }
  }, []);

  const open = useCallback(
    (id: string) => {
      reset();
      setRunId(id);
      setNonce((value) => value + 1);
    },
    [reset],
  );

  const runReplay = useCallback(async () => {
    if (!runId) return;
    setError(null);
    try {
      setReplay(await replayRun(runId));
    } catch (caught) {
      setError(describe(caught));
    }
  }, [runId]);

  const clear = useCallback(() => {
    setRunId(null);
    reset();
  }, [reset]);

  return {
    runId,
    status,
    findings,
    replay,
    scene,
    error,
    startError,
    activeId,
    activeStatus,
    starting,
    busy: starting || settling || activeId !== null,
    elapsedSeconds,
    start,
    cancel,
    open,
    runReplay,
    clear,
  };
}
