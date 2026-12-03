import { expect, it, vi } from "vitest";
import { Object3D, PerspectiveCamera, Scene, Vector2 } from "three";

vi.mock("three/addons/postprocessing/EffectComposer.js", () => ({ EffectComposer: class { passes: unknown[] = []; renderTarget2 = { texture: {} }; addPass(p: unknown) { this.passes.push(p); } setSize() {} render() {} dispose() {} } }));
vi.mock("three/addons/postprocessing/RenderPass.js", () => ({ RenderPass: class {} }));
vi.mock("three/addons/postprocessing/UnrealBloomPass.js", () => ({ UnrealBloomPass: class { threshold: number; constructor(_size: Vector2, _strength: number, _radius: number, threshold: number) { this.threshold = threshold; } dispose() {} } }));
vi.mock("three/addons/postprocessing/OutlinePass.js", () => ({ OutlinePass: class { selectedObjects: Object3D[]; constructor(_size: Vector2, _scene: Scene, _camera: PerspectiveCamera, pieces: Object3D[]) { this.selectedObjects = pieces; } dispose() {} } }));
vi.mock("three/addons/postprocessing/ShaderPass.js", () => ({ ShaderPass: class { needsSwap = true; dispose() {} } }));
vi.mock("three/addons/postprocessing/OutputPass.js", () => ({ OutputPass: class { dispose() {} } }));

it("configures the high quality passes and outlines the supplied pieces", async () => {
  const { createPostfx } = await import("../src/scene/postfx");
  const piece = new Object3D();
  const fx = createPostfx({} as never, new Scene(), new PerspectiveCamera(), [piece]);
  expect(fx.composer.passes).toHaveLength(4);
  expect(fx.outline.selectedObjects).toEqual([piece]);
  fx.dispose();
});

it("limits the bloom image to selected objects and restores other materials", async () => {
  const { withBloomMask } = await import("../src/scene/postfx");
  const { Group, Mesh, MeshBasicMaterial } = await import("three");
  const scene = new Scene();
  const piece = new Mesh(undefined, new MeshBasicMaterial());
  const selected = new Group();
  const witness = new Mesh(undefined, new MeshBasicMaterial());
  selected.add(witness);
  scene.add(piece, selected);
  const original = piece.material;
  const luminous = witness.material;
  withBloomMask(scene, [selected], () => {
    expect(piece.material).not.toBe(original);
    expect(witness.material).toBe(luminous);
  });
  expect(piece.material).toBe(original);
});

it("renders a masked bloom image before the normal scene", async () => {
  const { createPostfx } = await import("../src/scene/postfx");
  const { Group, Mesh, MeshBasicMaterial } = await import("three");
  const scene = new Scene();
  const piece = new Mesh(undefined, new MeshBasicMaterial());
  const witness = new Group();
  scene.add(piece, witness);
  const original = piece.material;
  const fx = createPostfx({} as never, scene, new PerspectiveCamera(), [piece], [witness]);
  const masked = vi.spyOn(fx.bloomComposer, "render").mockImplementation(() => {
    expect(piece.material).not.toBe(original);
  });
  const normal = vi.spyOn(fx.composer, "render").mockImplementation(() => {
    expect(piece.material).toBe(original);
  });
  fx.render();
  expect(masked).toHaveBeenCalledOnce();
  expect(normal).toHaveBeenCalledOnce();
  fx.dispose();
});

it("lets the selected gap ribbon contribute to bloom in both themes", async () => {
  const { createPostfx } = await import("../src/scene/postfx");
  const fx = createPostfx({} as never, new Scene(), new PerspectiveCamera(), []);
  const bloom = fx.bloomComposer.passes[1] as unknown as { threshold: number };
  expect(bloom.threshold).toBe(0);
  fx.dispose();
});
