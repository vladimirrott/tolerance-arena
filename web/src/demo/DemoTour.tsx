import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { assetUrl } from "../lib/assetUrl";
import { formatNumber } from "../lib/formatNumber";
import type { Manifest } from "../manifest/parseManifest";
import type { SceneApi } from "../scene/createScene";
import { TOUR_DURATION_MS } from "../scene/tour";
import type { ThemeMode } from "../theme/useTheme";
import { POSTER_FILES, recordedPieceUrl, SWEEP_FILE, VERIFY_FILE, type SweepRecord, type VerifyRecord } from "./recorded";
import { captionNumber, tourFrame, type Readout, type TourFrame } from "./tourScript";

/** The three.js chunk loads on its own so the poster can paint first. */
const LazyScene = lazy(() => import("../scene/SceneCanvas").then((module) => ({ default: module.SceneCanvas })));

export interface TourData {
  manifest: Manifest;
  verify: VerifyRecord;
  sweep: SweepRecord;
}

type Phase = "loading" | "playing" | "ready" | "done";

export function Poster({ theme, hidden = false }: { theme: ThemeMode; hidden?: boolean }) {
  return (
    <img
      className="tour-poster"
      data-testid="tour-poster"
      data-hidden={hidden ? "true" : "false"}
      src={assetUrl(POSTER_FILES[theme])}
      alt="Still frame of the failing pose: the pin and the obstacle inside the clearance shell."
      width={1280}
      height={720}
      decoding="async"
    />
  );
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

interface Props {
  data: TourData;
  theme: ThemeMode;
  onReady: (api: SceneApi | null) => void;
  onSceneError: (code: string, message: string) => void;
}

export function DemoTour({ data, theme, onReady, onSceneError }: Props) {
  const { manifest, verify, sweep } = data;
  const failIndex = sweep.results.findIndex((row) => row.requirement_verdict === "violated");
  const failAngle = verify.scenario.angle_deg;
  const [api, setApi] = useState<SceneApi | null>(null);
  const [phase, setPhase] = useState<Phase>("loading");
  const [runId, setRunId] = useState(0);
  const [caption, setCaption] = useState(() => tourFrame(0, data).caption);
  const [scrubIndex, setScrubIndex] = useState(failIndex);
  const [readout, setReadout] = useState<Readout | null>(null);
  const readoutKey = useRef("none");
  const progressRef = useRef<HTMLDivElement>(null);
  const lastShown = useRef<{ shell: string; showGap: boolean } | null>(null);
  const tourCamera = useRef(true);

  const handleReady = useCallback((next: SceneApi | null) => {
    setApi(next);
    onReady(next);
  }, [onReady]);

  const drawFrame = useCallback((target: SceneApi, frame: TourFrame) => {
    const last = lastShown.current;
    if (!last || last.shell !== frame.shell) {
      target.setClearance?.(verify.minimum_clearance_mm, frame.shell === "violated" ? "violated" : "neutral");
    }
    if (!last || last.showGap !== frame.showGap) {
      target.setWitnessPoints?.(frame.showGap ? verify.witness_points_mm : null);
      target.setStoredGap?.(frame.showGap ? { distanceMm: verify.minimum_distance_mm, resultId: VERIFY_FILE } : null);
    }
    lastShown.current = { shell: frame.shell, showGap: frame.showGap };
    target.setPulse?.(frame.pulse);
    target.setGapGrow?.(frame.gapGrow);
    const key = frame.readout ? (frame.readout.scope ? "hold" : "gap") : "none";
    if (key !== readoutKey.current) {
      readoutKey.current = key;
      setReadout(frame.readout);
    }
    target.setPinAngle?.(frame.poseAngleDeg, failAngle, false);
    target.seek?.(frame.cameraMs);
    tourCamera.current = true;
    if (progressRef.current) progressRef.current.style.transform = `scaleX(${frame.progress})`;
  }, [verify, failAngle]);

  const showFinal = useCallback((target: SceneApi) => {
    lastShown.current = null;
    const frame = tourFrame(TOUR_DURATION_MS, data);
    drawFrame(target, frame);
    setCaption(frame.caption);
    setScrubIndex(failIndex);
  }, [data, drawFrame, failIndex]);

  // The scene is ready: frame every recorded pose, then start the tour, or show the final frame when the visitor prefers less motion.
  useEffect(() => {
    if (!api) {
      setPhase("loading");
      return;
    }
    api.setSweepAngles?.(sweep.results.map((row) => row.scenario.angle_deg), failAngle, verify.witness_points_mm);
    if (prefersReducedMotion()) {
      showFinal(api);
      setPhase("ready");
    } else {
      setPhase("playing");
    }
  }, [api, showFinal, sweep, failAngle, verify]);

  useEffect(() => {
    if (phase !== "playing" || !api) return;
    lastShown.current = null;
    const start = performance.now();
    let lastId = "";
    let frameRequest = 0;
    const step = () => {
      const ms = Math.min(performance.now() - start, TOUR_DURATION_MS);
      const frame = tourFrame(ms, data);
      drawFrame(api, frame);
      if (frame.caption.id !== lastId) {
        lastId = frame.caption.id;
        setCaption(frame.caption);
      }
      if (ms >= TOUR_DURATION_MS) {
        setPhase("done");
        return;
      }
      frameRequest = requestAnimationFrame(step);
    };
    frameRequest = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frameRequest);
  }, [phase, api, runId, data, drawFrame]);

  const skip = useCallback(() => {
    if (!api) return;
    showFinal(api);
    setPhase("done");
  }, [api, showFinal]);

  const play = useCallback(() => {
    setScrubIndex(failIndex);
    setRunId((id) => id + 1);
    setPhase("playing");
  }, [failIndex]);

  useEffect(() => {
    if (phase !== "playing" && phase !== "ready") return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") skip();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [phase, skip]);

  const scrubbing = phase === "done";
  const row = sweep.results[scrubIndex];
  const onScrub = (index: number) => {
    const next = sweep.results[index];
    if (!api || !next) return;
    setScrubIndex(index);
    api.setPulse?.(0);
    api.setGapGrow?.(1);
    readoutKey.current = "none";
    setReadout(null);
    if (tourCamera.current) {
      api.resetCamera();
      tourCamera.current = false;
    }
    api.setPinAngle?.(next.scenario.angle_deg, failAngle);
    api.setClearance?.(next.minimum_clearance_mm, next.requirement_verdict);
    api.setWitnessPoints?.(next.witness_points_mm);
    api.setStoredGap?.({ distanceMm: next.minimum_distance_mm, resultId: index === failIndex ? VERIFY_FILE : SWEEP_FILE });
  };

  const mm = (value: number) => `${captionNumber(value)} mm`;
  const loaded = phase !== "loading";

  return (
    <section className="tour" aria-label="Tour of the 0.8 mm failure">
      <div className="scene-frame tour-stage" data-readout={readout ? "on" : "off"}>
        <Suspense fallback={null}>
          <LazyScene
            manifest={manifest}
            pieceUrl={recordedPieceUrl}
            theme={theme}
            onReady={handleReady}
            onError={onSceneError}
          />
        </Suspense>
        <Poster theme={theme} hidden={loaded} />
        <div className="tour-readout" data-testid="tour-readout" data-visible={readout ? "true" : "false"} data-verdict={readout?.verdict ?? ""} aria-hidden="true">
          {readout && (
            <>
              <p className="tour-readout-gap">
                <span className="tour-readout-number">{readout.gap}</span>
                <span className="tour-readout-unit"> {readout.unit}</span>
              </p>
              <p className="tour-readout-line">of {readout.requirement} {readout.unit} required</p>
              <p className="tour-readout-verdict">{readout.verdict}</p>
              <p className="tour-readout-id">{readout.resultId}</p>
              {readout.scope && <p className="tour-readout-scope">{readout.scope}</p>}
            </>
          )}
        </div>
      </div>
      <div className="tour-bar" aria-hidden="true">
        <div ref={progressRef} className="tour-progress" style={{ transform: "scaleX(0)" }} />
      </div>
      <div className="tour-lower">
        <p className="tour-caption" role="status" aria-live="polite" aria-atomic="true" aria-label="Tour caption">
          {caption.text}
        </p>
        <div className="tour-controls">
          {phase === "ready" && (
            <button type="button" className="tour-button tour-button-primary" onClick={play}>
              Play tour
            </button>
          )}
          <button type="button" className="tour-button" onClick={skip} disabled={phase !== "playing" && phase !== "ready"}>
            Skip tour
          </button>
          <button type="button" className="tour-button" onClick={play} disabled={!api}>
            Replay tour
          </button>
        </div>
      </div>
      <div className="scrub" aria-label="Recorded poses">
        <label htmlFor="scrub-range" className="scrub-label">
          Recorded pose
        </label>
        <input
          id="scrub-range"
          className="scrub-range"
          type="range"
          min={0}
          max={sweep.results.length - 1}
          step={1}
          value={scrubIndex}
          disabled={!scrubbing}
          aria-label="Recorded pose"
          aria-valuetext={`${formatNumber(row.scenario.angle_deg)} deg, ${formatNumber(row.scenario.offset_mm)} mm: ${row.requirement_verdict}`}
          onChange={(event) => onScrub(Number(event.target.value))}
        />
        <ol className="scrub-ticks" aria-hidden="true">
          {sweep.results.map((item) => (
            <li key={item.scenario.angle_deg} data-verdict={item.requirement_verdict}>
              {captionNumber(item.scenario.angle_deg)} deg
            </li>
          ))}
        </ol>
        <p className="scrub-readout" data-testid="scrub-readout" data-verdict={row.requirement_verdict}>
          {scrubbing
            ? `Pose ${captionNumber(row.scenario.angle_deg)} deg, ${mm(row.scenario.offset_mm)}: gap ${mm(row.minimum_distance_mm)} of ${mm(row.minimum_clearance_mm)} required, ${row.requirement_verdict}. Result ${resultFor(scrubIndex, failIndex)}. ${sweep.scope_statement}`
            : "The scrubber unlocks when the tour ends or you skip it."}
        </p>
      </div>
    </section>
  );
}

function resultFor(index: number, failIndex: number): string {
  return index === failIndex ? VERIFY_FILE : SWEEP_FILE;
}
