import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { TOUR_DURATION_MS } from "../src/scene/tour";
import { SWEEP_FILE, VERIFY_FILE, type SweepRecord, type VerifyRecord } from "../src/demo/recorded";
import { TOUR_BEATS, TOUR_CAPTION_COUNT, tourFrame, type TourRecord } from "../src/demo/tourScript";

const ROOT = path.resolve(__dirname, "../public-demo/recorded");
const read = (name: string) => JSON.parse(readFileSync(path.join(ROOT, name), "utf8"));
const verify = read("verify-45-m1.2.json") as VerifyRecord;
const sweep = read("sweep-5-angles-offset-m1.2.json") as SweepRecord;
const rec: TourRecord = { verify, sweep };
const failing = sweep.results.find((row) => row.requirement_verdict === "violated")!;

describe("tour script", () => {
  it("runs 12 000 ms in four beats that tile the duration", () => {
    expect(TOUR_DURATION_MS).toBe(12000);
    expect(TOUR_BEATS.map((beat) => beat.name)).toEqual(["sweep", "search", "gap", "hold"]);
    expect(TOUR_BEATS.map((beat) => [beat.startMs, beat.endMs])).toEqual([
      [0, 3000],
      [3000, 7000],
      [7000, 10000],
      [10000, 12000],
    ]);
  });

  it("sweeps the recorded passing poses in the first three seconds", () => {
    const angles = [0, 1200, 1950, 2700].map((ms) => tourFrame(ms, rec).poseAngleDeg);
    expect(angles).toEqual(sweep.results.filter((r) => r.requirement_verdict === "satisfied").map((r) => r.scenario.angle_deg));
    const first = tourFrame(100, rec);
    expect(first.beat).toBe("sweep");
    expect(first.shell).toBe("neutral");
    expect(first.showGap).toBe(false);
    expect(first.caption.text).toContain("4 of 5 sampled poses pass");
    expect(first.caption.text).toContain(SWEEP_FILE);
  });

  it("glides to the failing pose and lands on it, then turns the shell to the violation colour", () => {
    const mid = tourFrame(4000, rec);
    expect(mid.poseAngleDeg).toBeGreaterThan(failing.scenario.angle_deg);
    expect(mid.poseAngleDeg).toBeLessThan(90);
    expect(mid.shell).toBe("neutral");
    const landed = tourFrame(5000, rec);
    expect(landed.poseAngleDeg).toBe(failing.scenario.angle_deg);
    expect(landed.poseOffsetMm).toBe(failing.scenario.offset_mm);
    expect(landed.shell).toBe("violated");
    expect(landed.showGap).toBe(false);
    expect(landed.caption.text).toContain("45 deg");
    expect(landed.caption.text).toContain("-1.2 mm");
    expect(landed.caption.text).toContain(VERIFY_FILE);
  });

  it("shows the stored gap and the requirement with result ID and unit from 7 s", () => {
    const frame = tourFrame(8000, rec);
    expect(frame.showGap).toBe(true);
    expect(frame.gapMm).toBe(verify.minimum_distance_mm);
    expect(frame.caption.text).toContain("0.8 mm");
    expect(frame.caption.text).toContain("1.5 mm");
    expect(frame.caption.text).toContain(VERIFY_FILE);
  });

  it("holds with the scope statement beside the verdict", () => {
    const frame = tourFrame(11000, rec);
    expect(frame.caption.text).toContain("violated");
    expect(frame.caption.text).toContain(verify.scope_statement);
    expect(frame.caption.text).toContain("one pose only");
  });

  it("gap at the last frame equals the stored gap of the failing pose in the sweep and in verify", () => {
    const last = tourFrame(TOUR_DURATION_MS, rec);
    expect(last.gapMm).toBe(failing.minimum_distance_mm);
    expect(last.gapMm).toBe(verify.minimum_distance_mm);
    expect(last.progress).toBe(1);
    expect(last.shell).toBe("violated");
  });

  it("clamps time outside the tour", () => {
    expect(tourFrame(-50, rec)).toEqual(tourFrame(0, rec));
    expect(tourFrame(99999, rec)).toEqual(tourFrame(TOUR_DURATION_MS, rec));
    expect(() => tourFrame(Number.NaN, rec)).toThrow(RangeError);
  });

  it("builds every number in every caption from the record", () => {
    const allowed = new Set<string>();
    const add = (value: number) => allowed.add(String(Number(value.toFixed(2))));
    for (const row of sweep.results) {
      add(row.scenario.angle_deg);
      add(row.scenario.offset_mm);
      add(row.minimum_distance_mm);
    }
    add(verify.minimum_clearance_mm);
    add(sweep.results.length);
    add(sweep.results.filter((r) => r.requirement_verdict === "satisfied").length);
    const texts = new Set<string>();
    for (let ms = 0; ms <= TOUR_DURATION_MS; ms += 50) {
      texts.add(tourFrame(ms, rec).caption.text.replace(verify.scope_statement, "").replace(/recorded\/[\w./-]+\.json/g, ""));
    }
    for (const text of texts) {
      for (const match of text.match(/-?\d+(?:\.\d+)?/g) ?? []) expect(allowed.has(match), `${match} in "${text}"`).toBe(true);
    }
  });

  it("emits a stable caption id so a reader announces each caption once", () => {
    const ids: string[] = [];
    for (let ms = 0; ms <= TOUR_DURATION_MS; ms += 10) {
      const id = tourFrame(ms, rec).caption.id;
      if (ids[ids.length - 1] !== id) ids.push(id);
    }
    expect(new Set(ids).size).toBe(ids.length);
    expect(ids).toHaveLength(TOUR_CAPTION_COUNT);
  });

  it("refuses a record without a failing pose", () => {
    const passing = { ...sweep, results: sweep.results.filter((r) => r.requirement_verdict === "satisfied") };
    expect(() => tourFrame(0, { verify, sweep: passing })).toThrow(/failing pose/);
  });
});
