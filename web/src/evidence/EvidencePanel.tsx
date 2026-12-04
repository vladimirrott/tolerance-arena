import { Alert, Button, SpaceBetween } from "@cloudscape-design/components";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  artifactUrl,
  createRun,
  fetchRunManifest,
  getFindings,
  getStatus,
  replayRun,
  type Finding,
  type Findings,
  type ReplayResult,
  type RunStatus,
} from "../api/client";
import { assetUrl } from "../lib/assetUrl";
import { formatNumber } from "../lib/formatNumber";
import { poseDirectory } from "../lib/poseDirectory";
import { ManifestError, parseManifest, type Manifest } from "../manifest/parseManifest";
import { AssemblyPanels } from "../panels/AssemblyPanels";
import { SceneCanvas } from "../scene/SceneCanvas";
import type { SceneApi } from "../scene/createScene";
import type { Point3 } from "../scene/placePiece";
import { Scrubber, handoffFindingToScene, noteInputModality, type Pose } from "../scrub";
import { findFailingCell } from "../map/failingPose";
import { GapMap } from "../map/GapMap";
import { LatticeError, parseLattice, type Lattice, type Verdict } from "../map/parseLattice";
import { PiecePanel } from "../panels/PiecePanel";
import { buildGapRibbon, gapLengthM, IDENTITY_MATRIX } from "../scene/witness";
import type { ThemeMode } from "../theme/useTheme";

type ViewState =
  | { kind: "loading" }
  | { kind: "error"; code: string; message: string }
  | { kind: "ready"; manifest: Manifest; directory: string };

type SceneSource = {
  manifest: Manifest;
  pieceUrl: (fileName: string) => string;
  label: string;
};

const TERMINAL = new Set(["completed", "cancelled", "failed", "interrupted"]);

class LoadError extends Error {
  readonly code: string;

  constructor(code: string, message: string) {
    super(message);
    this.name = "LoadError";
    this.code = code;
  }
}

function describeError(error: unknown): { code: string; message: string } {
  if (error instanceof ManifestError) {
    return { code: error.code, message: error.detail };
  }
  if (error instanceof ApiError) {
    return { code: error.code, message: error.message };
  }
  if (error instanceof Error) {
    const code = (error as Error & { code?: unknown }).code;
    return {
      code: typeof code === "string" ? code : "manifest_unavailable",
      message: error.message,
    };
  }
  return { code: "manifest_unavailable", message: String(error) };
}

function value(value: number | null, unit: string): string {
  return value === null ? "none" : `${formatNumber(value)} ${unit}`;
}

/** Round a millimetre value to the same display precision the gap ribbon and the stored gap
 * share, so a float-noise mismatch between the two never shows as a difference on screen. */
function roundDisplay(mm: number): number {
  return Math.round(mm * 10000) / 10000;
}

function verdictLabel(verdict: string | null): string {
  return verdict ?? "none";
}

/**
 * The stored-pose explorer: the built-in pin with a live scrubber and its stored lattice, and any
 * exported pose directory named in the address (`?pose=`). It keeps the measurements of the first
 * viewer; the Analyze view is the way to start a new analysis.
 */
export function EvidencePanel({ theme: themeMode }: { theme: ThemeMode }) {
  const [state, setState] = useState<ViewState>({ kind: "loading" });
  const [sceneApi, setSceneApi] = useState<SceneApi | null>(null);
  const [scene, setScene] = useState<SceneSource | null>(null);
  const [angle, setAngle] = useState("0");
  const [offset, setOffset] = useState("0");
  const [runId, setRunId] = useState<string | null>(null);
  const [runStatus, setRunStatus] = useState<RunStatus | null>(null);
  const [findings, setFindings] = useState<Findings | null>(null);
  const [replay, setReplay] = useState<ReplayResult | null>(null);
  const [witness, setWitness] = useState<readonly Point3[] | null>(null);
  const [lattice, setLattice] = useState<Lattice | null>(null);
  const [latticeError, setLatticeError] = useState<{ code: string; message: string } | null>(
    null,
  );
  const [pieceVisibility, setPieceVisibility] = useState<Record<string, boolean>>({});
  const [isolatedPiece, setIsolatedPiece] = useState<string | null>(null);
  const [jumpPose, setJumpPose] = useState<Pose | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState<{ code: string; message: string } | null>(null);
  const startedAt = useRef<number | null>(null);

  useEffect(() => noteInputModality(), []);

  useEffect(() => {
    if (findings && findings.findings.length > 0) handoffFindingToScene();
  }, [findings]);

  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const directory = poseDirectory(window.location.search);
        const response = await fetch(assetUrl(`${directory}/manifest.json`));
        if (!response.ok) {
          throw new LoadError(
            "manifest_unavailable",
            `${directory}/manifest.json returned HTTP ${response.status}`,
          );
        }
        let raw: unknown;
        try {
          raw = await response.json();
        } catch {
          throw new LoadError("manifest_invalid_json", "the manifest is not valid JSON");
        }
        const manifest = parseManifest(raw);
        if (!cancelled) {
          setState({ kind: "ready", manifest, directory });
          setScene({
            manifest,
            pieceUrl: (fileName: string) => assetUrl(`${directory}/${fileName}`),
            label: "Exported sample pose",
          });
        }
      } catch (caught) {
        if (!cancelled) setState({ kind: "error", ...describeError(caught) });
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    const loadLattice = async () => {
      try {
        poseDirectory(window.location.search);
      } catch {
        return; // the manifest effect names the refused pose; nothing is fetched for it
      }
      try {
        const response = await fetch(assetUrl("data/lattice/lattice.json"));
        if (!response.ok) {
          throw new LoadError("lattice_unavailable", `HTTP ${response.status}`);
        }
        const raw = await response.json();
        const parsed = parseLattice(raw);
        if (!cancelled) setLattice(parsed);
      } catch (caught) {
        if (!cancelled) setLatticeError(describeError(caught));
      }
    };
    void loadLattice();
    return () => {
      cancelled = true;
    };
  }, []);

  const onPieceVisibilityChange = useCallback((name: string, visible: boolean) => {
    setPieceVisibility((previous) => ({ ...previous, [name]: visible }));
  }, []);
  const onIsolateChange = useCallback((name: string | null) => setIsolatedPiece(name), []);
  const onGapMapCellSelect = useCallback((pose: Pose) => setJumpPose({ ...pose }), []);

  const onReady = useCallback((api: SceneApi | null) => setSceneApi(api), []);
  const onSceneError = useCallback((code: string, message: string) => {
    setSceneApi(null);
    setScene(null);
    setState({ kind: "error", code, message });
  }, []);

  const loadRunScene = useCallback(async (status: RunStatus) => {
    if (!status.artifacts.includes("mesh-manifest.json")) return;
    const manifest = await fetchRunManifest(status.run_id);
    setScene({
      manifest,
      pieceUrl: (fileName: string) => artifactUrl(status.run_id, fileName),
      label: `Run ${status.run_id}`,
    });
  }, []);

  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const poll = async () => {
      try {
        const status = await getStatus(runId);
        if (cancelled) return;
        setRunStatus(status);
        if (TERMINAL.has(status.status)) {
          if (status.status === "completed") {
            const found = await getFindings(runId);
            if (cancelled) return;
            setFindings(found);
            const first: Finding | undefined = found.findings[0];
            setWitness(first?.witness_points_mm ?? null);
            await loadRunScene(status);
          } else if (status.error) {
            setError({ code: status.error.code, message: status.error.message });
          }
          setBusy(false);
          if (startedAt.current !== null) {
            setElapsed((Date.now() - startedAt.current) / 1000);
          }
          return;
        }
        timer = setTimeout(() => void poll(), 250);
      } catch (caught) {
        if (cancelled) return;
        setError(describeError(caught));
        setBusy(false);
      }
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [runId, loadRunScene]);

  useEffect(() => {
    sceneApi?.setPieceVisibility(pieceVisibility, isolatedPiece);
  }, [sceneApi, pieceVisibility, isolatedPiece]);

  const manifest = scene?.manifest ?? null;
  const firstFinding: Finding | undefined = findings?.findings[0];
  const failingCell = useMemo(() => (lattice ? findFailingCell(lattice) : null), [lattice]);

  /**
   * The pair of witness points the gap ribbon draws, picked from a live run's finding when one
   * exists (CAD millimetres, the manifest matrix), or from the stored lattice's failing pose
   * otherwise (the lattice's own view-frame points, no manifest matrix). Neither source is
   * computed; both are read as stored.
   */
  const activeGapSource = useMemo(() => {
    if (witness && witness.length === 2 && firstFinding && manifest) {
      return {
        a: witness[0],
        b: witness[1],
        verdict: firstFinding.verdict as Verdict,
        gapMm: firstFinding.distance_mm,
        matrix: manifest.cadToView,
        fromRun: true as const,
      };
    }
    if (failingCell && failingCell.witnessPointsViewM) {
      const [a, b] = failingCell.witnessPointsViewM;
      return {
        a,
        b,
        verdict: failingCell.verdict,
        gapMm: failingCell.gapMm,
        matrix: IDENTITY_MATRIX,
        fromRun: false as const,
      };
    }
    return null;
  }, [witness, firstFinding, manifest, failingCell]);

  const ribbonLengthMm = useMemo(() => {
    if (!activeGapSource) return null;
    return roundDisplay(gapLengthM(activeGapSource.a, activeGapSource.b, activeGapSource.matrix) * 1000);
  }, [activeGapSource]);

  useEffect(() => {
    if (!sceneApi) return;
    if (!activeGapSource) {
      sceneApi.clearGapRibbon();
      return;
    }
    if (activeGapSource.fromRun) {
      sceneApi.setGapRibbon(activeGapSource.a, activeGapSource.b, activeGapSource.verdict);
    } else {
      sceneApi.setGapRibbonFromViewPoints(activeGapSource.a, activeGapSource.b, activeGapSource.verdict);
    }
  }, [sceneApi, activeGapSource]);

  useEffect(() => {
    if (!sceneApi || !lattice || !failingCell) return;
    sceneApi.setOrbitPath(lattice.cells, failingCell.offsetMm);
  }, [sceneApi, lattice, failingCell]);

  useEffect(() => {
    if (!busy || startedAt.current === null) return;
    const timer = setInterval(() => {
      if (startedAt.current !== null) {
        setElapsed((Date.now() - startedAt.current) / 1000);
      }
    }, 200);
    return () => clearInterval(timer);
  }, [busy]);

  const startRun = useCallback(async () => {
    const angleDeg = Number(angle);
    const offsetMm = Number(offset);
    if (angle.trim() === "" || offset.trim() === "" || !Number.isFinite(angleDeg)) {
      setError({ code: "invalid_pose", message: "angle and offset must be finite numbers" });
      return;
    }
    if (!Number.isFinite(offsetMm)) {
      setError({ code: "invalid_pose", message: "angle and offset must be finite numbers" });
      return;
    }
    setError(null);
    setFindings(null);
    setReplay(null);
    setWitness(null);
    setRunStatus(null);
    setBusy(true);
    setElapsed(0);
    startedAt.current = Date.now();
    try {
      const created = await createRun(angleDeg, offsetMm);
      setRunId(created.run_id);
    } catch (caught) {
      setError(describeError(caught));
      setBusy(false);
    }
  }, [angle, offset]);

  const runReplay = useCallback(async () => {
    if (!runId) return;
    setError(null);
    try {
      setReplay(await replayRun(runId));
    } catch (caught) {
      setError(describeError(caught));
    }
  }, [runId]);

  const pose = manifest?.pose;
  const artifactNames = runStatus?.artifacts ?? [];
  const fixture = runStatus?.fixture ?? null;
  const assembly = manifest?.assembly;

  const statusLine = useMemo(() => {
    if (!runStatus) return "No run yet";
    return `Run ${runStatus.run_id}: ${runStatus.status}`;
  }, [runStatus]);

  return (
    <div className="explore">
      <p className="panel-note explore-note">
        Stored poses of the built-in pin and exported pose directories. The viewer draws the API
        result and never computes a verdict.
      </p>
            <SpaceBetween size="l">
              {state.kind === "loading" && (
                <div role="status" className="scene-status">
                  Loading manifest...
                </div>
              )}
              {state.kind === "error" && (
                <div role="alert">
                  <Alert type="error" header={`Cannot show the pose: ${state.code}`}>
                    {state.message}
                  </Alert>
                </div>
              )}
              {error && (
                <div role="alert">
                  <Alert type="error" header={`Request failed: ${error.code}`}>
                    {error.message}
                  </Alert>
                </div>
              )}

              <div className="panel">
                <h2>Run a fixture pose</h2>
                <div className="run-controls">
                  <label>
                    Angle (deg)
                    <input
                      aria-label="Angle (deg)"
                      inputMode="decimal"
                      value={angle}
                      onChange={(event) => setAngle(event.target.value)}
                    />
                  </label>
                  <label>
                    Offset (mm)
                    <input
                      aria-label="Offset (mm)"
                      inputMode="decimal"
                      value={offset}
                      onChange={(event) => setOffset(event.target.value)}
                    />
                  </label>
                  <Button variant="primary" onClick={() => void startRun()} disabled={busy}>
                    {busy ? "Running..." : "Run verification"}
                  </Button>
                  <Button onClick={() => void runReplay()} disabled={!runId || busy}>
                    Replay run
                  </Button>
                </div>
                <div className="status-line" role="status">
                  {statusLine}
                  {busy ? ` (elapsed ${elapsed.toFixed(1)} s)` : ""}
                </div>
              </div>

              <Scrubber
                jumpTo={jumpPose}
                onPoseChange={({ angleDeg, offsetMm }) => {
                  setAngle(String(angleDeg));
                  setOffset(String(offsetMm));
                }}
              />

              <section className="panel" tabIndex={0} aria-label="Units and bounds inspector">
                <h2>Units and bounds</h2>
                {fixture ? (
                  <dl className="facts">
                    <dt>Fixture</dt>
                    <dd>{fixture.name}</dd>
                    <dt>Checked pair</dt>
                    <dd>{fixture.checked_pair.join(" / ")}</dd>
                    <dt>Angle bounds</dt>
                    <dd>
                      {fixture.angle_bounds_deg[0]} to {fixture.angle_bounds_deg[1]} deg
                    </dd>
                    <dt>Offset bounds</dt>
                    <dd>
                      {fixture.offset_bounds_mm[0]} to {fixture.offset_bounds_mm[1]} mm
                    </dd>
                    <dt>Minimum clearance</dt>
                    <dd>{fixture.minimum_clearance_mm} mm</dd>
                    <dt>Kernel/oracle tolerance</dt>
                    <dd>{fixture.oracle_tolerance_mm} mm</dd>
                    <dt>Ambiguity band</dt>
                    <dd>{fixture.ambiguity_band_mm} mm</dd>
                    <dt>Units</dt>
                    <dd>
                      length {fixture.length_unit}, angle {fixture.angle_unit}
                    </dd>
                  </dl>
                ) : (
                  <p>Bounds: none. Start a run to read the fixture units and bounds.</p>
                )}
              </section>

              {manifest && (
                <>
                  <div className="pose-line">
                    {assembly ? (
                      <>
                        <span>Assembly: {assembly.assemblyId}</span>
                        <span>
                          Pose: q = {formatNumber(assembly.joint.q)} {assembly.joint.unit}, delta ={" "}
                          {formatNumber(assembly.deviation.deltaMm)} mm
                        </span>
                      </>
                    ) : (
                      <>
                        <span>Fixture: {pose?.fixture ?? "none"}</span>
                        <span>
                          Pose:{" "}
                          {pose
                            ? `${value(pose.angleDeg, "deg")}, ${value(pose.offsetMm, "mm")}`
                            : "none"}
                        </span>
                      </>
                    )}
                    <span>View unit: {manifest.viewFrame.unit}</span>
                    <span>Scene: {scene?.label ?? "none"}</span>
                  </div>
                  <div className="scene-frame">
                    <div className="scene-tools">
                      <Button onClick={() => sceneApi?.resetCamera()} disabled={!sceneApi}>
                        Reset camera
                      </Button>
                    </div>
                    <SceneCanvas
                      manifest={manifest}
                      pieceUrl={scene?.pieceUrl ?? (() => "")}
                      theme={themeMode}
                      witnessPoints={witness}
                      minimumClearanceMm={fixture?.minimum_clearance_mm ?? null}
                      verdict={firstFinding?.verdict ?? null}
                      storedGap={
                        firstFinding
                          ? {
                              distanceMm: firstFinding.distance_mm,
                              resultId: firstFinding.result_id,
                              requirementMm: fixture?.minimum_clearance_mm ?? null,
                            }
                          : null
                      }
                      workbench
                      onReady={onReady}
                      onError={onSceneError}
                    />
                  </div>
                  <PiecePanel
                    pieces={manifest.pieces}
                    visibility={pieceVisibility}
                    isolated={isolatedPiece}
                    onVisibilityChange={onPieceVisibilityChange}
                    onIsolateChange={onIsolateChange}
                  />
                  {assembly && (
                    <AssemblyPanels
                      assembly={assembly}
                      parts={manifest.pieces.map((piece) => piece.name)}
                    />
                  )}
                </>
              )}

              <div className="panel">
                <h2>Gap map</h2>
                {lattice ? (
                  <div className="lattice-wrap">
                    <GapMap lattice={lattice} onCellSelect={onGapMapCellSelect} />
                  </div>
                ) : latticeError ? (
                  <Alert type="error" header={`Cannot show the gap map: ${latticeError.code}`}>
                    {latticeError.message}
                  </Alert>
                ) : (
                  <div>Gap map: none</div>
                )}
              </div>

              <div className="panel">
                <h2>3D annotations</h2>
                <div className="status-line">
                  Gap ribbon length: {value(ribbonLengthMm, "mm")}
                </div>
                <div className="status-line">
                  Stored gap (failing pose): {value(failingCell?.gapMm ?? null, "mm")}
                </div>
                <div className="status-line">
                  Orbit path offset: {value(failingCell?.offsetMm ?? null, "mm")}
                </div>
              </div>

              <div className="panel">
                <h2>Findings</h2>
                {findings ? (
                  <SpaceBetween size="s">
                    <div className="status-line">
                      Conclusion: {verdictLabel(findings.conclusion)}
                    </div>
                    <div className="status-line">Scope: {findings.scope ?? "none"}</div>
                    {findings.findings.length === 0 && <div>Findings: none</div>}
                    {findings.findings.map((finding) => (
                      <div className="finding" tabIndex={0} key={finding.result_id ?? "finding"}>
                        <div>
                          Verdict: <strong>{finding.verdict}</strong>
                        </div>
                        <div>
                          Pose: {value(finding.scenario.q, "deg")},{" "}
                          {value(finding.scenario.delta_mm, "mm")}
                        </div>
                        <div>
                          Gap: {value(finding.distance_mm, "mm")} (threshold{" "}
                          {value(finding.threshold_mm, "mm")})
                        </div>
                        <div>Reason codes: {finding.reason_codes.join(", ") || "none"}</div>
                        <div>
                          Witness points (mm):{" "}
                          {finding.witness_points_mm
                            ? finding.witness_points_mm
                                .map((point) => `(${point.join(", ")})`)
                                .join(" ")
                            : "none"}
                        </div>
                        <div>Result ID: {finding.result_id ?? "none"}</div>
                      </div>
                    ))}
                  </SpaceBetween>
                ) : (
                  <div>Findings: none</div>
                )}
                {firstFinding && (
                  <div className="status-line">
                    Selected result: {firstFinding.result_id ?? "none"}
                  </div>
                )}
              </div>

              {replay && (
                <div className="panel">
                  <h2>Replay</h2>
                  <div>Replay: {replay.replay}</div>
                  <div>
                    Stored verdict: {replay.stored_verdict}; replayed verdict:{" "}
                    {replay.replayed_verdict}
                  </div>
                  <div>
                    Stored gap: {value(replay.stored_distance_mm, "mm")}; replayed gap:{" "}
                    {value(replay.replayed_distance_mm, "mm")}
                  </div>
                  <div>
                    Difference: {value(replay.distance_difference_mm, "mm")} (tolerance{" "}
                    {value(replay.distance_tolerance_mm, "mm")})
                  </div>
                  <div>Result ID: {replay.result_id}</div>
                </div>
              )}

              <div className="panel">
                <h2>Export evidence</h2>
                {runStatus && artifactNames.length > 0 ? (
                  <div className="export-list">
                    {artifactNames.map((name) => (
                      <a
                        key={name}
                        href={artifactUrl(runStatus.run_id, name)}
                        download={name}
                      >
                        Export {name}
                      </a>
                    ))}
                  </div>
                ) : (
                  <div>Artifacts: none</div>
                )}
              </div>
            </SpaceBetween>
    </div>
  );
}
