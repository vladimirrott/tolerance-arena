export class SceneError extends Error {
  readonly code: string;
  readonly detail: string;

  constructor(code: string, detail: string) {
    super(`${code}: ${detail}`);
    this.name = "SceneError";
    this.code = code;
    this.detail = detail;
  }
}
