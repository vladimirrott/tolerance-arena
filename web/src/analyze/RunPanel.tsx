import { Button, ProgressBar } from "@cloudscape-design/components";
import { useEffect, useRef } from "react";
import type { RunStatus } from "../api/client";
import { SectionHelp } from "../guide/Guide";
import { formatPoses } from "../lib/outcome";

export function progressLine(status: RunStatus | null): string {
  const progress = status?.progress;
  if (!progress) return "Starting the run";
  if (progress.planned !== null) {
    return `${progress.measured} of ${formatPoses(progress.planned)} measured`;
  }
  if (progress.budget !== null) {
    // A search also queries the kernel to confirm a violation and to try a failed query again, so
    // its running count is queries, not poses. The verdict counts the poses.
    const queries = progress.measured === 1 ? "kernel query" : "kernel queries";
    return `${progress.measured} ${queries}, budget ${progress.budget} credits`;
  }
  return `${formatPoses(progress.measured)} measured`;
}

/** The lead of the progress line: the mechanism and the analysis once the run names them, nothing before. */
function runTitle(mechanismTitle: string, status: RunStatus | null): string {
  const lead = [mechanismTitle, status?.analysis].filter((part): part is string => Boolean(part)).join(", ");
  return lead === "" ? "" : `${lead}: `;
}

function percent(status: RunStatus | null): number {
  const progress = status?.progress;
  if (!progress) return 0;
  const total = progress.planned ?? progress.budget;
  if (!total) return 0;
  return Math.min(100, Math.round((progress.measured / total) * 100));
}

export interface RunPanelProps {
  status: RunStatus | null;
  mechanismTitle: string;
  elapsedSeconds: number;
  cancelling: boolean;
  onCancel: () => void;
  /** True when the reader pressed Start: the pressed button goes off, so the panel takes the focus. */
  takeFocus?: boolean;
}

/** The live line of the active run: its count and the Cancel button. */
export function RunPanel({ status, mechanismTitle, elapsedSeconds, cancelling, onCancel, takeFocus = false }: RunPanelProps) {
  const headingRef = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (takeFocus) headingRef.current?.focus({ preventScroll: true });
    // The focus moves once, when the panel opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <section className="panel run-panel" aria-labelledby="run-title" data-section="progress">
      <h2 id="run-title" ref={headingRef} tabIndex={-1}>
        Run in progress
      </h2>
      <SectionHelp id="analyze.progress" />
      <p className="run-line">
        <span role="status" aria-live="polite">
          {runTitle(mechanismTitle, status)}
          {progressLine(status)}
        </span>{" "}
        <span aria-hidden="true">(elapsed {elapsedSeconds.toFixed(1)} s)</span>
      </p>
      <ProgressBar
        value={percent(status)}
        label={status?.progress?.planned === null && status.progress.budget !== null ? "Kernel queries" : "Poses measured"}
        description={status ? `Run ${status.run_id}` : undefined}
        status="in-progress"
      />
      <div className="verdict-actions">
        <Button onClick={onCancel} disabled={cancelling || !status}>
          {cancelling ? "Cancelling..." : "Cancel run"}
        </Button>
      </div>
    </section>
  );
}
