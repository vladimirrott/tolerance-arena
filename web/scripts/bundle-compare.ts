// SPDX-License-Identifier: EUPL-1.2
export function compareSizes(before: number, after: number): boolean {
  return after - before <= 150_000;
}
