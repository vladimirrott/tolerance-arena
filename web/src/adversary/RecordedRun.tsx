import { Button } from "@cloudscape-design/components";
import { useEffect, useMemo, useRef, useState } from "react";
import type { RecordedRun as Recording } from "../api/adversary";
import { DeterminismBadge } from "../guide/DeterminismBadge";
import { SectionHelp } from "../guide/Guide";
import { formatNumber } from "../lib/formatNumber";
import { PoseMap } from "./PoseMap";

const STEP_MS = 700;

function gapText(gap: number | null): string {
  return gap === null ? "no gap" : `${formatNumber(gap)} mm`;
}

function prefersReducedMotion(): boolean {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/**
 * One recorded analyst run, shown pose by pose in the order the analyst asked for them. It is a
 * recording: nothing here calls a model or the kernel, and every number comes from the record.
 */
export function RecordedRun({ run }: { run: Recording }) {
  const [shown, setShown] = useState(0);
  const [playing, setPlaying] = useState(false);
  const total = run.poses.length;
  const done = shown >= total;

  useEffect(() => {
    if (!playing) return;
    if (done) {
      setPlaying(false);
      return;
    }
    const timer = setTimeout(() => setShown((count) => count + 1), STEP_MS);
    return () => clearTimeout(timer);
  }, [playing, shown, done]);

  const revealed = run.poses.slice(0, shown);
  const current = revealed[revealed.length - 1];
  const callNotes = useMemo(() => {
    const reached = new Set(revealed.map((pose) => pose.call));
    return run.calls.filter((call) => call.model_text !== "" && reached.has(call.call));
  }, [run.calls, revealed]);

  // The table has a fixed height, so a new row never moves the page; the newest row scrolls into view.
  const tableRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const wrap = tableRef.current;
    if (wrap) wrap.scrollTop = wrap.scrollHeight;
  }, [shown]);

  const replay = () => {
    if (prefersReducedMotion()) {
      setShown(total);
      return;
    }
    setShown(0);
    setPlaying(true);
  };

  return (
    <section className="panel recorded" aria-labelledby="recorded-title" data-section="recorded">
      <div className="panel-head">
        <h2 id="recorded-title">Recorded run</h2>
        <span className="recorded-badge">Recorded, not live</span>
      </div>
      <SectionHelp id="adversary.recorded" />
      <p className="eyebrow">
        {run.model_id}, effort {run.reasoning_effort}, {run.started_at.slice(0, 10)}, {run.status}
      </p>
      <p>{run.label}</p>
      <p className="recorded-context" data-recorded-context>
        This is one run of the full analyst loop, with {run.calls.length} calls that proposed poses. It is not a run of the
        hybrid arm shown above. A grid sweep of {run.comparison.grid_evaluations} poses on the same box measured a smallest
        gap of {gapText(run.comparison.grid_smallest_gap_mm)}, and this run measured {gapText(run.comparison.run_smallest_gap_mm)}.{" "}
        {run.comparison.note}
      </p>
      <div className="recorded-actions">
        {playing ? (
          <Button onClick={() => setPlaying(false)}>Pause</Button>
        ) : (
          <Button variant="primary" onClick={replay}>
            Replay the recorded run
          </Button>
        )}
        <Button onClick={() => setShown((count) => Math.min(total, count + 1))} disabled={done}>
          Next pose
        </Button>
        <Button onClick={() => setShown(total)} disabled={done}>
          Show all
        </Button>
        <Button
          onClick={() => {
            setPlaying(false);
            setShown(0);
          }}
          disabled={shown === 0}
        >
          Restart
        </Button>
      </div>
      <p className="run-line" role="status" aria-live="polite">
        {current
          ? `Evaluation ${current.seq} of ${total}: ${formatNumber(current.angle_deg)} deg, ${formatNumber(current.offset_mm)} mm, ${current.verdict}${current.gap_mm === null ? "" : `, gap ${formatNumber(current.gap_mm)} mm`}`
          : `${total} evaluations recorded, ${run.distinct_poses_measured} distinct poses. Press Next pose or Replay.`}
      </p>
      <div className="recorded-body">
        <PoseMap box={run.box} requirementMm={run.requirement_mm} poses={revealed} current={current} />
        <div className="table-wrap recorded-table-wrap" ref={tableRef} role="region" aria-label="Poses of the recorded run" tabIndex={0}>
          {revealed.length === 0 && <p className="recorded-empty">The poses appear here, one row each, as the replay runs.</p>}
          <table className="data-table recorded-table">
            <caption className="visually-hidden">Poses of the recorded run, in the order they were measured</caption>
            <thead>
              <tr>
                <th scope="col">Evaluation</th>
                <th scope="col">Call</th>
                <th scope="col">Angle (deg)</th>
                <th scope="col">Offset (mm)</th>
                <th scope="col">Verdict</th>
                <th scope="col">Gap (mm)</th>
                <th scope="col">Note</th>
              </tr>
            </thead>
            <tbody>
              {revealed.map((pose) => (
                <tr key={pose.seq} data-verdict={pose.verdict} aria-current={pose === current ? "true" : undefined}>
                  <th scope="row">{pose.seq}</th>
                  <td>{pose.call}</td>
                  <td>{formatNumber(pose.angle_deg)}</td>
                  <td>{formatNumber(pose.offset_mm)}</td>
                  <td className={`verdict-word verdict-word-${pose.verdict}`}>{pose.verdict}</td>
                  <td>{pose.gap_mm === null ? "none" : formatNumber(pose.gap_mm)}</td>
                  <td>{pose.cache_hit ? "cache hit, no new measurement" : "measured"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {callNotes.length > 0 && (
        <ul className="recorded-notes">
          {callNotes.map((call) => (
            <li key={call.call}>
              <strong>Model text after call {call.call}.</strong> {call.model_text}
            </li>
          ))}
        </ul>
      )}
      {done && (
        <div className="recorded-end" data-recorded-end>
          <p>
            <strong>Outcome: {run.outcome}.</strong> {run.outcome_scope}
          </p>
          <p>
            {run.counters.requested_evaluations} evaluations requested, {run.counters.cache_hits} answered from the cache,{" "}
            {run.counters.native_cad_calls} kernel measurements, {run.distinct_poses_measured} distinct poses.
          </p>
          <p>
            <strong>Written by the model, not evidence.</strong> {run.summary}
          </p>
        </div>
      )}
      <p className="verdict-det">
        <DeterminismBadge id="analyst-proposals" />
      </p>
    </section>
  );
}
