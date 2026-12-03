// SPDX-License-Identifier: EUPL-1.2
import { BackSide, Mesh, MeshBasicMaterial, type Object3D } from "three";

export function makeGhost(pin: Object3D, verdict: string | null, color: string): Object3D | null {
  if (verdict !== "violated") return null;
  const ghost = pin.clone(true);
  ghost.name = "failing-pose-ghost";
  const material = new MeshBasicMaterial({ color, transparent: true, opacity: 0.28, depthWrite: false, side: BackSide });
  ghost.traverse((child) => {
    const mesh = child as Mesh;
    if (mesh.isMesh) {
      mesh.material = material;
      mesh.scale.multiplyScalar(1.025);
    }
  });
  return ghost;
}
