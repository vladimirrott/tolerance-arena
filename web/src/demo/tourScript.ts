// SPDX-License-Identifier: EUPL-1.2
import { TOUR_DURATION_MS } from "../scene/tour";
import { SWEEP_FILE, VERIFY_FILE, type SweepRecord, type VerifyRecord } from "./recorded";

/** The recorded results the tour reads. It holds no number of its own. */
export interface TourRecord {
  verify: VerifyRecord;
  sweep: SweepRecord;
}

export type BeatName = "sweep" | "search" | "gap" | "hold";
export interface Beat {
  name: BeatName;
  startMs: number;
  endMs: number;
}

/** Four beats that tile the 12 s tour: sweep, search, gap, hold. */
export const TOUR_BEATS: readonly Beat[] = [
  { name: "sweep", startMs: 0, endMs: 3000 },
  { name: "search", startMs: 3000, endMs: 7000 },
  { name: "gap", startMs: 7000, endMs: 10000 },
  { name: "hold", startMs: 10000, endMs: TOUR_DURATION_MS },
];

/** The search beat: the pin glides to the failing pose by 5 s, the shell turns at that moment. */
const LAND_MS = 5000;
/** How long the red pulse of the shell lasts after the pin lands. */
export const PULSE_MS = 700;
/** How long the gap ribbon takes to grow across the gap. */
export const RIBBON_MS = 800;
/** Share of one sweep slot spent gliding to the next recorded pose. */
const GLIDE_SHARE = 0.6;

/** The big on-stage numbers of the violation beat. Every value is read from the verify record. */
export interface Readout {
  gap: string;
  requirement: string;
  unit: "mm";
  verdict: string;
  resultId: string;
  /** The scope statement of the verdict, shown only in the closing hold. */
  scope: string | null;
}

export interface TourFrame {
  ms: number;
  beat: BeatName;
  /** 0 at the first frame, 1 at the last. */
  progress: number;
  poseAngleDeg: number;
  poseOffsetMm: number;
  shell: "neutral" | "violated";
  showGap: boolean;
  /** The stored gap of the failing pose while the ribbon shows, else null. */
  gapMm: number | null;
  /** The clip time handed to the scene camera (`cameraAt`). */
  cameraMs: number;
  /** 1 at the moment the pin lands in the shell, falling to 0 over `PULSE_MS`. */
  pulse: number;
  /** 0 before the gap ribbon starts, 1 once it has grown across the gap. */
  gapGrow: number;
  readout: Readout | null;
  caption: { id: string; text: string };
}

/** A recorded number as caption text: two decimals at most, no trailing zeros. */
export function captionNumber(value: number): string {
  return String(Number(value.toFixed(2)));
}

function ease(t: number): number {
  const x = Math.max(0, Math.min(t, 1));
  return x * x * (3 - 2 * x);
}

export function tourFrame(ms: number, record: TourRecord): TourFrame {
  if (!Number.isFinite(ms)) throw new RangeError("time must be finite");
  const time = Math.max(0, Math.min(ms, TOUR_DURATION_MS));
  const { verify, sweep } = record;
  const rows = sweep.results;
  const failing = rows.find((row) => row.requirement_verdict === "violated");
  const passing = rows.filter((row) => row.requirement_verdict === "satisfied");
  if (!failing) throw new Error("the sweep record holds no failing pose");
  if (passing.length === 0) throw new Error("the sweep record holds no passing pose");

  const mm = (value: number) => `${captionNumber(value)} mm`;
  const deg = (value: number) => `${captionNumber(value)} deg`;
  const beat = (TOUR_BEATS.find((b) => time < b.endMs) ?? TOUR_BEATS[TOUR_BEATS.length - 1]).name;
  const failAngle = failing.scenario.angle_deg;
  const failOffset = failing.scenario.offset_mm;
  const requirement = verify.minimum_clearance_mm;

  let poseAngleDeg = failAngle;
  let poseOffsetMm = failOffset;
  let caption: { id: string; text: string };

  if (beat === "sweep") {
    const slot = (TOUR_BEATS[0].endMs - TOUR_BEATS[0].startMs) / passing.length;
    const index = Math.min(passing.length - 1, Math.floor(time / slot));
    const row = passing[index];
    poseOffsetMm = row.scenario.offset_mm;
    poseAngleDeg = row.scenario.angle_deg;
    if (index > 0) {
      const glide = ease((time - index * slot) / (slot * GLIDE_SHARE));
      const previous = passing[index - 1].scenario.angle_deg;
      poseAngleDeg = previous + (row.scenario.angle_deg - previous) * glide;
    }
    caption = {
      id: `sweep-${index}`,
      text: `${passing.length} of ${rows.length} sampled poses pass. Pose ${deg(row.scenario.angle_deg)}, ${mm(row.scenario.offset_mm)}: gap ${mm(row.minimum_distance_mm)}, ${row.requirement_verdict}. Result ${SWEEP_FILE}.`,
    };
  } else if (beat === "search") {
    const from = passing[passing.length - 1].scenario.angle_deg;
    poseAngleDeg = from + (failAngle - from) * ease((time - TOUR_BEATS[1].startMs) / (LAND_MS - TOUR_BEATS[1].startMs));
    if (time < LAND_MS) {
      caption = { id: "search-0", text: `The search leaves the passing poses and moves toward ${deg(failAngle)} and ${mm(failOffset)}. Result ${VERIFY_FILE}.` };
    } else {
      caption = { id: "search-1", text: `It lands on ${deg(failAngle)} and ${mm(failOffset)}. The clearance shell, ${mm(requirement)} around the obstacle, turns to the violation colour. Result ${VERIFY_FILE}.` };
    }
  } else if (beat === "gap") {
    caption = { id: "gap-0", text: `Stored gap ${mm(verify.minimum_distance_mm)}. Requirement: at least ${mm(requirement)}. Verdict ${verify.requirement_verdict}. Result ${VERIFY_FILE}.` };
  } else {
    caption = { id: "hold-0", text: `Verdict ${verify.requirement_verdict}: gap ${mm(verify.minimum_distance_mm)} against ${mm(requirement)}. ${verify.scope_statement} Result ${VERIFY_FILE}.` };
  }

  const showGap = time >= TOUR_BEATS[2].startMs;
  const sincePulse = time - LAND_MS;
  const pulse = sincePulse >= 0 && sincePulse < PULSE_MS ? (1 - sincePulse / PULSE_MS) ** 2 : 0;
  const readout: Readout | null = showGap
    ? {
        gap: captionNumber(verify.minimum_distance_mm),
        requirement: captionNumber(requirement),
        unit: "mm",
        verdict: verify.requirement_verdict,
        resultId: VERIFY_FILE,
        scope: beat === "hold" ? verify.scope_statement : null,
      }
    : null;
  return {
    ms: time,
    beat,
    progress: time / TOUR_DURATION_MS,
    poseAngleDeg,
    poseOffsetMm,
    shell: time >= LAND_MS ? "violated" : "neutral",
    showGap,
    gapMm: showGap ? verify.minimum_distance_mm : null,
    cameraMs: time,
    pulse,
    gapGrow: showGap ? ease((time - TOUR_BEATS[2].startMs) / RIBBON_MS) : 0,
    readout,
    caption,
  };
}

/** Count of distinct captions over one run: one per sweep pose, two in the search, one each for gap and hold. */
export const TOUR_CAPTION_COUNT = 8;
