// SPDX-License-Identifier: EUPL-1.2
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import type { Quality } from "./quality";

export function createStudioLights(centre: THREE.Vector3, size: number, quality: Quality) {
  const sky = new THREE.HemisphereLight();
  const key = new THREE.DirectionalLight(0xffffff, 2);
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
  const ground = new THREE.Mesh(
    new THREE.CircleGeometry(size * 1.2, 64),
    new THREE.MeshStandardMaterial({ color: 0x777777, roughness: 1 }),
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.copy(centre);
  ground.position.y -= size * 0.51;
  ground.receiveShadow = true;
  return { sky, key, ground, dispose() { ground.geometry.dispose(); ground.material.dispose(); } };
}

export function createStudioEnvironment(renderer: THREE.WebGLRenderer) {
  const generator = new THREE.PMREMGenerator(renderer);
  const room = new RoomEnvironment();
  const target = generator.fromScene(room);
  room.dispose();
  generator.dispose();
  return target;
}
