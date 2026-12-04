import type { RecordedPose } from "../api/adversary";

export interface PoseBox {
  angle_deg: [number, number];
  offset_mm: [number, number];
}

export interface PlotFrame {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** Where a value sits between the ends of an axis, 0 to 1. A pose outside the box stays on its edge. */
function fraction(value: number, low: number, high: number): number {
  if (!(high > low)) return 0.5;
  return Math.min(1, Math.max(0, (value - low) / (high - low)));
}

/**
 * The plot position of a pose. The offset runs left to right and the angle top to bottom, the way
 * the stored lattice lists them, so the two pictures read the same.
 */
export function plotPoint(angleDeg: number, offsetMm: number, box: PoseBox, frame: PlotFrame): { x: number; y: number } {
  return {
    x: frame.left + frame.width * fraction(offsetMm, box.offset_mm[0], box.offset_mm[1]),
    y: frame.top + frame.height * fraction(angleDeg, box.angle_deg[0], box.angle_deg[1]),
  };
}

/** The two ends and the middle of an axis. */
export function axisTicks(low: number, high: number): number[] {
  return [low, (low + high) / 2, high];
}

/** Each pose once, at the first evaluation that measured it. A repeat is a cache hit on the same point. */
export function distinctPoses(poses: readonly RecordedPose[]): RecordedPose[] {
  const seen = new Set<string>();
  const out: RecordedPose[] = [];
  for (const pose of poses) {
    const key = `${pose.angle_deg}|${pose.offset_mm}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(pose);
  }
  return out;
}

export function firstViolated(poses: readonly RecordedPose[]): RecordedPose | null {
  return poses.find((pose) => pose.verdict === "violated") ?? null;
}
