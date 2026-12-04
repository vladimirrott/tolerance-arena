import type { SweepGrid } from "../api/client";
import { formatGap, formatNumber } from "../lib/formatNumber";

const VERDICT_WORDS: Record<string, string> = {
  satisfied: "satisfied",
  violated: "violated",
  indeterminate: "unknown",
};

/**
 * The gap map of one sweep: one row per joint value, one column per deviation. Every cell shows
 * the gap the kernel returned and states its verdict in words, so colour is never the only cue.
 */
export function SweepMap({ grid }: { grid: SweepGrid }) {
  const cells = new Map(grid.cells.map((cell) => [`${cell.q}|${cell.delta_mm}`, cell]));
  return (
    <div className="sweep-map-wrap">
      <table className="sweep-map">
        <caption className="visually-hidden">
          Measured gap in millimetres for each joint value ({grid.joint_unit}) and deviation (mm)
        </caption>
        <thead>
          <tr>
            <th scope="col">
              joint ({grid.joint_unit}) \ deviation (mm)
            </th>
            {grid.delta_values_mm.map((delta) => (
              <th scope="col" key={delta}>
                {formatNumber(delta)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {grid.q_values.map((q) => (
            <tr key={q}>
              <th scope="row">{formatNumber(q)}</th>
              {grid.delta_values_mm.map((delta) => {
                const cell = cells.get(`${q}|${delta}`);
                if (!cell) return <td key={delta} className="sweep-cell sweep-cell-empty">none</td>;
                return (
                  <td
                    key={delta}
                    className={`sweep-cell sweep-cell-${cell.verdict}`}
                    data-verdict={cell.verdict}
                  >
                    <span className="sweep-gap">
                      {cell.distance_mm === null ? "none" : `${formatGap(cell.distance_mm)} mm`}
                    </span>
                    <span className="sweep-word">{VERDICT_WORDS[cell.verdict] ?? cell.verdict}</span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
