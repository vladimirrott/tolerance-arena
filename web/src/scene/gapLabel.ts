// SPDX-License-Identifier: EUPL-1.2
import { Vector3 } from "three";
import { CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import { formatNumber } from "../lib/formatNumber";

export interface StoredGap { distanceMm: number | null; resultId: string | null }

export function makeGapLabel(points: readonly Vector3[], result: StoredGap | null): CSS2DObject | null {
  if (points.length !== 2 || result?.distanceMm == null || !Number.isFinite(result.distanceMm) || !result.resultId) return null;
  const element = document.createElement("div");
  element.className = "scene-label";
  element.textContent = `${formatNumber(result.distanceMm)} mm · ${result.resultId}`;
  const label = new CSS2DObject(element);
  label.position.copy(points[0]).add(points[1]).multiplyScalar(0.5);
  return label;
}
