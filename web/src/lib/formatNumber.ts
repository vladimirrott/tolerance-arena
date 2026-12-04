/**
 * A stored number as text for the screen: ten significant digits, no trailing zeros and no
 * sign on zero. The exporter writes the full double, so this shortens the display only.
 */
export function formatNumber(value: number): string {
  return Number(value.toPrecision(10)).toString();
}

/**
 * A measured gap for the verdict header and the gap map: four decimals of a millimetre, no trailing
 * zeros. The exact value stays in the finding and in the result files.
 */
export function formatGap(value: number): string {
  return Number(value.toFixed(4)).toString();
}
