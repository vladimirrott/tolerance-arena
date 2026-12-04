import type { RecordedPose } from "../api/adversary";
import { formatNumber } from "../lib/formatNumber";
import { axisTicks, distinctPoses, firstViolated, plotPoint, type PlotFrame, type PoseBox } from "./poseMap";

const FRAME: PlotFrame = { left: 52, top: 12, width: 252, height: 232 };
// Poses and ticks sit inside the box by this much, so a pose on an edge of the search box is not drawn on the frame.
const INSET = 16;
const INNER: PlotFrame = {
  left: FRAME.left + INSET,
  top: FRAME.top + INSET,
  width: FRAME.width - 2 * INSET,
  height: FRAME.height - 2 * INSET,
};
const VIEW = { width: 320, height: 300 };
const DOT = 5;
const RING = 12;

function poseCount(count: number): string {
  return `${count} ${count === 1 ? "pose" : "poses"}`;
}

export interface PoseMapProps {
  /** The angle and offset bounds the recorded run searched. */
  box: PoseBox;
  requirementMm: number;
  /** The evaluations shown so far, in the order they were measured. */
  poses: readonly RecordedPose[];
  /** The evaluation shown last, which the map marks. */
  current: RecordedPose | undefined;
}

/**
 * Where the recorded run looked: one dot per distinct pose on the angle and offset box, drawn as
 * the evaluations arrive, with the first violated pose ringed and read against the requirement.
 * The numbers come from the record; the map computes no gap and no verdict.
 */
export function PoseMap({ box, requirementMm, poses, current }: PoseMapProps) {
  const distinct = distinctPoses(poses);
  const violated = firstViolated(poses);
  const violatedCount = distinct.filter((pose) => pose.verdict === "violated").length;
  const label = `Poses shown so far on the box of ${formatNumber(box.angle_deg[0])} to ${formatNumber(box.angle_deg[1])} deg and ${formatNumber(box.offset_mm[0])} to ${formatNumber(box.offset_mm[1])} mm: ${distinct.length} distinct ${distinct.length === 1 ? "pose" : "poses"}, ${violatedCount} violated.`;
  const ringAt = violated ? plotPoint(violated.angle_deg, violated.offset_mm, box, INNER) : null;
  const bottom = FRAME.top + FRAME.height;
  const right = FRAME.left + FRAME.width;
  const sameAsCurrent = (pose: RecordedPose) =>
    current !== undefined && pose.angle_deg === current.angle_deg && pose.offset_mm === current.offset_mm;

  return (
    <figure className="pose-map" data-pose-map>
      <svg viewBox={`0 0 ${VIEW.width} ${VIEW.height}`} role="img" aria-label={label}>
        <rect className="pose-map-box" x={FRAME.left} y={FRAME.top} width={FRAME.width} height={FRAME.height} />
        {axisTicks(box.offset_mm[0], box.offset_mm[1]).map((value) => {
          const x = plotPoint(box.angle_deg[0], value, box, INNER).x;
          return (
            <g key={`x${value}`} className="pose-map-tick">
              <line x1={x} x2={x} y1={bottom} y2={bottom + 4} />
              <text x={x} y={bottom + 18} textAnchor="middle">
                {formatNumber(value)}
              </text>
            </g>
          );
        })}
        {axisTicks(box.angle_deg[0], box.angle_deg[1]).map((value) => {
          const y = plotPoint(value, box.offset_mm[0], box, INNER).y;
          return (
            <g key={`y${value}`} className="pose-map-tick">
              <line x1={FRAME.left - 4} x2={FRAME.left} y1={y} y2={y} />
              <text x={FRAME.left - 8} y={y + 4} textAnchor="end">
                {formatNumber(value)}
              </text>
            </g>
          );
        })}
        <text className="pose-map-title" x={FRAME.left + FRAME.width / 2} y={VIEW.height - 4} textAnchor="middle">
          Offset (mm)
        </text>
        <text
          className="pose-map-title"
          transform={`translate(12 ${FRAME.top + FRAME.height / 2}) rotate(-90)`}
          textAnchor="middle"
        >
          Angle (deg)
        </text>
        <line className="pose-map-edge" x1={right} x2={right} y1={FRAME.top} y2={bottom} />
        {distinct.map((pose) => {
          const { x, y } = plotPoint(pose.angle_deg, pose.offset_mm, box, INNER);
          return (
            <circle
              key={pose.seq}
              className={`pose-dot pose-dot-${pose.verdict}`}
              cx={x}
              cy={y}
              r={sameAsCurrent(pose) ? DOT + 2 : DOT}
              data-seq={pose.seq}
              data-verdict={pose.verdict}
              data-current={sameAsCurrent(pose) ? "true" : undefined}
            />
          );
        })}
        {ringAt && <circle className="pose-ring" data-first-violated cx={ringAt.x} cy={ringAt.y} r={RING} />}
      </svg>
      <figcaption className="pose-map-caption">
        {violated
          ? `First violated pose, ringed: ${formatNumber(violated.angle_deg)} deg, ${formatNumber(violated.offset_mm)} mm. ${
              violated.gap_mm === null ? "No gap recorded." : `Gap ${formatNumber(violated.gap_mm)} mm`
            }${violated.gap_mm === null ? "" : ` against a requirement of ${formatNumber(requirementMm)} mm.`}`
          : `No violated pose among the ${poseCount(distinct.length)} shown so far.`}
      </figcaption>
    </figure>
  );
}
