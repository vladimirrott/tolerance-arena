// SPDX-License-Identifier: EUPL-1.2
import { MeshPhysicalMaterial } from "three";
export function metalMaterial(color: string): MeshPhysicalMaterial {
  return new MeshPhysicalMaterial({ color, metalness: 0.75, roughness: 0.38, clearcoat: 0.25 });
}
