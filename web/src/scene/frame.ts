/**
 * The camera distance at which a bounding diagonal of `size` fills the frame. A landscape frame is
 * limited by its height, a portrait frame by its width, so the pieces stay whole at a phone width.
 * `margin` is the share of room left around them: 1 is edge to edge.
 */
export function fitDistance(size: number, fovDeg: number, aspect: number, margin: number): number {
  const halfFov = (fovDeg * Math.PI) / 360;
  const limit = Math.min(1, Math.max(aspect, 0.05));
  return (size * margin) / (2 * Math.tan(halfFov) * limit);
}
