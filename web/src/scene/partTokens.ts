import type { Manifest, Piece } from "../manifest/parseManifest";

/** The scene colour tokens an assembly part can take, in the order of the manifest's pieces. */
export const PART_TOKENS = [
  "--scene-pin",
  "--scene-obstacle",
  "--scene-part-c",
  "--scene-part-d",
] as const;

/**
 * The colour token of one piece.
 *
 * A pin manifest keeps the colours of the pin viewer: `pin`, `obstacle`, and one shared colour for
 * any other name. An assembly gives each part the token at its position among the pieces, wrapping
 * after four, so two parts of one assembly never share a colour until the fifth.
 */
export function partToken(manifest: Manifest, piece: Piece, index: number): string {
  if (manifest.assembly) return PART_TOKENS[index % PART_TOKENS.length];
  if (piece.name === "pin") return "--scene-pin";
  if (piece.name === "obstacle") return "--scene-obstacle";
  return "--scene-piece-other";
}
