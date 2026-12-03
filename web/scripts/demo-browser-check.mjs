// SPDX-License-Identifier: EUPL-1.2
// Real-browser check of the built public demo (issue 62).
//
//   node web/scripts/demo-browser-check.mjs --dist <built demo folder> [--shots <dir>] [--poster <dir>] [--phone-only]
//
// It serves the build from a small static server (gzip like a real host), then checks in Chromium:
//   1. the poster paints before the three.js chunk arrives (the chunk request is delayed),
//   2. with the network cut after load, the tour runs to its last frame and the scrubber goes live,
//   3. Skip tour, Replay tour, Play tour and the scrubber work from the keyboard,
//   4. a cold load transfers at most 1.5 MB (the number is printed).
// With --shots it writes the proof screenshots instead; with --poster it writes the two poster frames.
// Set CHROMIUM_PATH to a Chromium binary when the Playwright download does not match playwright-core.
// Run it by hand after `npm run build:demo`. A missing browser or build is a failure, never a skip.
import { createReadStream, existsSync, mkdirSync, readFileSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { gzipSync } from "node:zlib";

const MAX_COLD_BYTES = 1_500_000;
const TEXT_TYPES = new Set([".html", ".js", ".css", ".json", ".svg"]);
const TYPES = {
  ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png", ".glb": "model/gltf-binary", ".woff": "font/woff", ".woff2": "font/woff2",
};
const GL_FLAGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-webgl"];

function argument(name) {
  const at = process.argv.indexOf(name);
  return at === -1 ? null : process.argv[at + 1] ?? null;
}

function loadPlaywright() {
  const roots = [import.meta.url, process.env.PLAYWRIGHT_REQUIRE_FROM].filter(Boolean);
  for (const root of roots) {
    try {
      return createRequire(root.startsWith("file:") || root.endsWith("/") ? root : `${root}/`)("playwright-core");
    } catch { /* try the next root */ }
  }
  throw new Error("playwright-core not found: set PLAYWRIGHT_REQUIRE_FROM to a folder whose node_modules holds it");
}

/** Serve `dist` under /demo/ and count the bytes sent per request (after gzip). */
function startServer(dist) {
  const sent = [];
  const server = createServer((request, response) => {
    const url = new URL(request.url ?? "/", "http://localhost");
    let relative = decodeURIComponent(url.pathname);
    if (!relative.startsWith("/demo/")) { response.writeHead(404).end(); return; }
    relative = relative.slice("/demo/".length) || "index.html";
    if (relative.endsWith("/")) relative += "index.html";
    const file = path.resolve(dist, relative);
    if (!file.startsWith(path.resolve(dist) + path.sep) || !existsSync(file) || !statSync(file).isFile()) {
      response.writeHead(404).end();
      return;
    }
    const extension = path.extname(file);
    const headers = { "content-type": TYPES[extension] ?? "application/octet-stream", "cache-control": "no-store" };
    if (TEXT_TYPES.has(extension) && /\bgzip\b/.test(String(request.headers["accept-encoding"]))) {
      const body = gzipSync(readFileSync(file));
      response.writeHead(200, { ...headers, "content-encoding": "gzip", "content-length": body.length });
      response.end(body);
      sent.push({ url: relative, bytes: body.length });
    } else {
      const size = statSync(file).size;
      response.writeHead(200, { ...headers, "content-length": size });
      createReadStream(file).pipe(response);
      sent.push({ url: relative, bytes: size });
    }
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve({ server, sent, origin: `http://127.0.0.1:${server.address().port}` }));
  });
}

const problems = [];
function check(ok, message) {
  console.log(`${ok ? "ok" : "!!"} ${message}`);
  if (!ok) problems.push(message);
}

async function openPage(browser, { colorScheme = "dark", reducedMotion = "no-preference", width = 1440, height = 900 } = {}) {
  const context = await browser.newContext({ viewport: { width, height }, colorScheme, reducedMotion });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
  return { context, page, errors };
}

const sceneReady = (page) => page.waitForSelector('[data-testid="scene-canvas"][data-ready="true"]', { timeout: 30_000 });
const caption = (page) => page.locator('[aria-label="Tour caption"]');
const scrubber = (page) => page.getByRole("slider", { name: "Recorded pose" });
const scrubberLive = (page, timeout) => page.waitForFunction(() => !document.querySelector('input[aria-label="Recorded pose"]')?.disabled, null, { timeout });

async function checkPosterFirst(browser, origin) {
  const { context, page, errors } = await openPage(browser);
  let chunkServedAt = null;
  await context.route("**/assets/SceneCanvas-*.js", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 2500));
    chunkServedAt = Date.now();
    await route.continue();
  });
  await page.goto(`${origin}/demo/`, { waitUntil: "domcontentloaded" });
  await page.getByTestId("tour-poster").waitFor({ state: "visible", timeout: 10_000 });
  await page.waitForFunction(() => {
    const image = document.querySelector('[data-testid="tour-poster"]');
    return image instanceof HTMLImageElement && image.complete && image.naturalWidth > 0;
  }, null, { timeout: 10_000 });
  const paintedAt = Date.now();
  check(chunkServedAt === null, "poster is decoded and visible while the three.js chunk is still delayed");
  check((await page.getByTestId("scene-canvas").count()) === 0, "no scene canvas exists before the chunk arrives");
  await sceneReady(page);
  check(chunkServedAt !== null && paintedAt < chunkServedAt, "poster painted before the chunk was served");
  await page.waitForFunction(() => document.querySelector('[data-testid="tour-poster"]')?.getAttribute("data-hidden") === "true");
  check(errors.length === 0, `no console error while the chunk is delayed${errors.length ? `: ${errors[0]}` : ""}`);
  await context.close();
}

async function checkOfflineTour(browser, origin) {
  const { context, page, errors } = await openPage(browser);
  await page.goto(`${origin}/demo/`, { waitUntil: "load" });
  await sceneReady(page);
  await context.setOffline(true);
  const duration = await page.evaluate(() => window.__arenaClip?.durationMs);
  check(duration === 12000, `window.__arenaClip.durationMs is ${duration}`);
  check(await scrubber(page).isDisabled(), "scrubber is disabled while the tour plays");
  await page.waitForFunction(() => document.querySelector('[aria-label="Tour caption"]')?.textContent?.includes("one pose only"), null, { timeout: 40_000 });
  await scrubberLive(page, 5_000);
  const last = (await caption(page).textContent()) ?? "";
  check(/0\.8 mm/.test(last) && /1\.5 mm/.test(last) && /recorded\/verify-45-m1\.2\.json/.test(last), `the last frame reads the stored gap, the requirement and the result ID: ${last}`);
  check(await scrubber(page).isEnabled(), "scrubber is live at the last frame with the network cut");
  const before = await page.getByTestId("scrub-readout").textContent();
  await scrubber(page).focus();
  await page.keyboard.press("ArrowLeft");
  const after = (await page.getByTestId("scrub-readout").textContent()) ?? "";
  check(before !== after && /satisfied/.test(after), "an arrow key moves the scrubber to a recorded passing pose");
  await page.getByRole("button", { name: "Replay tour" }).focus();
  await page.keyboard.press("Enter");
  check(await scrubber(page).isDisabled(), "Replay tour by Enter locks the scrubber again");
  await page.getByRole("button", { name: "Skip tour" }).focus();
  await page.keyboard.press("Space");
  await scrubberLive(page, 5_000);
  check(true, "Skip tour by Space unlocks the scrubber");
  await page.getByRole("button", { name: "Replay tour" }).click();
  await page.keyboard.press("Escape");
  await scrubberLive(page, 5_000);
  check(true, "Escape skips a running tour");
  check(errors.length === 0, `no console error in the offline run${errors.length ? `: ${errors[0]}` : ""}`);
  await context.close();
}

async function checkReducedMotion(browser, origin) {
  const { context, page } = await openPage(browser, { reducedMotion: "reduce" });
  await page.goto(`${origin}/demo/`, { waitUntil: "load" });
  await sceneReady(page);
  const play = page.getByRole("button", { name: "Play tour", exact: true });
  await play.waitFor({ state: "visible", timeout: 10_000 });
  check(((await caption(page).textContent()) ?? "").includes("one pose only"), "reduced motion opens on the final frame");
  check(await scrubber(page).isDisabled(), "reduced motion keeps the scrubber off until the tour is played or skipped");
  await play.focus();
  await page.keyboard.press("Enter");
  await scrubberLive(page, 40_000);
  check(true, "Play tour by Enter runs the tour to the live scrubber");
  await context.close();
}

async function checkPhoneLayout(browser, origin) {
  const { context, page } = await openPage(browser, { width: 390, height: 844 });
  await page.goto(`${origin}/demo/`, { waitUntil: "load" });
  await sceneReady(page);
  const overflow = await page.evaluate(() => {
    const wide = [...document.querySelectorAll("body *")]
      .map((element) => ({ element, box: element.getBoundingClientRect() }))
      .filter(({ box }) => box.width > 0 && (box.right > window.innerWidth + 1 || box.left < -1))
      .slice(0, 5)
      .map(({ element, box }) => `${element.tagName}.${element.className} ${Math.round(box.left)}..${Math.round(box.right)}`);
    return { scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth, wide };
  });
  check(overflow.scrollWidth <= overflow.innerWidth, `no horizontal scroll at 390 px (${overflow.scrollWidth} of ${overflow.innerWidth}${overflow.wide.length ? `; wide: ${overflow.wide.join(", ")}` : ""})`);
  await context.close();
}

async function coldLoad(browser, origin, sent) {
  sent.length = 0;
  const { context, page } = await openPage(browser);
  await page.goto(`${origin}/demo/`, { waitUntil: "load" });
  await sceneReady(page);
  await page.waitForTimeout(500);
  const total = sent.reduce((sum, item) => sum + item.bytes, 0);
  console.log(`cold load transferred: ${total} bytes (${(total / 1e6).toFixed(3)} MB) in ${sent.length} requests`);
  for (const item of [...sent].sort((a, b) => b.bytes - a.bytes).slice(0, 6)) console.log(`   ${String(item.bytes).padStart(8)}  ${item.url}`);
  check(total <= MAX_COLD_BYTES, `cold load is at most ${MAX_COLD_BYTES} bytes`);
  await context.close();
}

/** Jump the page clock so each frame is deterministic and cheap to render, then screenshot. */
async function shoot(browser, origin, dir, scheme, size, label, moments) {
  const { context, page } = await openPage(browser, { colorScheme: scheme, width: size.width, height: size.height });
  await page.clock.install();
  await page.goto(`${origin}/demo/?quality=high`, { waitUntil: "load" });
  await sceneReady(page);
  await page.getByRole("button", { name: "Replay tour" }).click();
  await page.clock.pauseAt(new Date((await page.evaluate(() => Date.now())) + 3000));
  await page.clock.runFor(16);
  // The progress bar holds the tour time, so the steps below start from the true position.
  let at = await page.evaluate(() => Number(/scaleX\(([\d.]+)\)/.exec(document.querySelector(".tour-progress").style.transform)?.[1]) * 12000);
  for (const [name, ms] of moments) {
    if (ms > at) await page.clock.fastForward(Math.round(ms - at));
    at = ms;
    await page.waitForTimeout(400);
    const file = path.join(dir, `demo-tour-${label}-${name}-${scheme}.png`);
    await page.screenshot({ path: file, fullPage: false });
    console.log(`screenshot ${file}`);
  }
  await context.close();
}

async function writePosters(browser, origin, dir) {
  for (const scheme of ["dark", "light"]) {
    const { context, page } = await openPage(browser, { colorScheme: scheme, width: 1440, height: 900 });
    await page.clock.install();
    await page.goto(`${origin}/demo/?quality=high`, { waitUntil: "load" });
    await sceneReady(page);
    await page.getByRole("button", { name: "Replay tour" }).click();
    await page.clock.pauseAt(new Date((await page.evaluate(() => Date.now())) + 3000));
    await page.clock.fastForward(12_100);
    // The poster is the stage at the closing hold: scene and readout, without the live frame, border and vignette.
    await page.addStyleTag({ content: ".tour-stage::after { display: none; }" });
    await page.waitForTimeout(600);
    const box = await page.locator(".tour-stage").boundingBox();
    if (!box) throw new Error("no stage to capture");
    const file = path.join(dir, `poster-${scheme}.png`);
    await page.screenshot({ path: file, clip: { x: box.x + 1, y: box.y + 1, width: box.width - 2, height: box.height - 2 } });
    console.log(`poster ${file}`);
    await context.close();
  }
}

async function main() {
  const dist = argument("--dist");
  if (!dist || !existsSync(path.join(dist, "index.html"))) throw new Error("--dist must name a built demo folder with index.html");
  const { chromium } = loadPlaywright();
  const { server, sent, origin } = await startServer(path.resolve(dist));
  const browser = await chromium.launch({ args: GL_FLAGS, executablePath: process.env.CHROMIUM_PATH || undefined });
  try {
    const posterDir = argument("--poster");
    const shots = argument("--shots");
    if (posterDir) {
      mkdirSync(posterDir, { recursive: true });
      await writePosters(browser, origin, posterDir);
    } else if (shots) {
      mkdirSync(shots, { recursive: true });
      const moments = [["1-first-frame", 100], ["2-mid-tour", 4000], ["2b-violation-pulse", 5200], ["3-failing-pose", 8500], ["3b-hold", 11500], ["4-scrubber-live", 12100]];
      const phoneOnly = process.argv.includes("--phone-only");
      for (const scheme of phoneOnly ? [] : ["dark", "light"]) await shoot(browser, origin, shots, scheme, { width: 1440, height: 900 }, "1440", moments);
      await shoot(browser, origin, shots, "dark", { width: 390, height: 844 }, "390", [["2b-violation-pulse", 5200], ["3-failing-pose", 8500], ["3b-hold", 11500], ["4-scrubber-live", 12100]]);
    } else {
      await checkPosterFirst(browser, origin);
      await checkOfflineTour(browser, origin);
      await checkReducedMotion(browser, origin);
      await checkPhoneLayout(browser, origin);
      await coldLoad(browser, origin, sent);
    }
  } finally {
    await browser.close();
    server.close();
  }
}

try {
  await main();
} catch (error) {
  console.error(`!! ${error instanceof Error ? error.stack : error}`);
  process.exit(1);
}
if (problems.length > 0) {
  console.error(`!! ${problems.length} browser check(s) failed`);
  process.exit(1);
}
console.log("OK demo-browser-check");
