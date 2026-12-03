'use strict';
// SPDX-License-Identifier: EUPL-1.2
// The frame recorder of the hero clip. It loads the built demo page (the public tour of the
// recorded failure), asks the page for the frame at each time of a schedule and writes one PNG per
// frame, so a software-rendered WebGL scene never drops a frame.
//
//   node hero-frames.cjs --dist DIR --schedule FILE --out DIR [--only-tour-ms T] [--size 840x688]
//
//   --dist       the built demo (web/ built with vite.demo.config.ts), served from a loopback port
//   --schedule   the JSON of `hero_timeline.py schedule`: { fps, frames: [{ frame, tour_ms }] }
//   --out        the folder that receives frame_00000.png, frame_00001.png, ...
//   --only-tour-ms T   write one frame, viewer.png, for the tour time T and stop
//   --size WxH   the viewer pane in pixels (default 840x688): the 3D stage on top and a caption
//                strip under it that shows the caption text the page itself displays
//
// The tour runs on the page clock. The recorder installs a controlled clock before the page loads
// and advances it to each tour time, so the page draws the pose, the clearance shell, the gap
// ribbon and the camera for exactly that time, then it calls window.__arenaClip.seek(t) to render
// the frame. Nothing about a frame is stored in this script: the page draws it from its recorded
// data. Set CHROMIUM_PATH (or RM_BROWSER) to the browser to drive. The module playwright is found
// on NODE_PATH, as for clips.cjs.

const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');

const { chromium } = require('playwright');
const { layout } = require('./hero-layout.cjs');

const TYPES = {
  '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json',
  '.svg': 'image/svg+xml', '.png': 'image/png', '.glb': 'model/gltf-binary', '.woff': 'font/woff',
  '.woff2': 'font/woff2',
};
const GL_FLAGS = [
  '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader',
  '--ignore-gpu-blocklist', '--enable-webgl',
];
const START_MS = 60000;

function argument(name, fallback = null) {
  const at = process.argv.indexOf(name);
  return at === -1 ? fallback : process.argv[at + 1] ?? fallback;
}

function serve(root) {
  const base = path.resolve(root);
  const server = http.createServer((request, response) => {
    const url = new URL(request.url ?? '/', 'http://localhost');
    let relative = decodeURIComponent(url.pathname);
    if (relative.endsWith('/')) relative += 'index.html';
    const file = path.resolve(base, `.${relative}`);
    if (!file.startsWith(base + path.sep) || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
      response.writeHead(404).end();
      return;
    }
    response.writeHead(200, { 'content-type': TYPES[path.extname(file)] ?? 'application/octet-stream', 'cache-control': 'no-store' });
    fs.createReadStream(file).pipe(response);
  });
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => resolve({ server, origin: `http://127.0.0.1:${server.address().port}` }));
  });
}

// The pane keeps only the stage and the caption of the page: the tour section is pinned over the
// whole viewport, its controls, progress bar, scrubber and the readout's scope line (the caption says it) are hidden, the stage grows to the pane
// and the caption fills a fixed strip.
function paneStyle(pane) {
  return `
    html, body { margin: 0 !important; overflow: hidden !important; }
    body { background: var(--color-background, #101418) !important; }
    .tour { position: fixed !important; left: 0; top: 0; z-index: 99999; width: ${pane.width}px; height: ${pane.height}px; gap: 0 !important; background: #101418; }
    .tour-stage { aspect-ratio: auto !important; height: ${pane.stage_height}px !important; max-height: none !important; min-height: 0 !important; border: 0 !important; border-radius: 0 !important; }
    .tour-bar, .tour-controls, .scrub, .tour-readout-scope { display: none !important; }
    .tour-lower { display: block !important; }
    .tour-caption { box-sizing: border-box !important; height: ${pane.caption_height}px !important; min-height: 0 !important; padding: ${pane.padding}px 16px !important; font-size: ${pane.font_size}px !important; line-height: ${pane.line_height}px !important; overflow: hidden !important; background: #161b21 !important; border-top: 1px solid #2b333d !important; }
  `;
}

async function main() {
  const dist = argument('--dist');
  const scheduleFile = argument('--schedule');
  const out = argument('--out');
  const only = argument('--only-tour-ms');
  const [width, height] = (argument('--size', '840x688')).split('x').map(Number);
  if (!dist || !out || (!scheduleFile && only === null)) {
    throw new Error('usage: hero-frames.cjs --dist DIR --schedule FILE --out DIR [--only-tour-ms T] [--size WxH]');
  }
  if (!fs.existsSync(path.join(dist, 'index.html'))) throw new Error(`${dist} holds no built demo (index.html)`);
  const frames = only !== null
    ? [{ frame: 0, tour_ms: Number(only) }]
    : JSON.parse(fs.readFileSync(scheduleFile, 'utf8')).frames;
  if (!Array.isArray(frames) || frames.length === 0) throw new Error('the schedule holds no frame');
  const pane = layout(width, height);
  fs.mkdirSync(out, { recursive: true });

  const { server, origin } = await serve(dist);
  const browser = await chromium.launch({
    headless: true,
    executablePath: process.env.CHROMIUM_PATH || process.env.RM_BROWSER || undefined,
    args: GL_FLAGS,
  });
  try {
    const context = await browser.newContext({ viewport: { width, height }, colorScheme: 'dark', reducedMotion: 'no-preference', deviceScaleFactor: 1 });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', (error) => errors.push(String(error)));
    page.on('console', (message) => { if (message.type() === 'error') errors.push(message.text()); });
    // A controlled clock: it runs while the page loads, then stands still until the recorder
    // advances it, so the tour below starts at a known time.
    await page.clock.install({ time: START_MS });
    await page.goto(`${origin}/`, { waitUntil: 'load' });
    await page.waitForSelector('[data-testid="scene-canvas"][data-ready="true"]', { timeout: 60000 });
    await page.waitForFunction(() => typeof window.__arenaClip?.seek === 'function', null, { timeout: 30000 });
    const now = await page.evaluate(() => Date.now());
    await page.clock.pauseAt(now + 1000);
    // "Replay tour" restarts the tour at the stopped clock. A DOM click needs no animation frame.
    await page.evaluate(() => {
      const button = [...document.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Replay tour');
      if (!button) throw new Error('the demo page has no Replay tour button');
      button.click();
    });
    await page.waitForTimeout(300);
    await page.clock.runFor(1);
    await page.addStyleTag({ content: paneStyle(pane) });
    let tourMs = 0;
    let written = 0;
    for (const row of frames) {
      if (row.tour_ms < tourMs) throw new Error(`the schedule goes back from ${tourMs} to ${row.tour_ms} ms at frame ${row.frame}`);
      let remaining = row.tour_ms - tourMs;
      // Advance in steps of one 60 Hz frame so the page runs every animation frame of the tour.
      while (remaining > 0) {
        const step = Math.min(remaining, 17);
        await page.clock.runFor(step);
        remaining -= step;
      }
      tourMs = row.tour_ms;
      await page.evaluate(async (ms) => { await window.__arenaClip.seek(ms); }, tourMs);
      const name = only !== null ? 'viewer.png' : `frame_${String(row.frame).padStart(5, '0')}.png`;
      const clipped = await page.evaluate(() => {
        const caption = document.querySelector('.tour-caption');
        return caption.scrollHeight > caption.clientHeight + 1;
      });
      if (clipped) throw new Error(`the caption does not fit its strip at frame ${row.frame}`);
      await page.screenshot({ path: path.join(out, name), type: 'png', timeout: 120000, clip: { x: 0, y: 0, width, height } });
      written += 1;
    }
    if (errors.length) throw new Error(`the page reported an error: ${errors[0]}`);
    console.log(`wrote ${written} frame(s) to ${out}`);
  } finally {
    await browser.close();
    server.close();
  }
}

main().catch((error) => {
  console.error(`!! ${error.message}`);
  process.exit(1);
});
