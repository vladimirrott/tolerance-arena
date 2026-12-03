// SPDX-License-Identifier: EUPL-1.2
export function shellRadius(radius: number, requirement: number): number {
  return radius + requirement;
}
export function shellColor(verdict: string): string {
  return verdict === "violated" ? "--color-violation" : "--scene-key";
}

import { Box3, Color, CylinderGeometry, Mesh, ShaderMaterial, Vector3 } from "three";

export function createShell(bounds: Box3, radiusMm: number, requirementMm: number, color: string) {
  const size = bounds.getSize(new Vector3());
  const radius = shellRadius(radiusMm, requirementMm) / 1000;
  const geometry = new CylinderGeometry(radius, radius, size.y, 64, 1, true);
  const material = new ShaderMaterial({
    uniforms: { shellColor: { value: new Color(color) } },
    transparent: true,
    depthWrite: false,
    vertexShader: `varying vec3 vNormal; varying vec3 vView;
      void main() { vec4 view = modelViewMatrix * vec4(position, 1.0); vView = normalize(-view.xyz); vNormal = normalize(normalMatrix * normal); gl_Position = projectionMatrix * view; }`,
    fragmentShader: `uniform vec3 shellColor; varying vec3 vNormal; varying vec3 vView;
      void main() { float edge = pow(1.0 - abs(dot(normalize(vNormal), normalize(vView))), 2.0); gl_FragColor = vec4(shellColor, 0.08 + 0.55 * edge); }`,
  });
  const mesh = new Mesh(geometry, material);
  bounds.getCenter(mesh.position);
  return mesh;
}

export function updateShell(parent: import("three").Group, bounds: Box3, radius: number | undefined,
  requirement: number | null, verdict: string | null, violationColor: string, neutralColor: string): void {
  for (const child of [...parent.children]) {
    parent.remove(child);
    const mesh = child as Mesh<CylinderGeometry, ShaderMaterial>;
    mesh.geometry.dispose();
    mesh.material.dispose();
  }
  if (radius === undefined || requirement === null || verdict === null) return;
  parent.add(createShell(bounds, radius, requirement, shellColor(verdict) === "--color-violation" ? violationColor : neutralColor));
}
