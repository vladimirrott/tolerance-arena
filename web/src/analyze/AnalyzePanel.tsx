import { Alert } from "@cloudscape-design/components";
import { useCallback, useEffect, useMemo, useState } from "react";
import { getCatalog, listRuns, type Catalog, type RunRow } from "../api/analyze";
import { ApiError } from "../api/client";
import { assetUrl } from "../lib/assetUrl";
import { LatticeError, parseLattice, type Lattice } from "../map/parseLattice";
import { TERMINAL_STATUSES, useRunSession } from "../session/useRunSession";
import type { ThemeMode } from "../theme/useTheme";
import { NewAnalysis } from "./NewAnalysis";
import { Results } from "./Results";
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
  const active = status !== null && !TERMINAL_STATUSES.has(status.status);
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
    if (!active) setCancelling(false);
  }, [active]);

  const mechanisms = catalog.kind === "ready" ? catalog.catalog.mechanisms : [];
  const mechanismTitle = useMemo(
    () => mechanisms.find((entry) => entry.id === status?.mechanism)?.title ?? status?.mechanism ?? "",
    [mechanisms, status?.mechanism],
  );

  return (
    <div className="analyze" data-view="analyze">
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
          busy={session.busy || active}
          refusal={session.startError}
          onStart={(request) => void session.start(request)}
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
      {(session.busy || active) && (
        <RunPanel
          status={status}
          mechanismTitle={mechanismTitle}
          elapsedSeconds={session.elapsedSeconds}
          cancelling={cancelling}
          onCancel={() => {
            setCancelling(true);
            void session.cancel();
          }}
        />
      )}
      {status && !active && (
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
