import { Button, ProgressBar } from "@cloudscape-design/components";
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
    return `${formatPoses(progress.measured)} measured, budget ${progress.budget} credits`;
  }
  return `${formatPoses(progress.measured)} measured`;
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
}

/** The live line of the active run: the count of measured poses and the Cancel button. */
export function RunPanel({ status, mechanismTitle, elapsedSeconds, cancelling, onCancel }: RunPanelProps) {
  return (
    <section className="panel run-panel" aria-labelledby="run-title" data-section="progress">
      <h2 id="run-title">Run in progress</h2>
      <SectionHelp id="analyze.progress" />
      <p className="run-line" role="status" aria-live="polite">
        {mechanismTitle}, {status?.analysis ?? "analysis"}: {progressLine(status)} (elapsed{" "}
        {elapsedSeconds.toFixed(1)} s)
      </p>
      <ProgressBar
        value={percent(status)}
        label="Poses measured"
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
