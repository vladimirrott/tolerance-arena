import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import path from "node:path";

/**
 * The public demo build (issue 17). It is served from https://vladimirrott.github.io/tolerance-arena/demo/,
 * so every URL is relative (`base: "./"`). It publishes only `public-demo/` (recorded kernel results)
 * and inlines no asset, so a data file is always a real file that scripts/check_demo.py can find.
 */
export default defineConfig({
  root: path.resolve(__dirname, "demo"),
  base: "./",
  publicDir: path.resolve(__dirname, "public-demo"),
  plugins: [react()],
  build: {
    outDir: path.resolve(__dirname, "dist-demo"),
    emptyOutDir: true,
    assetsInlineLimit: 0,
  },
});
