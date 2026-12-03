// SPDX-License-Identifier: EUPL-1.2
import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import { gzipSync } from "node:zlib";
import { compareSizes } from "./bundle-compare.ts";

function bundleSize(directory) {
  const assets = resolve(directory, "assets");
  const files = readdirSync(assets).filter((name) => name.endsWith(".js"));
  if (files.length === 0) throw new Error(`No JavaScript bundles in ${assets}`);
  return files.reduce((sum, name) => sum + gzipSync(readFileSync(resolve(assets, name))).length, 0);
}

const [beforeDir, afterDir] = process.argv.slice(2);
if (!beforeDir || !afterDir) throw new Error("Usage: bundle-size.mjs BEFORE_DIST AFTER_DIST");
const before = bundleSize(beforeDir);
const after = bundleSize(afterDir);
console.log(`JavaScript gzip: before ${before} bytes, after ${after} bytes, growth ${after - before} bytes`);
if (!compareSizes(before, after)) process.exitCode = 1;
