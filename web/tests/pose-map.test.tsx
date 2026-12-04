import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { RecordedPose } from "../src/api/adversary";
import { PoseMap } from "../src/adversary/PoseMap";
import { axisTicks, firstViolated, plotPoint, distinctPoses } from "../src/adversary/poseMap";

const BOX = { angle_deg: [0, 90] as [number, number], offset_mm: [-1.2, 1.2] as [number, number] };
const FRAME = { left: 40, top: 10, width: 240, height: 180 };

function pose(seq: number, angle: number, offset: number, verdict: string, gap: number | null, cache = false): RecordedPose {
  return { seq, call: 1, angle_deg: angle, offset_mm: offset, verdict, gap_mm: gap, cache_hit: cache };
}

const POSES = [
  pose(1, 10, 0.5, "satisfied", 12.25),
  pose(2, 45, -1.2, "violated", 0.8),
  pose(3, 45, -1.2, "violated", 0.8, true),
  pose(4, 80, 1.2, "satisfied", 6.5),
];

describe("the pose map geometry", () => {
  it("puts the offset on the horizontal axis and the angle on the vertical axis, angle 0 at the top", () => {
    expect(plotPoint(0, -1.2, BOX, FRAME)).toEqual({ x: 40, y: 10 });
    expect(plotPoint(90, 1.2, BOX, FRAME)).toEqual({ x: 280, y: 190 });
    expect(plotPoint(45, 0, BOX, FRAME)).toEqual({ x: 160, y: 100 });
  });

  it("keeps a pose outside the box on the edge and never divides by an empty range", () => {
    expect(plotPoint(200, -9, BOX, FRAME)).toEqual({ x: 40, y: 190 });
    const flat = { angle_deg: [5, 5] as [number, number], offset_mm: [0, 0] as [number, number] };
    expect(plotPoint(5, 0, flat, FRAME)).toEqual({ x: 160, y: 100 });
  });

  it("labels the two ends and the middle of an axis", () => {
    expect(axisTicks(-1.2, 1.2)).toEqual([-1.2, 0, 1.2]);
    expect(axisTicks(0, 90)).toEqual([0, 45, 90]);
  });

  it("lists each pose once, the first time it is measured, and finds the first violated pose", () => {
    const distinct = distinctPoses(POSES);
    expect(distinct.map((entry) => entry.seq)).toEqual([1, 2, 4]);
    expect(firstViolated(POSES)?.seq).toBe(2);
    expect(firstViolated(POSES.slice(0, 1))).toBeNull();
    expect(firstViolated([])).toBeNull();
  });
});

describe("the pose map", () => {
  afterEach(cleanup);

  function dots(container: HTMLElement) {
    return [...container.querySelectorAll("circle[data-seq]")] as SVGCircleElement[];
  }

  it("draws one dot per distinct pose and rings the first violated pose with its gap and requirement", () => {
    const view = render(<PoseMap box={BOX} requirementMm={1.5} poses={POSES} current={POSES[3]} />);
    const marks = dots(view.container);
    expect(marks.map((mark) => mark.getAttribute("data-seq"))).toEqual(["1", "2", "4"]);
    expect(marks.map((mark) => mark.getAttribute("data-verdict"))).toEqual(["satisfied", "violated", "satisfied"]);
    const ring = view.container.querySelector("[data-first-violated]") as SVGElement;
    expect(ring).not.toBeNull();
    expect(screen.getByText(/first violated pose/i).textContent).toBe(
      "First violated pose, ringed: 45 deg, -1.2 mm. Gap 0.8 mm against a requirement of 1.5 mm.",
    );
    expect(view.container.querySelector("[data-current]")?.getAttribute("data-seq")).toBe("4");
  });

  it("says so, in the same place, while no violated pose has been shown", () => {
    const view = render(<PoseMap box={BOX} requirementMm={1.5} poses={POSES.slice(0, 1)} current={POSES[0]} />);
    expect(view.container.querySelector("[data-first-violated]")).toBeNull();
    expect(screen.getByText(/no violated pose/i).textContent).toBe("No violated pose among the 1 pose shown so far.");
  });

  it("draws an empty box before the replay starts, with its axes", () => {
    const view = render(<PoseMap box={BOX} requirementMm={1.5} poses={[]} current={undefined} />);
    expect(dots(view.container)).toHaveLength(0);
    expect(view.container.textContent).toContain("Offset (mm)");
    expect(view.container.textContent).toContain("Angle (deg)");
    expect(view.container.textContent).toContain("-1.2");
    expect(view.container.textContent).toContain("90");
    expect(screen.getByText(/no violated pose/i).textContent).toBe("No violated pose among the 0 poses shown so far.");
  });

  it("describes the picture as an image and puts no gap in it that the record does not hold", () => {
    const view = render(<PoseMap box={BOX} requirementMm={1.5} poses={POSES} current={undefined} />);
    const picture = view.container.querySelector("svg[role=img]") as SVGElement;
    expect(picture.getAttribute("aria-label")).toBe(
      "Poses shown so far on the box of 0 to 90 deg and -1.2 to 1.2 mm: 3 distinct poses, 1 violated.",
    );
  });
});
