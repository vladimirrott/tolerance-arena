// SPDX-License-Identifier: EUPL-1.2
import { Vector3 } from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import { formatNumber } from "../lib/formatNumber";

export interface StoredGap {
  distanceMm: number | null;
  resultId: string | null;
  /**
   * The requirement the gap is read against. When it is given the label is the large figure of the
   * view: the gap, with the requirement under it and no result identifier. The identifier belongs
   * to the verdict panel. Without it the label keeps its one-line form with the identifier.
   */
  requirementMm?: number | null;
}

export function makeGapLabel(points: readonly Vector3[], result: StoredGap | null): CSS2DObject | null {
  if (points.length !== 2 || result?.distanceMm == null || !Number.isFinite(result.distanceMm)) return null;
  const requirement = result.requirementMm;
  const hasRequirement = requirement != null && Number.isFinite(requirement);
  if (!hasRequirement && !result.resultId) return null;
  const element = document.createElement("div");
  if (hasRequirement) {
    element.className = "scene-label scene-label-gap";
    const value = document.createElement("b");
    value.className = "scene-label-value";
    value.textContent = `${formatNumber(result.distanceMm)} mm`;
    const note = document.createElement("span");
    note.className = "scene-label-requirement";
    note.textContent = `requirement ${formatNumber(requirement)} mm`;
    element.append(value, " ", note);
  } else {
    element.className = "scene-label";
    element.textContent = `${formatNumber(result.distanceMm)} mm · ${result.resultId}`;
  }
  const label = new CSS2DObject(element);
  label.position.copy(points[0]).add(points[1]).multiplyScalar(0.5);
  return label;
}
