// SPDX-License-Identifier: EUPL-1.2
import { Mesh, MeshBasicMaterial, Vector2, type Material, type Object3D, type PerspectiveCamera, type Scene, type WebGLRenderer } from "three";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutlinePass } from "three/addons/postprocessing/OutlinePass.js";
import { ShaderPass } from "three/addons/postprocessing/ShaderPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const BLOOM_STRENGTH = 0.45;

export function createPostfx(renderer: WebGLRenderer, scene: Scene, camera: PerspectiveCamera, pieces: Object3D[], luminous: Object3D[] = []) {
  const bloomComposer = new EffectComposer(renderer);
  bloomComposer.renderToScreen = false;
  bloomComposer.addPass(new RenderPass(scene, camera));
  const bloom = new UnrealBloomPass(new Vector2(1, 1), BLOOM_STRENGTH, 0.4, 0);
  bloomComposer.addPass(bloom);
  const composer = new EffectComposer(renderer);
  const combine = new ShaderPass({
    uniforms: { baseTexture: { value: null }, bloomTexture: { value: bloomComposer.renderTarget2.texture } },
    vertexShader: `varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`,
    fragmentShader: `uniform sampler2D baseTexture; uniform sampler2D bloomTexture; varying vec2 vUv; void main() { gl_FragColor = texture2D(baseTexture, vUv) + texture2D(bloomTexture, vUv); }`,
  }, "baseTexture");
  const outline = new OutlinePass(new Vector2(1, 1), scene, camera, pieces);
  const output = new OutputPass();
  composer.addPass(new RenderPass(scene, camera));
  composer.addPass(combine);
  composer.addPass(outline);
  composer.addPass(output);
  return {
    composer, bloomComposer, outline,
    /** Lift the bloom above its resting strength; 0 restores it. */
    setBloomLift(lift: number) { bloom.strength = BLOOM_STRENGTH + lift; },
    setSize(width: number, height: number) { composer.setSize(width, height); bloomComposer.setSize(width, height); },
    render() {
      const background = scene.background;
      scene.background = null;
      try { withBloomMask(scene, luminous, () => bloomComposer.render()); }
      finally { scene.background = background; }
      composer.render();
    },
    dispose() { bloom.dispose(); outline.dispose(); combine.dispose(); output.dispose(); bloomComposer.dispose(); composer.dispose(); },
  };
}
/** Temporarily black out non-emissive meshes while preserving their depth. */
export function withBloomMask(scene: Scene, selected: Object3D[], render: () => void): void {
  const selectedObjects = new Set<Object3D>();
  for (const root of selected) root.traverse((child) => selectedObjects.add(child));
  const black = new MeshBasicMaterial({ color: 0x000000 });
  const originals = new Map<Mesh, Material | Material[]>();
  scene.traverse((object) => {
    const mesh = object as Mesh;
    if (mesh.isMesh && !selectedObjects.has(mesh)) {
      originals.set(mesh, mesh.material);
      mesh.material = black;
    }
  });
  try { render(); } finally {
    for (const [mesh, material] of originals) mesh.material = material;
    black.dispose();
  }
}
