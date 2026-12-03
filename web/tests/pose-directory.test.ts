// @vitest-environment node
import { describe, expect, it } from "vitest";
import { poseDirectory, PoseNameError } from "../src/lib/poseDirectory";

describe("poseDirectory", () => {
  it("is the pin sample when the address names no pose", () => {
    expect(poseDirectory("")).toBe("data/pose");
    expect(poseDirectory("?other=1")).toBe("data/pose");
  });

  it.each(["family-hinged-flap-post", "step-hinge", "a", "Run_2.final", "0abc", "x".repeat(64)])(
    "reads the directory %s from the pose parameter",
    (name) => {
      expect(poseDirectory(`?pose=${name}`)).toBe(`data/${name}`);
    },
  );

  it("takes the first pose parameter", () => {
    expect(poseDirectory("?pose=one&pose=two")).toBe("data/one");
  });

  it.each([
    "",
    ".hidden",
    "-lead",
    "..",
    "../up",
    "a/b",
    "a%2Fb",
    "a%5Cb",
    "a b",
    "a:b",
    "https://elsewhere.example/x",
    "x".repeat(65),
    "caf%C3%A9",
  ])("refuses the name %j with a named error", (name) => {
    try {
      poseDirectory(`?pose=${name}`);
    } catch (error) {
      expect(error).toBeInstanceOf(PoseNameError);
      expect((error as PoseNameError).code).toBe("invalid_pose_name");
      return;
    }
    throw new Error(`expected ${name} to be refused`);
  });
});
