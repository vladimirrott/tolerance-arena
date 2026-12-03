import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { CSS2DRenderer } from "three/addons/renderers/CSS2DRenderer.js";
import type { Manifest, Piece } from "../manifest/parseManifest";
import type { ThemeMode } from "../theme/useTheme";
import { assemblePose, gapMarker } from "./assemblePose";
import { transformPoint, type Point3 } from "./placePiece";
import { partToken } from "./partTokens";
import { SceneError } from "./sceneError";
import { updateShell } from "./shell";
import { metalMaterial } from "./materials";
import { makeClip } from "./clip";
import { cameraAt } from "./tour";
import { chooseQuality } from "./quality";
import { createStudioEnvironment, createStudioLights } from "./lighting";
import { createPostfx } from "./postfx";
import { makeGhost } from "./ghost";
import { pinPlacement, sweepBounds } from "./pinPose";
import { makeGapLabel, type StoredGap } from "./gapLabel";

import type { LatticeCell, Verdict } from "../map/parseLattice";
import { buildOrbitPath } from "./orbitPath";
import { applyPieceVisibility, type PieceEntry } from "./pieceVisibility";
import { buildGapRibbon, IDENTITY_MATRIX } from "./witness";

export { SceneError };

export interface SceneApi {
  resetCamera: () => void;
  setTheme: (mode: ThemeMode) => void;
  setWitnessPoints: (points: readonly Point3[] | null) => void;
  setStoredGap: (result: StoredGap | null) => void;
  setClearance: (minimumMm: number | null, verdict: string | null) => void;
  /** Turn the pin to a recorded angle; the exported mesh holds `exportedAngleDeg`. Pass `redraw: false` when `seek` follows. */
  setPinAngle: (angleDeg: number, exportedAngleDeg: number, redraw?: boolean) => void;
  /** Frame the tour camera on the pin at every recorded angle, and let it push in toward the focus points without drawing them. */
  setSweepAngles: (anglesDeg: readonly number[], exportedAngleDeg: number, focusPointsMm?: readonly Point3[] | null) => void;
  /** Draw the tour camera at a clip time (the same call as `window.__arenaClip.seek`). */
  seek: (ms: number) => void;
  setPieceVisibility: (visibility: Readonly<Record<string, boolean>>, isolated: string | null) => void;
  setGapRibbon: (pointA: Point3, pointB: Point3, verdict: Verdict) => void;
  setGapRibbonFromViewPoints: (pointA: Point3, pointB: Point3, verdict: Verdict) => void;
  clearGapRibbon: () => void;
  setOrbitPath: (cells: readonly LatticeCell[], offsetMm: number) => void;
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
    material = metalMaterial(token(tokenName));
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
  witnessMaterial?.emissive.set(token("--color-gap"));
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

  const gl = renderer.getContext();
  const debugInfo = gl.getExtension("WEBGL_debug_renderer_info");
  const rendererName = debugInfo ? String(gl.getParameter(debugInfo.UNMASKED_RENDERER_WEBGL)) : "";
  const quality = chooseQuality(new URLSearchParams(window.location.search).get("quality"), reducedMotion, rendererName);
  renderer.shadowMap.enabled = quality === "high";
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  const environment = createStudioEnvironment(renderer);
  scene.environment = environment.texture;
  const materials: Materials = new Map();

  const objects = new Map<string, THREE.Object3D>();

  const witnessRoot = new THREE.Group();
  witnessRoot.name = "witness-points";
  scene.add(witnessRoot);
  const witnessMaterial = new THREE.MeshStandardMaterial({
    color: token("--color-gap"),
    roughness: 0.5,
    metalness: 0.0,
    emissive: token("--color-gap"),
    emissiveIntensity: 2,
  });
  let markerRadius = 0.001;

  const gapRibbonRoot = new THREE.Group();
  gapRibbonRoot.name = "gap-ribbon-root";
  scene.add(gapRibbonRoot);
  const clearGapRibbonChildren = () => {
    for (const child of [...gapRibbonRoot.children]) {
      gapRibbonRoot.remove(child);
      const line = child as THREE.Line;
      line.geometry.dispose();
      (line.material as THREE.Material).dispose();
    }
  };

  const orbitPathRoot = new THREE.Group();
  orbitPathRoot.name = "orbit-path-root";
  scene.add(orbitPathRoot);

  const pieceEntries: PieceEntry[] = [];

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
  for (const [name, object] of posed.pieces) pieceEntries.push({ name, object });
  const ghostRoot = new THREE.Group();
  root.add(ghostRoot);
  const postfx = quality === "high" ? createPostfx(renderer, scene, camera, [...posed.pieces.values()], [witnessRoot, ghostRoot, ...(posed.gap ? [posed.gap.object] : [])]) : null;

  const labelRenderer = new CSS2DRenderer();
  labelRenderer.domElement.className = "scene-labels";
  (canvas.parentElement ?? document.body).appendChild(labelRenderer.domElement);
  const labelRoot = new THREE.Group();
  scene.add(labelRoot);
  let storedGap: StoredGap | null = null;
  let labelPoints: THREE.Vector3[] = [];
  const refreshLabel = () => {
    labelRoot.clear();
    const label = makeGapLabel(labelPoints, storedGap);
    if (label) labelRoot.add(label);
  };
  const clearGhost = () => {
    ghostRoot.traverse((child) => {
      const mesh = child as THREE.Mesh;
      if (mesh.isMesh) (mesh.material as THREE.Material).dispose();
    });
    ghostRoot.clear();
  };
  const refreshGhost = (verdict: string | null) => {
    clearGhost();
    const pin = posed.pieces.get("pin");
    const ghost = pin && makeGhost(pin, verdict, token("--color-gap"));
    if (ghost) ghostRoot.add(ghost);
  };

  root.updateMatrixWorld(true);
  const obstacle = posed.pieces.get("obstacle");
  const obstacleBounds = obstacle ? new THREE.Box3().setFromObject(obstacle) : null;
  const shellRoot = new THREE.Group();
  scene.add(shellRoot);
  let clearance: { minimumMm: number | null; verdict: string | null } = { minimumMm: null, verdict: null };
  const refreshShell = () => {
    if (obstacleBounds) updateShell(shellRoot, obstacleBounds, manifest.obstacleRadiusMm, clearance.minimumMm, clearance.verdict, token("--color-violation"), token("--scene-key"));
  };
  const bounds = new THREE.Box3().setFromObject(root);
  const centre = bounds.getCenter(new THREE.Vector3());
  const size = Math.max(bounds.getSize(new THREE.Vector3()).length(), 1e-4);
  const studio = createStudioLights(centre, size, quality);
  const { sky, key } = studio;
  scene.add(sky, key, key.target, studio.ground);
  applySceneColors(scene, sky, key, materials);
  studio.ground.material.color.set(token("--scene-ground"));
  root.traverse((child) => {
    const mesh = child as THREE.Mesh;
    if (mesh.isMesh) mesh.castShadow = quality === "high";
  });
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
    postfx?.setSize(width, height);
    labelRenderer?.setSize(width, height);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };
  resize();
  const observer =
    typeof ResizeObserver === "undefined" ? null : new ResizeObserver(resize);
  observer?.observe(canvas.parentElement ?? canvas);

  const draw = () => {
    if (postfx) postfx.render();
    else renderer.render(scene, camera);
    labelRenderer?.render(scene, camera);
  };
  let tourWitness = centre.clone();
  let tourCentre = centre.clone();
  let tourFocus: THREE.Vector3 | null = null;
  let tourSize = size;
  const clip = makeClip((ms) => {
    const view = cameraAt(ms, tourCentre.toArray() as [number, number, number], tourWitness.toArray() as [number, number, number], tourSize);
    camera.position.fromArray(view.position);
    controls.target.fromArray(view.target);
    camera.lookAt(controls.target);
    draw();
  });
  const clipWindow = window as Window & { __arenaClip?: typeof clip };
  clipWindow.__arenaClip = clip;
  controls.enableDamping = false;
  controls.addEventListener("change", draw);
  draw();

  const pinHolder = posed.pieces.get("pin")?.parent ?? null;
  return {
    setPinAngle: (angleDeg, exportedAngleDeg, redraw = true) => {
      if (!pinHolder) return;
      pinHolder.matrix.copy(pinPlacement(angleDeg, exportedAngleDeg));
      pinHolder.updateMatrixWorld(true);
      if (redraw) draw();
    },
    setSweepAngles: (anglesDeg, exportedAngleDeg, focusPointsMm = null) => {
      if (focusPointsMm?.length) {
        tourFocus = new THREE.Vector3();
        for (const point of focusPointsMm) tourFocus.add(new THREE.Vector3(...transformPoint(point, manifest.cadToView)));
        tourFocus.multiplyScalar(1 / focusPointsMm.length);
        tourWitness.copy(tourFocus);
      }
      const pin = posed.pieces.get("pin");
      if (!pin) return;
      const box = sweepBounds(new THREE.Box3().setFromObject(pin), anglesDeg, exportedAngleDeg).union(bounds);
      box.getCenter(tourCentre);
      tourSize = Math.max(box.getSize(new THREE.Vector3()).length(), 1e-4);
    },
    seek: (ms) => {
      void clip.seek(ms);
    },
    setStoredGap: (result) => {
      storedGap = result;
      refreshLabel();
      draw();
    },
    setClearance: (minimumMm, verdict) => {
      clearance = { minimumMm, verdict };
      refreshShell();
      refreshGhost(verdict);
      draw();
    },
    resetCamera: () => {
      camera.position.copy(homePosition);
      controls.target.copy(centre);
      controls.update();
      draw();
    },
    setTheme: () => {
      applySceneColors(scene, sky, key, materials, witnessMaterial);
      studio.ground.material.color.set(token("--scene-ground"));
      refreshShell();
      refreshGhost(clearance.verdict);
      draw();
    },
    setWitnessPoints: (points: readonly Point3[] | null) => {
      for (const child of [...witnessRoot.children]) {
        witnessRoot.remove(child);
        child.traverse((object) => {
          const mesh = object as THREE.Mesh;
          if (mesh.isMesh) mesh.geometry.dispose();
        });
      }
      if (!points) { labelPoints = []; refreshLabel(); tourWitness.copy(tourFocus ?? centre); draw(); return; }
      const transformed = points.map((point) => new THREE.Vector3(...transformPoint(point, manifest.cadToView)));
      labelPoints = transformed;
      refreshLabel();
      tourWitness.set(0, 0, 0);
      for (const point of transformed) tourWitness.add(point);
      if (transformed.length) tourWitness.multiplyScalar(1 / transformed.length);
      if (transformed.length === 2) {
        const gap = gapMarker(transformed[0], transformed[1], markerRadius * 0.4, witnessMaterial);
        if (gap) witnessRoot.add(gap.object);
      }
      draw();
    },
    setPieceVisibility: (visibility, isolated) => {
      applyPieceVisibility(pieceEntries, visibility, isolated);
    },
    setGapRibbon: (pointA: Point3, pointB: Point3, verdict: Verdict) => {
      clearGapRibbonChildren();
      const color = token(verdict === "violated" ? "--color-violation" : "--color-gap");
      const ribbon = buildGapRibbon(pointA, pointB, manifest.cadToView, color);
      gapRibbonRoot.add(ribbon.object);
    },
    setGapRibbonFromViewPoints: (pointA: Point3, pointB: Point3, verdict: Verdict) => {
      clearGapRibbonChildren();
      const color = token(verdict === "violated" ? "--color-violation" : "--color-gap");
      const ribbon = buildGapRibbon(pointA, pointB, IDENTITY_MATRIX, color);
      gapRibbonRoot.add(ribbon.object);
    },
    clearGapRibbon: () => {
      clearGapRibbonChildren();
    },
    setOrbitPath: (cells: readonly LatticeCell[], offsetMm: number) => {
      for (const child of [...orbitPathRoot.children]) {
        orbitPathRoot.remove(child);
        const line = child as THREE.Line;
        line.geometry.dispose();
        (line.material as THREE.Material).dispose();
      }
      if (cells.length === 0) return;
      const path = buildOrbitPath(cells, offsetMm);
      path.object.material = new THREE.LineBasicMaterial({ color: token("--color-gap") });
      orbitPathRoot.add(path.object);
    },
    dispose: () => {
      if (clipWindow.__arenaClip === clip) delete clipWindow.__arenaClip;
      controls.removeEventListener("change", draw);
      renderer.setAnimationLoop(null);
      observer?.disconnect();
      controls.dispose();
      labelRenderer?.domElement.remove();
      clearGhost();
      root.traverse((child) => {
        const mesh = child as THREE.Mesh;
        if (mesh.isMesh) mesh.geometry.dispose();
      });
      witnessRoot.traverse((child) => {
        const mesh = child as THREE.Mesh;
        if (mesh.isMesh) mesh.geometry.dispose();
      });
      if (obstacleBounds) updateShell(shellRoot, obstacleBounds, undefined, null, null, "", "");
      studio.dispose();
      environment.dispose();
      postfx?.dispose();
      for (const child of [...gapRibbonRoot.children, ...orbitPathRoot.children]) {
        const line = child as THREE.Line;
        line.geometry?.dispose();
        (line.material as THREE.Material | undefined)?.dispose();
      }
      witnessMaterial.dispose();
      for (const material of materials.values()) material.dispose();
      renderer.dispose();
    },
  };
}