import type { RunStatus } from "../api/client";
import { describeOutcome } from "../lib/outcome";
import { TERMINAL_STATUSES } from "../session/useRunSession";

/**
 * A polite live region that says when a run has ended. It stays mounted from the first render, so
 * a screen reader already watches it when the text arrives. While a run is active it says nothing:
 * the progress line carries the count of measured poses.
 */
export function RunAnnouncer({ status }: { status: RunStatus | null }) {
  const outcome = status !== null && TERMINAL_STATUSES.has(status.status) ? describeOutcome(status) : null;
  const text = outcome === null ? "" : ["Run finished.", `${outcome.headline}.`, ...outcome.facts].join(" ");
  return (
    <div className="visually-hidden" role="status" aria-live="polite" data-run-announcement>
      {text}
    </div>
  );
}
