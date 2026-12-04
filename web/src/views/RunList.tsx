import { Button } from "@cloudscape-design/components";
import { useState } from "react";
import type { Mechanism, RunRow } from "../api/analyze";
import { SectionHelp } from "../guide/Guide";

const RESULT_WORDS: Record<string, string> = {
  failure_found: "Violation found",
  no_failure_found: "No violation found",
  inconclusive: "Inconclusive",
};

/** The newest runs shown before the list asks to show the rest. */
export const VISIBLE_RUNS = 8;

function resultWord(row: RunRow): string {
  if (row.status === "completed") {
    return row.conclusion ? (RESULT_WORDS[row.conclusion] ?? row.conclusion) : "No verdict";
  }
  if (row.status === "running") return "Running";
  // A violation measured before a stop stays a measured violation.
  if (row.status === "cancelled" && row.conclusion === "failure_found") {
    return `${RESULT_WORDS.failure_found} (cancelled)`;
  }
  return `No verdict (${row.status})`;
}

function when(value: string | null): string {
  if (!value) return "unknown";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

export interface RunListProps {
  rows: readonly RunRow[];
  mechanisms: readonly Mechanism[];
  selected: string | null;
  error: string | null;
  onOpen: (runId: string) => void;
}

function resultTone(row: RunRow): "violation" | "clear" | "neutral" {
  if (row.status !== "completed" && row.status !== "cancelled") return "neutral";
  if (row.status === "cancelled") return row.conclusion === "failure_found" ? "violation" : "neutral";
  if (row.conclusion === "failure_found") return "violation";
  if (row.conclusion === "no_failure_found") return "clear";
  return "neutral";
}

export function RunList({ rows, mechanisms, selected, error, onOpen }: RunListProps) {
  const [all, setAll] = useState(false);
  const title = (id: string) => mechanisms.find((entry) => entry.id === id)?.title ?? id;
  const shown = all ? rows : rows.slice(0, VISIBLE_RUNS);
  return (
    <section className="panel" aria-labelledby="runs-title" data-section="runs">
      <h2 id="runs-title">Past runs</h2>
      <SectionHelp id="runs.list" />
      {error && <p role="alert">Cannot list runs: {error}</p>}
      {rows.length === 0 && !error ? (
        <p className="panel-note">No run is stored yet. Start an analysis above.</p>
      ) : (
        <ul className="run-rows" aria-label="Stored runs, newest first">
          {shown.map((row) => (
            <li
              key={row.run_id}
              className="run-row"
              aria-current={row.run_id === selected ? "true" : undefined}
              data-run-id={row.run_id}
            >
              <div className="run-main">
                <strong>{title(row.mechanism)}</strong>
                <span className="run-kind">{row.analysis ?? row.kind}</span>
              </div>
              <div className="run-meta">
                <span className={`run-result run-result-${resultTone(row)}`}>{resultWord(row)}</span>
                <time dateTime={row.created_at ?? undefined}>{when(row.created_at)}</time>
              </div>
              <Button onClick={() => onOpen(row.run_id)} ariaLabel={`Open run ${row.run_id}`}>
                Open
              </Button>
            </li>
          ))}
        </ul>
      )}
      {rows.length > VISIBLE_RUNS && (
        <div className="verdict-actions">
          <Button onClick={() => setAll((value) => !value)}>
            {all ? "Show fewer runs" : `Show all ${rows.length} runs`}
          </Button>
        </div>
      )}
    </section>
  );
}
