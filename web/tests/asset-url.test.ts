import { afterEach, describe, expect, it } from "vitest";
import { assetUrl } from "../src/lib/assetUrl";

function setBase(href: string) {
  let base = document.querySelector("base");
  if (!base) {
    base = document.createElement("base");
    document.head.appendChild(base);
  }
  base.setAttribute("href", href);
}

afterEach(() => {
  document.querySelector("base")?.remove();
});

describe("assetUrl", () => {
  it("resolves a relative path against the document base", () => {
    setBase(`${window.location.origin}/nested/index.html`);
    expect(assetUrl("data/pose/manifest.json")).toBe(
      `${window.location.origin}/nested/data/pose/manifest.json`,
    );
  });

  it("refuses a base on another origin", () => {
    setBase("https://elsewhere.example/app/index.html");
    expect(() => assetUrl("data/pose/manifest.json")).toThrow(/cross_origin_refused/);
  });
});