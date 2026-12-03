const POSE_NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$/;

/** The data directory of the sample pin pose, shown when the address names no pose. */
export const DEFAULT_POSE_DIRECTORY = "data/pose";

export class PoseNameError extends Error {
  readonly code = "invalid_pose_name";

  constructor(name: string) {
    super(
      `invalid_pose_name: the pose parameter must be 1 to 64 letters, digits, "_", "." or "-" ` +
        `and start with a letter or a digit, got ${JSON.stringify(name)}`,
    );
    this.name = "PoseNameError";
  }
}

/**
 * The directory under `data/` that holds one exported pose.
 *
 * `?pose=NAME` selects `data/NAME`. The name is one path segment from a closed set of characters,
 * so it cannot hold a slash, a backslash, a scheme or a parent reference. Without the parameter
 * the viewer shows `data/pose`, the committed pin sample.
 */
export function poseDirectory(search: string): string {
  const name = new URLSearchParams(search).get("pose");
  if (name === null) return DEFAULT_POSE_DIRECTORY;
  if (!POSE_NAME.test(name)) throw new PoseNameError(name);
  return `data/${name}`;
}
