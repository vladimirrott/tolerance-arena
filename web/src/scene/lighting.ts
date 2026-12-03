// SPDX-License-Identifier: EUPL-1.2
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import type { Quality } from "./quality";

/** A soft radial gradient used as a scene backdrop (inner glow to vignette edge) and as the alpha of the floor. */
export function radialTexture(inner: string, outer: string): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 512;
  const context = canvas.getContext("2d");
  if (context) {
    const gradient = context.createRadialGradient(256, 256, 0, 256, 256, 256);
    gradient.addColorStop(0, inner);
    gradient.addColorStop(1, outer);
    context.fillStyle = gradient;
    context.fillRect(0, 0, 512, 512);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

export function createStudioLights(centre: THREE.Vector3, size: number, quality: Quality, groundY = centre.y - size * 0.51) {
  const sky = new THREE.HemisphereLight();
  sky.intensity = 0.55;
  const rim = new THREE.DirectionalLight(0xffffff, 1.1);
  rim.target.position.copy(centre);
  const key = new THREE.DirectionalLight(0xffffff, 0.9);
  key.position.copy(centre).add(new THREE.Vector3(size, size * 2, size));
  key.target.position.copy(centre);
  key.castShadow = quality === "high";
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.camera.left = -size;
  key.shadow.camera.right = size;
  key.shadow.camera.top = size;
  key.shadow.camera.bottom = -size;
  key.shadow.camera.far = size * 10;
  key.shadow.bias = -0.0001;
  const fade = radialTexture("white", "black");
  const ground = new THREE.Mesh(
    new THREE.CircleGeometry(size * 1.1, 64),
    new THREE.MeshStandardMaterial({ color: 0x777777, roughness: 0.55, metalness: 0.05, transparent: true, alphaMap: fade, opacity: 0.8 }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.copy(centre);
  ground.position.y = groundY;
  ground.receiveShadow = true;
  ground.renderOrder = 1;
  return { sky, key, rim, ground, dispose() { ground.geometry.dispose(); ground.material.dispose(); fade.dispose(); } };
}

export function createStudioEnvironment(renderer: THREE.WebGLRenderer) {
  const generator = new THREE.PMREMGenerator(renderer);
  const room = new RoomEnvironment();
  const target = generator.fromScene(room);
  room.dispose();
  generator.dispose();
  return target;
}
