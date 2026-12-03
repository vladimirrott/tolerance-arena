// Minimal Node built-in declarations. The reviewed lock has no @types/node,
// and this issue adds no dependency.
declare const __dirname: string;

declare module "node:fs" {
  export function existsSync(path: string): boolean;
  export function readFileSync(path: string, encoding: string): string;
  export function readFileSync(path: string): Uint8Array;
  export function readdirSync(path: string, options: { recursive: true }): string[];
  export function mkdtempSync(prefix: string): string;
  export function rmSync(
    path: string,
    options: { recursive?: boolean; force?: boolean },
  ): void;
}

declare module "node:path" {
  const path: {
    join: (...parts: string[]) => string;
    resolve: (...parts: string[]) => string;
  };
  export default path;
}

declare module "node:crypto" {
  export function createHash(algorithm: string): {
    update: (data: Uint8Array) => {
      digest: (encoding: string) => string;
    };
  };
}

declare module "node:os" {
  export function tmpdir(): string;
}