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
  runId: string | null;
  status: RunStatus | null;
  findings: Findings | null;
  replay: ReplayResult | null;
  scene: SceneSource | null;
  error: SessionError | null;
  /** The refusal or failure of the last Start, shown beside the Start button. */
  startError: SessionError | null;
  /** True from the press of Start until the run reaches a terminal state. */
  busy: boolean;
  elapsedSeconds: number;
  start: (request: AnalysisRequest) => Promise<void>;
  cancel: () => Promise<void>;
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

/**
 * One run at a time: start it (or open a stored one), poll its status, and read its findings and
 * 3D scene once it completes. Everything shown comes from the API responses.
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
  const [busy, setBusy] = useState(false);
  const [elapsedSeconds, setElapsed] = useState(0);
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

  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const next = await getStatus(runId);
        if (cancelled) return;
        setStatus(next);
        if (!TERMINAL_STATUSES.has(next.status)) {
          timer = setTimeout(() => void poll(), POLL_MS);
          return;
        }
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
        setBusy(false);
        if (startedAt.current !== null) setElapsed((Date.now() - startedAt.current) / 1000);
        settled.current?.();
      } catch (caught) {
        if (cancelled) return;
        setError(describe(caught));
        setBusy(false);
      }
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [runId, nonce]);

  useEffect(() => {
    if (!busy) return;
    const timer = setInterval(() => {
      if (startedAt.current !== null) setElapsed((Date.now() - startedAt.current) / 1000);
    }, 250);
    return () => clearInterval(timer);
  }, [busy]);

  const start = useCallback(
    async (request: AnalysisRequest) => {
      reset();
      setBusy(true);
      setElapsed(0);
      startedAt.current = Date.now();
      try {
        const created = await createAssemblyRun(request);
        setRunId(created.run_id);
      } catch (caught) {
        setStartError(describe(caught));
        setBusy(false);
      }
    },
    [reset],
  );

  const cancel = useCallback(async () => {
    if (!runId) return;
    try {
      await cancelRun(runId);
    } catch (caught) {
      setError(describe(caught));
    }
  }, [runId]);

  const open = useCallback(
    (id: string) => {
      reset();
      startedAt.current = null;
      setBusy(false);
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
    setBusy(false);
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
    busy,
    elapsedSeconds,
    start,
    cancel,
    open,
    runReplay,
    clear,
  };
}
