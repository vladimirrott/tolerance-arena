// @vitest-environment node
import { BoxGeometry, Group, Mesh, MeshStandardMaterial } from "three";
import { describe, expect, it } from "vitest";
import { applyPieceVisibility, type PieceEntry } from "../src/scene/pieceVisibility";

function entry(name: string): PieceEntry {
  const group = new Group();
  const mesh = new Mesh(new BoxGeometry(1, 1, 1), new MeshStandardMaterial());
  group.add(mesh);
  return { name, object: group };
}

function opacityOf(entry: PieceEntry): number {
  let found = 1;
  entry.object.traverse((child) => {
    const mesh = child as Mesh;
    if ((mesh as unknown as { isMesh?: boolean }).isMesh) {
      found = (mesh.material as MeshStandardMaterial).opacity;
    }
  });
  return found;
}

describe("applyPieceVisibility", () => {
  it("hides a piece whose visibility entry is false and shows it when true", () => {
    const pieces = [entry("pin"), entry("obstacle")];
    applyPieceVisibility(pieces, { pin: false, obstacle: true }, null);
    expect(pieces[0].object.visible).toBe(false);
    expect(pieces[1].object.visible).toBe(true);
  });

  it("defaults a piece with no visibility entry to visible", () => {
    const pieces = [entry("pin")];
    applyPieceVisibility(pieces, {}, null);
    expect(pieces[0].object.visible).toBe(true);
  });

  it("dims every piece except the isolated one, without hiding either", () => {
    const pieces = [entry("pin"), entry("obstacle")];
    applyPieceVisibility(pieces, { pin: true, obstacle: true }, "pin");
    expect(pieces[0].object.visible).toBe(true);
    expect(pieces[1].object.visible).toBe(true);
    expect(opacityOf(pieces[0])).toBe(1);
    expect(opacityOf(pieces[1])).toBeLessThan(1);
  });

  it("restores full opacity once isolation is cleared", () => {
    const pieces = [entry("pin"), entry("obstacle")];
    applyPieceVisibility(pieces, { pin: true, obstacle: true }, "pin");
    applyPieceVisibility(pieces, { pin: true, obstacle: true }, null);
    expect(opacityOf(pieces[1])).toBe(1);
  });
});
