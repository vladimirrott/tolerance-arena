import { Alert, Button, Header, SpaceBetween } from "@cloudscape-design/components";
import { useCallback, useEffect, useState } from "react";
import { formatNumber } from "../lib/formatNumber";
import { parseManifest, type Manifest } from "../manifest/parseManifest";
import { SceneCanvas } from "../scene/SceneCanvas";
import type { SceneApi } from "../scene/createScene";
import { useTheme } from "../theme/useTheme";
import {
  ANALYST_FILE,
  fetchRecorded,
  POSE_MANIFEST_FILE,
  recordedPieceUrl,
  SWEEP_FILE,
  VERIFY_FILE,
  type AnalystRecord,
  type SweepRecord,
  type VerifyRecord,
} from "./recorded";
import { INSTALL_URL, REPO_URL } from "./links";

interface Loaded {
  manifest: Manifest;
  verify: VerifyRecord;
  sweep: SweepRecord;
  analyst: AnalystRecord;
}

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; data: Loaded };

function mm(value: number): string {
  return `${formatNumber(value)} mm`;
}

export function DemoApp() {
  const theme = useTheme();
  const [state, setState] = useState<State>({ kind: "loading" });
  const [sceneApi, setSceneApi] = useState<SceneApi | null>(null);
  const [sceneError, setSceneError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const [rawManifest, verify, sweep, analyst] = await Promise.all([
          fetchRecorded(POSE_MANIFEST_FILE),
          fetchRecorded(VERIFY_FILE),
          fetchRecorded(SWEEP_FILE),
          fetchRecorded(ANALYST_FILE),
        ]);
        const manifest = parseManifest(rawManifest);
        if (!cancelled) {
          setState({
            kind: "ready",
            data: {
              manifest,
              verify: verify as VerifyRecord,
              sweep: sweep as SweepRecord,
              analyst: analyst as AnalystRecord,
            },
          });
        }
      } catch (caught) {
        if (!cancelled) {
          setState({
            kind: "error",
            message: caught instanceof Error ? caught.message : String(caught),
          });
        }
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  const onReady = useCallback((api: SceneApi | null) => setSceneApi(api), []);
  const onSceneError = useCallback((code: string, message: string) => {
    setSceneApi(null);
    setSceneError(`${code}: ${message}`);
  }, []);

  return (
    <main className="demo-shell">
      <Header
        variant="h1"
        description="A replay of kernel results recorded in this repository."
        actions={
          <SpaceBetween direction="horizontal" size="xs">
            <Button onClick={theme.toggle}>
              {theme.mode === "dark" ? "Use light theme" : "Use dark theme"}
            </Button>
            <Button onClick={() => sceneApi?.resetCamera()} disabled={!sceneApi}>
              Reset camera
            </Button>
          </SpaceBetween>
        }
      >
        ToleranceArena demo
      </Header>

      <aside role="note" aria-label="Recorded output notice" className="demo-note">
        <strong>Recorded kernel output.</strong> This page replays results that the real CAD kernel
        produced and the repository stores. It does not run a live verify, needs no API key and
        sends nothing to a server. To measure a pose yourself, run <code>arena verify</code> on your
        machine; the steps are in{" "}
        <a href={INSTALL_URL}>docs/install.md</a>. The source is at{" "}
        <a href={REPO_URL}>github.com/vladimirrott/tolerance-arena</a>.
      </aside>

      {state.kind === "loading" && (
        <div role="status" className="scene-status">
          Loading recorded results...
        </div>
      )}
      {state.kind === "error" && (
        <div role="alert">
          <Alert type="error" header="Cannot show the recording">
            {state.message}
          </Alert>
        </div>
      )}
      {sceneError && (
        <div role="alert">
          <Alert type="error" header="Cannot draw the pose">
            {sceneError}
          </Alert>
        </div>
      )}
      {state.kind === "ready" && <Recording data={state.data} theme={theme.mode} onReady={onReady} onSceneError={onSceneError} />}
    </main>
  );
}

interface RecordingProps {
  data: Loaded;
  theme: "dark" | "light";
  onReady: (api: SceneApi | null) => void;
  onSceneError: (code: string, message: string) => void;
}

function Recording({ data, theme, onReady, onSceneError }: RecordingProps) {
  const { verify, sweep, analyst, manifest } = data;
  const violated = verify.requirement_verdict === "violated";
  return (
    <SpaceBetween size="l">
      <div role="alert">
        <Alert
          type={violated ? "error" : "info"}
          header={`Requirement ${verify.requirement_verdict}: gap ${mm(verify.minimum_distance_mm)}`}
        >
          At {formatNumber(verify.scenario.angle_deg)} deg and {formatNumber(verify.scenario.offset_mm)} mm
          the pin and the obstacle are {mm(verify.minimum_distance_mm)} apart. The requirement is at
          least {mm(verify.minimum_clearance_mm)}. Reason: {verify.reason_codes.join(", ") || "none"}.
        </Alert>
      </div>
      <div className="scene-frame">
        <SceneCanvas
          manifest={manifest}
          pieceUrl={recordedPieceUrl}
          theme={theme}
          witnessPoints={verify.witness_points_mm}
          minimumClearanceMm={verify.minimum_clearance_mm}
          verdict={verify.requirement_verdict}
          storedGap={{ distanceMm: verify.minimum_distance_mm, resultId: VERIFY_FILE }}
          onReady={onReady}
          onError={onSceneError}
        />
      </div>
      <p className="panel-note">{verify.scope_statement}</p>

      <section className="panel" aria-label="Recorded sweep" tabIndex={0}>
        <h2>Recorded sweep</h2>
        <table className="demo-table" aria-label="Recorded sweep">
          <thead>
            <tr>
              <th scope="col">Angle (deg)</th>
              <th scope="col">Offset (mm)</th>
              <th scope="col">Gap (mm)</th>
              <th scope="col">Verdict</th>
            </tr>
          </thead>
          <tbody>
            {sweep.results.map((row) => (
              <tr key={`${row.scenario.angle_deg}/${row.scenario.offset_mm}`}>
                <td>{formatNumber(row.scenario.angle_deg)}</td>
                <td>{formatNumber(row.scenario.offset_mm)}</td>
                <td>{formatNumber(row.minimum_distance_mm)}</td>
                <td>{row.requirement_verdict}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="panel-note">
          Conclusion: {sweep.campaign_conclusion}. {sweep.scope_statement}
        </p>
      </section>

      <section className="panel" aria-label="Recorded analyst run" tabIndex={0}>
        <h2>Recorded analyst run</h2>
        <dl className="facts">
          <dt>What this is</dt>
          <dd>{analyst.label}</dd>
          <dt>Model</dt>
          <dd>{analyst.model_id}</dd>
          <dt>Recorded at</dt>
          <dd>{analyst.started_at}</dd>
          <dt>Outcome</dt>
          <dd>{analyst.outcome}</dd>
          <dt>Scope</dt>
          <dd>{analyst.outcome_scope}</dd>
        </dl>
        <p className="panel-note">{analyst.analysis.summary}</p>
        <p className="panel-note">{analyst.comparison.note}</p>
      </section>
    </SpaceBetween>
  );
}
