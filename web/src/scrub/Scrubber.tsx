import { useCallback, useEffect, useRef, useState, type CSSProperties } from "react";
import { useScrubber, type EvaluateFn } from "./useScrubber";
import type { Pose, ScrubSample } from "./scrubState";

export const SCRUB_BOUNDS = {
  angleDeg: [0, 90],
  offsetMm: [-1.2, 1.2],
} as const;

interface ScrubberProps {
  evaluate?: EvaluateFn;
  onPoseChange?: (pose: Pose) => void;
  initialPose?: Pose;
  /** A pose to jump to, as if it had been dragged there (for example a clicked gap map cell).
   * A new object, even with the same values, jumps again: the scrubber does not try to tell a
   * repeated pose from an unchanged prop. `null` or `undefined` jumps nowhere. */
  jumpTo?: Pose | null;
}

function number(value: number): string {
  return String(value);
}

function measured(value: number | null, unit: string): string {
  return value === null ? "none" : `${number(value)} ${unit}`;
}

function signalFor(sample: ScrubSample): "gap" | "violation" | "none" {
  if (sample.verdict === "violated") return "violation";
  if (sample.verdict === "satisfied") return "gap";
  return "none";
}

/** Display geometry only. The length and colour come from the returned gap and verdict. */
export function GapRibbon({ sample }: { sample: ScrubSample | null }) {
  const gap = sample?.gapMm ?? null;
  const threshold = sample?.thresholdMm ?? null;
  const signal = sample ? signalFor(sample) : "none";
  const drawable = gap !== null && threshold !== null && threshold > 0;
  const thickness = drawable
    ? Math.max(0.05, Math.min(2, gap / threshold))
    : 0;
  return (
    <div
      className="gap-ribbon"
      data-testid="gap-ribbon"
      data-gap-mm={drawable ? number(gap) : ""}
      data-signal={signal}
      role="img"
      aria-label={
        sample === null
          ? "Gap: none"
          : `Gap ${measured(gap, "mm")}, threshold ${measured(threshold, "mm")}, ${
              sample.verdict ?? "none"
            }`
      }
    >
      <div className="gap-ribbon-track">
        {drawable && (
          <div
            className={`gap-ribbon-fill signal-${signal}`}
            style={{ height: `${Math.min(100, thickness * 100)}%` }}
          />
        )}
      </div>
      <span className="gap-ribbon-label">
        Gap: {measured(gap, "mm")} (threshold {measured(threshold, "mm")})
      </span>
    </div>
  );
}

/** The one Halloween touch: a translucent ghost of the pin at the returned pose. */
export function GhostPin({ sample }: { sample: ScrubSample | null }) {
  if (sample === null || sample.verdict !== "violated") return null;
  const [minAngle, maxAngle] = SCRUB_BOUNDS.angleDeg;
  const [minOffset, maxOffset] = SCRUB_BOUNDS.offsetMm;
  const x = Math.max(0, Math.min(1, (sample.pose.angleDeg - minAngle) / (maxAngle - minAngle)));
  const y = Math.max(0, Math.min(1, (sample.pose.offsetMm - minOffset) / (maxOffset - minOffset)));
  return (
    <div
      className="ghost-pin"
      data-testid="ghost-pin"
      role="img"
      aria-label={`Ghost of the pin at the violated pose ${number(
        sample.pose.angleDeg,
      )} deg, ${number(sample.pose.offsetMm)} mm`}
      style={{ left: `${x * 90}%`, bottom: `${y * 0.5}rem` } as CSSProperties}
    />
  );
}

export function Scrubber({ evaluate, onPoseChange, initialPose, jumpTo }: ScrubberProps) {
  const { state, request } = useScrubber(evaluate);
  const [angle, setAngle] = useState(initialPose?.angleDeg ?? 0);
  const [offset, setOffset] = useState(initialPose?.offsetMm ?? 0);
  const [elapsed, setElapsed] = useState(0);
  const busy = state.inFlight !== null;

  useEffect(() => {
    if (!busy) {
      setElapsed(0);
      return;
    }
    const started = Date.now();
    const timer = setInterval(() => setElapsed((Date.now() - started) / 1000), 100);
    return () => clearInterval(timer);
  }, [busy]);

  const move = useCallback(
    (nextAngle: number, nextOffset: number) => {
      setAngle(nextAngle);
      setOffset(nextOffset);
      const pose = { angleDeg: nextAngle, offsetMm: nextOffset };
      onPoseChange?.(pose);
      request(pose);
    },
    [onPoseChange, request],
  );

  // A new jumpTo object, even with the same values as before, moves the scrubber: the mounted
  // identity check below is the only thing that stops the first render from jumping nowhere.
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    if (jumpTo) move(jumpTo.angleDeg, jumpTo.offsetMm);
  }, [jumpTo, move]);

  return (
    <section
      className="panel scrub-panel"
      aria-label="Live scrubber"
      aria-busy={busy}
      data-testid="scrubber"
      tabIndex={0}
    >
      <h2>Live scrubber</h2>
      <div className="scrub-controls">
        <label>
          Angle (deg)
          <input
            type="range"
            aria-label="Scrub angle (deg)"
            min={SCRUB_BOUNDS.angleDeg[0]}
            max={SCRUB_BOUNDS.angleDeg[1]}
            step={1}
            value={angle}
            aria-invalid={state.error ? true : undefined}
            onChange={(event) => move(Number(event.target.value), offset)}
          />
        </label>
        <output aria-label="Scrub angle value">{number(angle)} deg</output>
        <label>
          Offset (mm)
          <input
            type="range"
            aria-label="Scrub offset (mm)"
            min={SCRUB_BOUNDS.offsetMm[0]}
            max={SCRUB_BOUNDS.offsetMm[1]}
            step={0.1}
            value={offset}
            aria-invalid={state.error ? true : undefined}
            onChange={(event) => move(angle, Number(event.target.value))}
          />
        </label>
        <output aria-label="Scrub offset value">{number(offset)} mm</output>
      </div>
      <div className="status-line" role="status">
        {busy
          ? `Measuring... elapsed ${elapsed.toFixed(1)} s`
          : state.last
            ? "Last value from the engine"
            : "No measurement yet"}
      </div>
      {state.error && (
        <div className="scrub-error" role="alert">
          Scrub failed: {state.error.code}. {state.error.message}
        </div>
      )}
      <GapRibbon sample={state.last} />
      <div className="ghost-lane">
        <GhostPin sample={state.last} />
      </div>
      <dl className="facts">
        <dt>Pose</dt>
        <dd>
          {state.last
            ? `${measured(state.last.pose.angleDeg, "deg")}, ${measured(
                state.last.pose.offsetMm,
                "mm",
              )}`
            : "none"}
        </dd>
        <dt>Verdict</dt>
        <dd>{state.last?.verdict ?? "none"}</dd>
        <dt>Result ID</dt>
        <dd>{state.last?.resultId ?? "none"}</dd>
        <dt>Scope</dt>
        <dd>{state.last?.scope ?? "none"}</dd>
      </dl>
    </section>
  );
}