import { useMemo, useState } from "react";
import { gapOpacity } from "./gapIntensity";
import { nearestCellIndex, type CursorPose } from "./nearestCell";
import type { Lattice, LatticeCell, Verdict } from "./parseLattice";

export interface CellFocusDetail {
  angleDeg: number;
  offsetMm: number;
  gapMm: number | null;
  resultId: string;
}

export interface GapMapProps {
  lattice: Lattice;
  cursor?: CursorPose;
  onCellFocus?: (detail: CellFocusDetail | null) => void;
  /** Called with a clicked cell's own stored angle and offset, so a host can jump the viewer to
   * that pose. The map computes no pose; it reports exactly the cell's stored values. */
  onCellSelect?: (pose: CursorPose) => void;
}

function verdictClass(cell: LatticeCell): string {
  if (cell.gapMm === null) return "gap-cell gap-cell-unmeasured";
  if (cell.verdict === "violated") return "gap-cell gap-cell-violation";
  return "gap-cell gap-cell-neutral";
}

function cellLabel(angleDeg: number, offsetMm: number): string {
  return `Cell at ${angleDeg} deg, ${offsetMm} mm`;
}

function value(numeric: number | null, unit: string): string {
  return numeric === null ? "none" : `${numeric} ${unit}`;
}

function firstFailingIndex(cells: readonly LatticeCell[]): number {
  return cells.findIndex((cell) => cell.verdict === ("violated" as Verdict));
}

/**
 * A heat map of one stored lattice. Every cell's colour, every readout value and the grid and
 * scope text come from the parsed lattice alone; this component computes no gap and no verdict.
 */
export function GapMap({ lattice, cursor, onCellFocus, onCellSelect }: GapMapProps) {
  const [focused, setFocused] = useState<CellFocusDetail | null>(null);
  const failingIndex = useMemo(() => firstFailingIndex(lattice.cells), [lattice.cells]);
  const cursorIndex = useMemo(() => {
    if (!cursor) return null;
    return nearestCellIndex(lattice.axes.angleDeg.values, lattice.axes.offsetMm.values, cursor);
  }, [cursor, lattice.axes.angleDeg.values, lattice.axes.offsetMm.values]);
  const offsetCount = lattice.axes.offsetMm.values.length;

  const report = (detail: CellFocusDetail | null) => {
    setFocused(detail);
    onCellFocus?.(detail);
  };

  return (
    <div className="gap-map">
      <div className="gap-map-scope">
        <div>
          Angle: {lattice.axes.angleDeg.bounds[0]} to {lattice.axes.angleDeg.bounds[1]} deg,{" "}
          {lattice.axes.angleDeg.step} deg step
        </div>
        <div>
          Offset: {lattice.axes.offsetMm.bounds[0]} to {lattice.axes.offsetMm.bounds[1]} mm,{" "}
          {lattice.axes.offsetMm.step} mm step
        </div>
        <div>{lattice.scopeStatement}</div>
      </div>
      <div
        className="gap-map-grid"
        style={{ display: "grid", gridTemplateColumns: `repeat(${offsetCount}, 1fr)` }}
      >
        {lattice.cells.map((cell, index) => {
          const angleIndex = lattice.axes.angleDeg.values.indexOf(cell.angleDeg);
          const offsetIndex = lattice.axes.offsetMm.values.indexOf(cell.offsetMm);
          const isCursor =
            cursorIndex !== null &&
            cursorIndex.angleIndex === angleIndex &&
            cursorIndex.offsetIndex === offsetIndex;
          const isFailing = index === failingIndex;
          const detail: CellFocusDetail = {
            angleDeg: cell.angleDeg,
            offsetMm: cell.offsetMm,
            gapMm: cell.gapMm,
            resultId: cell.resultId,
          };
          const opacity =
            cell.verdict !== "violated" && cell.gapMm !== null
              ? gapOpacity(cell.gapMm, lattice.requirement.minimumClearanceMm)
              : undefined;
          return (
            <button
              key={cell.resultId}
              type="button"
              className={verdictClass(cell)}
              style={opacity === undefined ? undefined : { opacity }}
              aria-label={cellLabel(cell.angleDeg, cell.offsetMm)}
              data-verdict={cell.verdict}
              data-cursor={isCursor ? "true" : "false"}
              data-failing-pose={isFailing ? "true" : "false"}
              onFocus={() => report(detail)}
              onMouseEnter={() => report(detail)}
              onBlur={() => report(null)}
              onMouseLeave={() => report(null)}
              onClick={() => onCellSelect?.({ angleDeg: cell.angleDeg, offsetMm: cell.offsetMm })}
            />
          );
        })}
      </div>
      <div className="gap-map-readout" role="status">
        {focused ? (
          <>
            <span>
              Angle: {focused.angleDeg} deg, Offset: {focused.offsetMm} mm
            </span>
            <span>Gap: {value(focused.gapMm, "mm")}</span>
            <span>Result ID: {focused.resultId}</span>
          </>
        ) : (
          <span>Hover or focus a cell to read its value.</span>
        )}
      </div>
    </div>
  );
}
