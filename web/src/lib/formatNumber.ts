/**
 * A stored number as text for the screen: ten significant digits, no trailing zeros and no
 * sign on zero. The exporter writes the full double, so this shortens the display only.
 */
export function formatNumber(value: number): string {
  return Number(value.toPrecision(10)).toString();
}
