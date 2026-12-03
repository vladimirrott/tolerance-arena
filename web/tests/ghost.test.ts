import { expect, it } from "vitest";
import { BoxGeometry, Group, Mesh, MeshBasicMaterial } from "three";
import { makeGhost } from "../src/scene/ghost";

it("copies the exported pin pose only for a stored violation", () => {
  const pin = new Group();
  pin.position.set(1, 2, 3);
  pin.add(new Mesh(new BoxGeometry(), new MeshBasicMaterial()));
  expect(makeGhost(pin, "satisfied", "#ff0000")).toBeNull();
  expect(makeGhost(pin, null, "#ff0000")).toBeNull();
  const ghost = makeGhost(pin, "violated", "#ff0000")!;
  expect(ghost.position.toArray()).toEqual([1, 2, 3]);
  const mesh = ghost.children[0] as Mesh<BoxGeometry, MeshBasicMaterial>;
  expect(mesh.geometry).toBe((pin.children[0] as Mesh).geometry);
  expect(mesh.material.transparent).toBe(true);
  expect(mesh.material.opacity).toBeLessThan(1);
  expect(mesh.material).not.toBe((pin.children[0] as Mesh).material);
});
