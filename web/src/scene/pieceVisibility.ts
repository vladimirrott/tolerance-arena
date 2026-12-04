import type { Mesh, MeshStandardMaterial, Object3D } from "three";

export interface PieceEntry {
  name: string;
  object: Object3D;
}

const DIMMED_OPACITY = 0.15;

/**
 * Apply the piece panel's show/hide and isolate state to the loaded scene objects.
 *
 * Hiding a piece sets its own visibility and removes it from the scene outright. Isolating a
 * piece leaves every piece visible but reduces every other piece's material opacity, so the
 * panel and the 3D view always agree on the same two pieces of state.
 */
export function applyPieceVisibility(
  entries: readonly PieceEntry[],
  visibility: Readonly<Record<string, boolean>>,
  isolated: string | null,
): void {
  for (const { name, object } of entries) {
    object.visible = visibility[name] ?? true;
    const dim = isolated !== null && name !== isolated;
    object.traverse((child) => {
      const mesh = child as Mesh & { isMesh?: boolean };
      if (!mesh.isMesh || !mesh.material) return;
      const material = mesh.material as MeshStandardMaterial;
      // Three compiles an opaque material with its alpha forced to 1. Flipping `transparent` needs a
      // recompile, or the new opacity never reaches the canvas.
      if (material.transparent !== dim) {
        material.transparent = dim;
        material.needsUpdate = true;
      }
      material.opacity = dim ? DIMMED_OPACITY : 1;
    });
  }
}
