import { assetUrl } from "../lib/assetUrl";


/**
 * Every file the public demo fetches. The demo is a static replay: it reads these recorded kernel
 * results from its own origin and sends nothing anywhere. `scripts/check_demo.py` reads the built
 * bundle for these literal paths and fails when one is missing from the build.
 */
export const POSE_DIRECTORY = "recorded/pose-45-m1.2";
export const VERIFY_FILE = "recorded/verify-45-m1.2.json";
export const SWEEP_FILE = "recorded/sweep-5-angles-offset-m1.2.json";
export const ANALYST_FILE = "recorded/analyst-none-failure-found-14-poses.json";
export const POSE_MANIFEST_FILE = "recorded/pose-45-m1.2/manifest.json";

export const DEMO_FILES: readonly string[] = [
  VERIFY_FILE,
  SWEEP_FILE,
  ANALYST_FILE,
  POSE_MANIFEST_FILE,
];

export class RecordedFileError extends Error {
  readonly code = "recorded_file_unavailable";
}

/** Fetch one recorded JSON file from this origin. A bad status is named, never swallowed. */
export async function fetchRecorded(path: string): Promise<unknown> {
  const response = await fetch(assetUrl(path));
  if (!response.ok) {
    throw new RecordedFileError(`recorded file ${path} returned HTTP ${response.status}`);
  }
  try {
    return await response.json();
  } catch {
    throw new RecordedFileError(`recorded file ${path} is not valid JSON`);
  }
}

export function recordedPieceUrl(fileName: string): string {
  return assetUrl(`recorded/pose-45-m1.2/${fileName}`);
}

export interface VerifyRecord {
  scenario: { angle_deg: number; offset_mm: number };
  minimum_clearance_mm: number;
  minimum_distance_mm: number;
  requirement_verdict: string;
  reason_codes: string[];
  witness_points_mm: [number, number, number][];
  scope_statement: string;
  environment: Record<string, string>;
}

export interface SweepRecord {
  campaign_conclusion: string;
  scope_statement: string;
  results: {
    scenario: { angle_deg: number; offset_mm: number };
    minimum_clearance_mm: number;
    minimum_distance_mm: number;
    requirement_verdict: string;
    witness_points_mm: [number, number, number][];
  }[];
}

export interface AnalystRecord {
  label: string;
  model_id: string;
  started_at: string;
  outcome: string;
  outcome_scope: string;
  analysis: { summary: string };
  comparison: { note: string };
}

/** The still frame of the failing pose that the page paints before the scene chunk arrives. */
export const POSTER_FILES = { dark: "poster-dark.png", light: "poster-light.png" } as const;
