// SPDX-License-Identifier: EUPL-1.2
export type Quality = "high" | "low";
export function chooseQuality(forced: string | null, reduced: boolean, renderer: string): Quality {
  if (forced === "high" || forced === "low") return forced;
  return reduced || /swiftshader|llvmpipe|software/i.test(renderer) ? "low" : "high";
}
