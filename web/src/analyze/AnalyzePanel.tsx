import { Alert } from "@cloudscape-design/components";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getCatalog, listRuns, type Catalog, type RunRow } from "../api/analyze";
import { ApiError } from "../api/client";
import { assetUrl } from "../lib/assetUrl";
import { LatticeError, parseLattice, type Lattice } from "../map/parseLattice";
import { TERMINAL_STATUSES, useRunSession } from "../session/useRunSession";
import type { ThemeMode } from "../theme/useTheme";
import { NewAnalysis } from "./NewAnalysis";
import { Results } from "./Results";
import { RunAnnouncer } from "./RunAnnouncer";
import { RunList } from "./RunList";
import { RunPanel } from "./RunPanel";

type CatalogState =
  | { kind: "loading" }
  | { kind: "error"; code: string; message: string }
  | { kind: "ready"; catalog: Catalog };

function messageOf(error: unknown): { code: string; message: string } {
  if (error instanceof ApiError) return { code: error.code, message: error.message };
  return { code: "request_failed", message: error instanceof Error ? error.message : String(error) };
}

export function AnalyzePanel({ theme }: { theme: ThemeMode }) {
  const [catalog, setCatalog] = useState<CatalogState>({ kind: "loading" });
  const [rows, setRows] = useState<RunRow[]>([]);
  const [rowsError, setRowsError] = useState<string | null>(null);
  const [lattice, setLattice] = useState<Lattice | null>(null);
  const [cancelling, setCancelling] = useState(false);
  // True from a press of Start until the run is over: the progress panel takes the focus only then.
  const startedHere = useRef(false);
  const [sceneError, setSceneError] = useState<{ code: string; message: string } | null>(null);

  const refreshRuns = useCallback(() => {
    listRuns()
      .then((list) => {
        setRows(list);
        setRowsError(null);
      })
      .catch((error: unknown) => setRowsError(messageOf(error).message));
  }, []);

  const session = useRunSession(refreshRuns);

  useEffect(() => {
    let cancelled = false;
    getCatalog()
      .then((loaded) => {
        if (!cancelled) setCatalog({ kind: "ready", catalog: loaded });
      })
      .catch((error: unknown) => {
        if (!cancelled) setCatalog({ kind: "error", ...messageOf(error) });
      });
    refreshRuns();
    return () => {
      cancelled = true;
    };
  }, [refreshRuns]);

  const status = session.status;
  const showing = session.starting || session.activeId !== null;
  const activeMechanism = session.activeStatus?.mechanism;
  const finished = status !== null && TERMINAL_STATUSES.has(status.status);
  // The progress panel shows while a run is being measured, and before its first status arrives. It
  // goes in the same render in which the status turns final, so the verdict does not move while its
  // findings load. A reader who opens another run from the list keeps the panel of the measured one.
  const pinResult = status?.mechanism === "rotating-pin" && status.status === "completed";

  useEffect(() => {
    if (!pinResult || lattice) return;
    let cancelled = false;
    fetch(assetUrl("data/lattice/lattice.json"))
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error(`HTTP ${response.status}`))))
      .then((raw) => {
        if (!cancelled) setLattice(parseLattice(raw));
      })
      .catch((error: unknown) => {
        if (error instanceof LatticeError || error instanceof Error) setLattice(null);
      });
    return () => {
      cancelled = true;
    };
  }, [pinResult, lattice]);

  useEffect(() => {
    if (!showing) {
      setCancelling(false);
      startedHere.current = false;
    }
  }, [showing]);

  // A run that is still going when the page opens belongs to the page again: its progress, its
  // Cancel button and the lock on Start come back.
  const { runId: shownRun, busy, open } = session;
  useEffect(() => {
    if (shownRun !== null || busy) return;
    const going = rows.find((entry) => !TERMINAL_STATUSES.has(entry.status));
    if (going) open(going.run_id);
  }, [rows, shownRun, busy, open]);

  const mechanisms = catalog.kind === "ready" ? catalog.catalog.mechanisms : [];
  const mechanismTitle = useMemo(
    () => mechanisms.find((entry) => entry.id === activeMechanism)?.title ?? activeMechanism ?? "",
    [mechanisms, activeMechanism],
  );

  return (
    <div className="analyze" data-view="analyze">
      <RunAnnouncer status={status} />
      {catalog.kind === "loading" && (
        <div role="status" className="scene-status">
          Loading the mechanism catalog...
        </div>
      )}
      {catalog.kind === "error" && (
        <div role="alert">
          <Alert type="error" header={`Cannot load the mechanisms: ${catalog.code}`}>
            {catalog.message}
          </Alert>
        </div>
      )}
      {catalog.kind === "ready" && (
        <NewAnalysis
          mechanisms={catalog.catalog.mechanisms}
          limits={catalog.catalog.limits}
          busy={session.busy}
          refusal={session.startError}
          onStart={(request) => {
            startedHere.current = true;
            void session.start(request);
          }}
        />
      )}
      {session.error && (
        <div role="alert">
          <Alert type="error" header={`Request failed: ${session.error.code}`}>
            {session.error.message}
          </Alert>
        </div>
      )}
      {sceneError && (
        <div role="alert">
          <Alert type="error" header={`Cannot show the 3D view: ${sceneError.code}`}>
            {sceneError.message}
          </Alert>
        </div>
      )}
      {showing && (
        <RunPanel
          status={session.activeStatus}
          mechanismTitle={mechanismTitle}
          elapsedSeconds={session.elapsedSeconds}
          cancelling={cancelling}
          takeFocus={startedHere.current}
          onCancel={() => {
            setCancelling(true);
            void session.cancel().then((sent) => {
              if (!sent) setCancelling(false);
            });
          }}
        />
      )}
      {status && finished && (
        <Results
          status={status}
          findings={session.findings}
          replay={session.replay}
          scene={session.scene}
          theme={theme}
          mechanism={mechanisms.find((entry) => entry.id === status.mechanism)}
          storedLattice={lattice}
          onReplay={() => void session.runReplay()}
          onSceneError={(code, message) => setSceneError({ code, message })}
        />
      )}
      <RunList
        rows={rows}
        mechanisms={mechanisms}
        selected={session.runId}
        error={rowsError}
        onOpen={(runId) => {
          setSceneError(null);
          session.open(runId);
        }}
      />
    </div>
  );
}
