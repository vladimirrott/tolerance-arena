// SPDX-License-Identifier: EUPL-1.2
import { Color, DoubleSide, Group, Matrix4, Mesh, ShaderMaterial, type Object3D } from "three";

/** The matrix that mirrors a point through the horizontal plane y = groundY. */
export function mirrorMatrix(groundY: number): Matrix4 {
  return new Matrix4().makeTranslation(0, groundY, 0).multiply(new Matrix4().makeScale(1, -1, 1)).multiply(new Matrix4().makeTranslation(0, -groundY, 0));
}

/** Opacity of the mirrored image at `depth` below the floor: full at the floor, zero at `reach`. */
export function fadeAlpha(depth: number, reach: number, strength: number): number {
  const x = Math.min(Math.max(depth / reach, 0), 1);
  return strength * (1 - x * x * (3 - 2 * x));
}

/** A cheap glossy floor: a mirrored, fading copy of the posed pieces drawn under a translucent ground. */
export function createReflection(source: Object3D, groundY: number, reach: number, color: string, strength: number) {
  const holder = new Group();
  holder.name = "floor-reflection";
  holder.matrixAutoUpdate = false;
  holder.matrix.copy(mirrorMatrix(groundY));
  const sourceNodes: Object3D[] = [];
  source.traverse((node) => sourceNodes.push(node));
  const copy = source.clone(true);
  const copyNodes: Object3D[] = [];
  copy.traverse((node) => copyNodes.push(node));
  const material = new ShaderMaterial({
    uniforms: { tint: { value: new Color(color) }, groundY: { value: groundY }, reach: { value: reach }, strength: { value: strength } },
    transparent: true,
    depthWrite: false,
    side: DoubleSide,
    vertexShader: `varying float vHeight;
      void main() { vec4 world = modelMatrix * vec4(position, 1.0); vHeight = world.y; gl_Position = projectionMatrix * viewMatrix * world; }`,
    fragmentShader: `uniform vec3 tint; uniform float groundY; uniform float reach; uniform float strength; varying float vHeight;
      void main() { float x = clamp((groundY - vHeight) / reach, 0.0, 1.0); gl_FragColor = vec4(tint, strength * (1.0 - x * x * (3.0 - 2.0 * x))); }`,
  });
  copy.traverse((node) => {
    const mesh = node as Mesh;
    if (mesh.isMesh) { mesh.material = material; mesh.castShadow = false; mesh.receiveShadow = false; mesh.renderOrder = -1; }
  });
  holder.add(copy);
  return {
    holder,
    /** The copy of a node of `source`, found by its place in the traversal. */
    twin: (node: Object3D): Object3D | null => copyNodes[sourceNodes.indexOf(node)] ?? null,
    setColor: (value: string) => material.uniforms.tint.value.set(value),
    dispose: () => material.dispose(),
  };
}
