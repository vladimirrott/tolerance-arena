import { Alert, Button, ExpandableSection } from "@cloudscape-design/components";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { artifactUrl, type Finding, type Findings, type ReplayResult, type RunStatus } from "../api/client";
import type { Mechanism } from "../api/analyze";
import { DeterminismBadge } from "../guide/DeterminismBadge";
import { ARTIFACT_NOTES, RESULT_LABELS } from "../guide/copy";
import { SectionHelp, Term } from "../guide/Guide";
import { formatNumber } from "../lib/formatNumber";
import { describeOutcome } from "../lib/outcome";
import { GapMap } from "../map/GapMap";
import type { Lattice, Verdict } from "../map/parseLattice";
import { AssemblyPanels } from "../panels/AssemblyPanels";
import { PiecePanel } from "../panels/PiecePanel";
import { SceneCanvas } from "../scene/SceneCanvas";
import type { SceneApi } from "../scene/createScene";
import type { SceneSource } from "../session/useRunSession";
import type { ThemeMode } from "../theme/useTheme";
import { SweepMap } from "./SweepMap";

const MAX_FINDINGS_SHOWN = 20;

function poseText(finding: Finding): string {
  const { q, delta_mm: delta, joint_unit: unit } = finding.scenario;
  return `${formatNumber(q)} ${unit}, deviation ${formatNumber(delta)} mm`;
}

function valueText(value: number | null, unit: string): string {
  return value === null ? "none" : `${formatNumber(value)} ${unit}`;
}

export interface ResultsProps {
  status: RunStatus;
  findings: Findings | null;
  replay: ReplayResult | null;
  scene: SceneSource | null;
  theme: ThemeMode;
  mechanism: Mechanism | undefined;
  storedLattice: Lattice | null;
  onReplay: () => void;
  onSceneError: (code: string, message: string) => void;
}

/** What a finished run shows: the verdict first, then the map, the 3D view, the findings and the files. */
export function Results({
  status,
  findings,
  replay,
  scene,
  theme,
  mechanism,
  storedLattice,
  onReplay,
  onSceneError,
}: ResultsProps) {
  const outcome = useMemo(() => describeOutcome(status), [status]);
  // A run that was stopped or failed has no verdict to label as a fixed function of the gap.
  const hasVerdict = outcome.tone === "violation" || outcome.tone === "clear" || outcome.tone === "unknown";
  const [sceneApi, setSceneApi] = useState<SceneApi | null>(null);
  const [visibility, setVisibility] = useState<Record<string, boolean>>({});
  const [isolated, setIsolated] = useState<string | null>(null);
  const [sceneUnavailable, setSceneUnavailable] = useState(false);
  useEffect(() => setSceneUnavailable(false), [scene]);
  const sceneFailed = useCallback(
    (code: string, message: string) => {
      setSceneUnavailable(true);
      onSceneError(code, message);
    },
    [onSceneError],
  );
  const focus = findings?.focus ?? findings?.findings[0] ?? null;
  const witness = focus?.witness_points_mm ?? null;
  const manifest = scene?.manifest ?? null;
  const threshold = status.summary?.threshold_mm ?? status.fixture?.minimum_clearance_mm ?? null;
  const done = status.status === "completed";
  const isPin = status.mechanism === "rotating-pin";

  const onReady = useCallback((api: SceneApi | null) => setSceneApi(api), []);

  // The scene draws on demand, and only some of its calls draw. Setting the clearance always
  // draws, so every change below ends with it. A resize draws inside the scene.
  const clearance = useRef<{ threshold: number | null; verdict: string | null }>({
    threshold,
    verdict: focus?.verdict ?? null,
  });
  clearance.current = { threshold, verdict: focus?.verdict ?? null };
  const redraw = useCallback(() => {
    sceneApi?.setClearance(clearance.current.threshold, clearance.current.verdict);
  }, [sceneApi]);

  useEffect(() => {
    sceneApi?.setPieceVisibility(visibility, isolated);
    redraw();
  }, [sceneApi, redraw, visibility, isolated]);

  useEffect(() => {
    if (!sceneApi) return;
    if (witness && witness.length === 2 && focus && manifest) {
      sceneApi.setGapRibbon(witness[0], witness[1], focus.verdict as Verdict);
    } else {
      sceneApi.clearGapRibbon();
    }
    redraw();
  }, [sceneApi, redraw, witness, focus, manifest]);

  // A finished run brings the reader to its verdict: the section scrolls to the top and its heading
  // takes focus, which a screen reader announces. It fires once per run, not as findings arrive.
  const verdictRef = useRef<HTMLElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    headingRef.current?.focus({ preventScroll: true });
    const section = verdictRef.current;
    if (!section || typeof section.scrollIntoView !== "function") return;
    const reduced =
      typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    section.scrollIntoView({ block: "start", behavior: reduced ? "auto" : "smooth" });
  }, [status.run_id]);

  const shown = findings?.findings.slice(0, MAX_FINDINGS_SHOWN) ?? [];
  const hidden = (findings?.findings.length ?? 0) - shown.length;

  return (
    <div className="results" data-results={status.status}>
      <section
        ref={verdictRef}
        className={`panel verdict verdict-${outcome.tone}`}
        aria-labelledby="verdict-title"
        data-section="verdict"
        data-tone={outcome.tone}
      >
        <p className="eyebrow">
          {mechanism?.title ?? status.mechanism}, {status.analysis ?? status.kind}, {status.run_id}
        </p>
        <h2 id="verdict-title" ref={headingRef} tabIndex={-1} className="verdict-headline">
          {outcome.headline}
        </h2>
        {outcome.facts.length > 0 && (
          <ul className="verdict-facts">
            {outcome.facts.map((fact) => (
              <li key={fact}>{fact}</li>
            ))}
          </ul>
        )}
        {outcome.scope && (
          <p className="verdict-scope">
            <strong>{RESULT_LABELS.scopeTitle}.</strong> {outcome.scope}
          </p>
        )}
        {hasVerdict && (
          <p className="verdict-det">
            <DeterminismBadge id="verdict" />
          </p>
        )}
        {status.result_id && (
          <p className="result-id">
            Result ID <code>{status.result_id}</code> <DeterminismBadge id="result-id" />
          </p>
        )}
        {done && (
          <div className="verdict-actions">
            <Button onClick={onReplay}>{RESULT_LABELS.replayButton}</Button>
          </div>
        )}
        <SectionHelp id="results.verdict" />
      </section>

      {done && findings?.grid && (
        <section className="panel" aria-labelledby="map-title" data-section="map">
          <h2 id="map-title">
            <Term name="gap map">Gap map</Term> of this sweep
          </h2>
          <SectionHelp id="results.map" />
          <SweepMap grid={findings.grid} />
        </section>
      )}

      {done && isPin && storedLattice && (
        <section className="panel" aria-label="Stored lattice of the built-in pin" data-section="lattice">
          <ExpandableSection
            variant="footer"
            headerText="Stored lattice of the built-in pin"
            headerDescription="Measured once and stored with the project. It is not this run."
          >
            <SectionHelp id="results.map" />
            <p className="panel-note">{RESULT_LABELS.mapStoredNote}</p>
            <div className="lattice-wrap">
              <GapMap lattice={storedLattice} />
            </div>
          </ExpandableSection>
        </section>
      )}

      {done && manifest && scene && (
        <section className="panel" aria-labelledby="scene-title" data-section="scene">
          <div className="panel-head">
            <h2 id="scene-title">3D view</h2>
            <Button onClick={() => sceneApi?.resetCamera()} disabled={!sceneApi}>
              Reset camera
            </Button>
          </div>
          <SectionHelp id="results.scene" />
          <p className="pose-line">
            <span>{scene.label}</span>
            {focus && <span>Focus pose: {poseText(focus)}</span>}
          </p>
          <div className="scene-frame">
            <SceneCanvas
              manifest={manifest}
              pieceUrl={scene.pieceUrl}
              theme={theme}
              witnessPoints={witness}
              minimumClearanceMm={threshold}
              verdict={focus?.verdict ?? null}
              storedGap={
                focus ? { distanceMm: focus.distance_mm, resultId: focus.result_id, requirementMm: threshold } : null
              }
              workbench
              onReady={onReady}
              onError={sceneFailed}
            />
          </div>
          <p className="panel-note">3D scene unit: {manifest.viewFrame.unit} (distances on this page stay in mm).</p>
          <PiecePanel
            pieces={manifest.pieces}
            visibility={visibility}
            isolated={isolated}
            onVisibilityChange={(name, visible) =>
              setVisibility((previous) => ({ ...previous, [name]: visible }))
            }
            onIsolateChange={setIsolated}
            disabled={sceneUnavailable}
          />
          {manifest.assembly && (
            <AssemblyPanels
              assembly={manifest.assembly}
              parts={manifest.pieces.map((piece) => piece.name)}
            />
          )}
        </section>
      )}
      {done && status.mesh_error && (
        <Alert type="warning" header="The 3D view could not be written">
          {status.mesh_error}
        </Alert>
      )}

      {done && findings && (
        <section className="panel" aria-labelledby="findings-title" data-section="findings">
          <h2 id="findings-title">Findings</h2>
          <SectionHelp id="results.findings" />
          {findings.findings.length === 0 && <p>{RESULT_LABELS.findingsNone}</p>}
          <ul className="findings">
            {shown.map((finding, index) => (
              <li key={`${finding.result_id ?? "finding"}-${index}`} className="finding">
                <div>
                  <strong>{finding.verdict}</strong> at {poseText(finding)}
                </div>
                <div>
                  {/* A term opens its definition once, on the first finding; the rest print the word. */}
                  {index === 0 ? <Term name="gap">Gap</Term> : "Gap"}: {valueText(finding.distance_mm, "mm")} (threshold{" "}
                  {valueText(finding.threshold_mm, "mm")})
                </div>
                <div>Reason codes: {finding.reason_codes.join(", ") || "none"}</div>
                <div>
                  {index === 0 ? <Term name="witness points">Witness points</Term> : "Witness points"} (mm):{" "}
                  {finding.witness_points_mm
                    ? finding.witness_points_mm
                        .map((point) => `(${point.map(formatNumber).join(", ")})`)
                        .join(" ")
                    : "none"}
                </div>
              </li>
            ))}
          </ul>
          {hidden > 0 && (
            <p className="panel-note">
              Showing the first {MAX_FINDINGS_SHOWN} findings. {hidden} more are in the result files.
            </p>
          )}
        </section>
      )}

      {replay && (
        <section className="panel" aria-labelledby="replay-title" data-section="replay">
          <h2 id="replay-title">
            <Term name="replay">Replay</Term>
          </h2>
          <SectionHelp id="results.replay" />
          <p className={`replay-result replay-${replay.matched ? "match" : "mismatch"}`} role="status">
            Replay: {replay.replay}
          </p>
          {replay.scope && (
            <p className="replay-scope">
              <strong>{RESULT_LABELS.scopeTitle}.</strong> {replay.scope}
            </p>
          )}
          {focus && <p className="panel-note">Replayed pose: {poseText(focus)}.</p>}
          <dl className="facts">
            <dt>Stored verdict</dt>
            <dd>{replay.stored_verdict}</dd>
            <dt>Replayed verdict</dt>
            <dd>{replay.replayed_verdict}</dd>
            <dt>Stored gap</dt>
            <dd>{valueText(replay.stored_distance_mm, "mm")}</dd>
            <dt>Replayed gap</dt>
            <dd>{valueText(replay.replayed_distance_mm, "mm")}</dd>
            <dt>Difference</dt>
            <dd>
              {valueText(replay.distance_difference_mm, "mm")} (tolerance{" "}
              {valueText(replay.distance_tolerance_mm, "mm")})
            </dd>
          </dl>
          <p className="verdict-det">
            <DeterminismBadge id="replay" />
          </p>
        </section>
      )}

      {status.artifacts.length > 0 && (
        <section className="panel" aria-labelledby="export-title" data-section="export">
          <h2 id="export-title">{RESULT_LABELS.exportTitle}</h2>
          <SectionHelp id="results.export" />
          <ul className="export-list">
            {status.artifacts.map((name) => (
              <li key={name}>
                <a href={artifactUrl(status.run_id, name)} download={name}>
                  Export {name}
                </a>
                {ARTIFACT_NOTES[name] && <span className="export-note">{ARTIFACT_NOTES[name]}</span>}
              </li>
            ))}
          </ul>
          <p className="verdict-det">
            <DeterminismBadge id="reports" />
          </p>
        </section>
      )}
    </div>
  );
}
