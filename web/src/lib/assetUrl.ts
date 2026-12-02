const SCHEME = /^[a-z][a-z0-9+.-]*:/i;

/**
 * Resolve a static file relative to the document and keep it on this origin.
 *
 * The app is built with `base: "."`, so a relative path works from any mount
 * point. A path that would leave the origin is refused by name.
 */
export function assetUrl(relativePath: string): string {
  if (
    relativePath.length === 0 ||
    relativePath.startsWith("/") ||
    relativePath.startsWith("#") ||
    SCHEME.test(relativePath)
  ) {
    throw new Error(`invalid_asset_path: ${relativePath}`);
  }
  const url = new URL(relativePath, document.baseURI);
  if (url.origin !== window.location.origin) {
    throw new Error(`cross_origin_refused: ${url.origin}`);
  }
  return url.href;
}