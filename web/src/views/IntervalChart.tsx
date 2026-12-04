import type { ReactNode } from "react";

export interface IntervalRow {
  key: string;
  label: string;
  level: string;
  k: number;
  n: number;
  rate: number;
  interval: readonly [number, number];
  /** The analyst rows are drawn in the accent colour, the baselines in the muted one. */
  tone: "analyst" | "baseline";
}

const LEVEL_WORDS: Record<string, string> = { box: "boxes", run: "runs", attempt: "attempts" };

export function levelWord(level: string): string {
  return LEVEL_WORDS[level] ?? level;
}

export function percent(value: number): string {
  return (value * 100).toFixed(1);
}

export function intervalText(interval: readonly [number, number]): string {
  return `${percent(interval[0])} to ${percent(interval[1])}`;
}

/** A position along the 0 to 100 percent axis, rounded so the style string stays short. */
function position(value: number): string {
  return `${Math.round(value * 10000) / 100}%`;
}

export interface IntervalChartProps {
  title: string;
  rows: readonly IntervalRow[];
  children?: ReactNode;
}

/**
 * Hit rates with their 95 percent Wilson intervals. Each row draws the interval as a bar and the
 * rate as a dot on one 0 to 100 percent axis, grouped by what the count counts (boxes, runs or
 * attempts), because rates of different groups are not comparable. The picture is one image for
 * assistive technology: its label lists every row, and the table beside it holds the same numbers.
 */
export function IntervalChart({ title, rows, children }: IntervalChartProps) {
  const groups = [...new Set(rows.map((row) => row.level))];
  const summary = rows
    .map((row) => `${row.label}, ${levelWord(row.level)}: ${row.k} of ${row.n}, interval ${intervalText(row.interval)} percent`)
    .join("; ");
  return (
    <figure className="interval-chart" data-chart="needle">
      <figcaption>{title}</figcaption>
      <div
        className="interval-body"
        role="img"
        aria-label={`Hit rates with 95 percent Wilson intervals. ${summary}.`}
      >
        <div className="interval-axis" aria-hidden="true">
          <span />
          <div className="interval-ticks">
            <span>0 %</span>
            <span>50 %</span>
            <span>100 %</span>
          </div>
        </div>
        {groups.map((level) => (
          <div className="interval-group" key={level} aria-hidden="true">
            <div className="interval-group-title">Counted in {levelWord(level)}</div>
            {rows
              .filter((row) => row.level === level)
              .map((row) => (
                <div
                  className={`interval-row interval-${row.tone}`}
                  data-interval-row={row.key}
                  key={row.key}
                >
                  <div className="interval-label">
                    <span>{row.label}</span>
                    <span className="interval-count">
                      {row.k} of {row.n}
                    </span>
                  </div>
                  <div className="interval-track">
                    <span
                      className="interval-bar"
                      data-interval-bar
                      style={{
                        left: position(row.interval[0]),
                        width: position(row.interval[1] - row.interval[0]),
                      }}
                    />
                    <span className="interval-dot" style={{ left: position(row.rate) }} />
                  </div>
                </div>
              ))}
          </div>
        ))}
      </div>
      {children}
    </figure>
  );
}
