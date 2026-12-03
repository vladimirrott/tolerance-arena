import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { CSS2DRenderer } from "three/addons/renderers/CSS2DRenderer.js";
import type { Manifest, Piece } from "../manifest/parseManifest";
import type { ThemeMode } from "../theme/useTheme";
import { assemblePose } from "./assemblePose";
import { transformPoint, type Point3 } from "./placePiece";
import { partToken } from "./partTokens";
import { SceneError } from "./sceneError";

export { SceneError };

export interface SceneApi {
  resetCamera: () => void;
  setTheme: (mode: ThemeMode) => void;
  setWitnessPoints: (points: readonly Point3[] | null) => void;
  dispose: () => void;
}

export interface SceneOptions {
  canvas: HTMLCanvasElement;
  manifest: Manifest;
  pieceUrl: (fileName: string) => string;
  theme: ThemeMode;
}

function token(name: string): string {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  if (!value) throw new SceneError("missing_token", name);
  return value;
}

/** One material per colour token, so two pieces with one token share it. */
type Materials = Map<string, THREE.MeshStandardMaterial | THREE.MeshBasicMaterial>;

function materialFor(
  manifest: Manifest,
  piece: Piece,
  index: number,
  materials: Materials,
): THREE.Material {
  const tokenName = partToken(manifest, piece, index);
  let material = materials.get(tokenName);
  if (!material) {
    material = new THREE.MeshStandardMaterial({
      color: token(tokenName),
      roughness: 0.72,
      metalness: 0.08,
    });
    materials.set(tokenName, material);
  }
  return material;
}

function applySceneColors(
  scene: THREE.Scene,
  sky: THREE.HemisphereLight,
  key: THREE.DirectionalLight,
  materials: Materials,
  witnessMaterial?: THREE.MeshStandardMaterial,
) {
  scene.background = new THREE.Color(token("--scene-background"));
  sky.color.set(token("--scene-sky"));
  sky.groundColor.set(token("--scene-ground"));
  key.color.set(token("--scene-key"));
  for (const [tokenName, material] of materials) {
    material.color.set(token(tokenName));
  }
  witnessMaterial?.color.set(token("--color-gap"));
}

/** Build the Three.js scene. The only piece transform is the manifest matrix. */
export async function createScene(options: SceneOptions): Promise<SceneApi> {
  const { canvas, manifest, pieceUrl } = options;

  let renderer: THREE.WebGLRenderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  } catch (error) {
    throw new SceneError(
      "scene_unavailable",
      error instanceof Error ? error.message : "WebGL is not available",
    );
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(45, 1, 0.0001, 1000);
  const controls = new OrbitControls(camera, canvas);
  const reducedMotion =
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  controls.enableDamping = !reducedMotion;
  controls.dampingFactor = 0.12;

  const sky = new THREE.HemisphereLight();
  const key = new THREE.DirectionalLight();
  key.position.set(1, 2, 1.5);
  scene.add(sky, key);

  const materials: Materials = new Map();
  applySceneColors(scene, sky, key, materials);

  const objects = new Map<string, THREE.Object3D>();

  const witnessRoot = new THREE.Group();
  witnessRoot.name = "witness-points";
  scene.add(witnessRoot);
  const witnessMaterial = new THREE.MeshStandardMaterial({
    color: token("--color-gap"),
    roughness: 0.5,
    metalness: 0.0,
  });
  let markerRadius = 0.001;

  const loader = new GLTFLoader();
  for (const piece of manifest.pieces) {
    try {
      const gltf = await loader.loadAsync(pieceUrl(piece.fileName));
      objects.set(piece.name, gltf.scene);
    } catch (error) {
      renderer.dispose();
      throw new SceneError(
        "piece_load_failed",
        `${piece.name}: ${piece.fileName}: ${
          error instanceof Error ? error.message : "request failed"
        }`,
      );
    }
  }
  const gapMaterial = new THREE.MeshBasicMaterial({ color: token("--color-gap") });
  materials.set("--color-gap", gapMaterial);
  const posed = assemblePose(manifest, objects, {
    material: (piece, index) => materialFor(manifest, piece, index, materials),
    gapMaterial,
  });
  const root = posed.root;
  scene.add(root);

  let labelRenderer: CSS2DRenderer | null = null;
  if (posed.labels.length > 0) {
    labelRenderer = new CSS2DRenderer();
    labelRenderer.domElement.className = "scene-labels";
    (canvas.parentElement ?? document.body).appendChild(labelRenderer.domElement);
  }

  root.updateMatrixWorld(true);
  const bounds = new THREE.Box3().setFromObject(root);
  const centre = bounds.getCenter(new THREE.Vector3());
  const size = Math.max(bounds.getSize(new THREE.Vector3()).length(), 1e-4);
  markerRadius = size * 0.012;
  const distance = size / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
  const direction = new THREE.Vector3(1, 0.75, 1).normalize();
  const homePosition = centre.clone().addScaledVector(direction, distance * 1.5);

  camera.near = size / 1000;
  camera.far = size * 1000;
  camera.position.copy(homePosition);
  camera.updateProjectionMatrix();
  controls.target.copy(centre);
  controls.minDistance = size * 0.05;
  controls.maxDistance = size * 30;
  controls.update();

  const resize = () => {
    const parent = canvas.parentElement;
    const width = Math.max(parent?.clientWidth ?? canvas.clientWidth, 1);
    const height = Math.max(parent?.clientHeight ?? canvas.clientHeight, 1);
    renderer.setSize(width, height, false);
    labelRenderer?.setSize(width, height);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };
  resize();
  const observer =
    typeof ResizeObserver === "undefined" ? null : new ResizeObserver(resize);
  observer?.observe(canvas.parentElement ?? canvas);

  renderer.setAnimationLoop(() => {
    controls.update();
    renderer.render(scene, camera);
    labelRenderer?.render(scene, camera);
  });

  return {
    resetCamera: () => {
      camera.position.copy(homePosition);
      controls.target.copy(centre);
      controls.update();
    },
    setTheme: () => {
      applySceneColors(scene, sky, key, materials, witnessMaterial);
    },
    setWitnessPoints: (points: readonly Point3[] | null) => {
      for (const child of [...witnessRoot.children]) {
        witnessRoot.remove(child);
        const mesh = child as THREE.Mesh;
        if (mesh.isMesh) mesh.geometry.dispose();
      }
      if (!points) return;
      for (const point of points) {
        const marker = new THREE.Mesh(
          new THREE.SphereGeometry(markerRadius, 16, 12),
          witnessMaterial,
        );
        const [x, y, z] = transformPoint(point, manifest.cadToView);
        marker.position.set(x, y, z);
        witnessRoot.add(marker);
      }
    },
    dispose: () => {
      renderer.setAnimationLoop(null);
      observer?.disconnect();
      controls.dispose();
      labelRenderer?.domElement.remove();
      root.traverse((child) => {
        const mesh = child as THREE.Mesh;
        if (mesh.isMesh) mesh.geometry.dispose();
      });
      witnessRoot.traverse((child) => {
        const mesh = child as THREE.Mesh;
        if (mesh.isMesh) mesh.geometry.dispose();
      });
      witnessMaterial.dispose();
      for (const material of materials.values()) material.dispose();
      renderer.dispose();
    },
  };
}