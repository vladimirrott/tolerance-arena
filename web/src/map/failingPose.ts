import type { Lattice, LatticeCell } from "./parseLattice";

/**
 * The first violated cell in a lattice, in document order, or `null` when none is violated.
 *
 * This is the one definition of "the stored failing pose" the gap map, the gap ribbon and the
 * orbit path all read, so the three views agree on the same cell.
 */
export function findFailingCell(lattice: Lattice): LatticeCell | null {
  return lattice.cells.find((cell) => cell.verdict === "violated") ?? null;
}
