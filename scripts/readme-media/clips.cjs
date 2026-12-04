'use strict';
// SPDX-License-Identifier: EUPL-1.2
// The one Playwright script behind the browser clips of the README (issue 57). A record script
// (viewer-pose.record.sh, analyst.record.sh, prose-fixture.record.sh) starts what the clip needs
// and runs
//
//   node clips.cjs viewer-pose   the real viewer against a real `arena serve`
//   node clips.cjs gap-map       the real viewer's gap map, and a click that jumps the scrubber
//   node clips.cjs analyst       the committed coverage map of a recorded analyst run
//   node clips.cjs prose         the committed record of one live prose-to-fixture run
//
// from the clean working directory build.sh made for it. The script reads these variables:
//   RM_MASTER   the mp4 it writes (the build turns it into the GIF)
//   RM_TEXT     the text of what was on screen, one block per step, checked by the build
//   RM_BROWSER  the browser to drive (the build found it on PATH)
//   RM_URL      viewer-pose only: the address of the running server
//   RM_ROOT     the repository: web/dist fonts, and for the two playbacks the record and the map
//
// The script records the page with the DevTools screencast: every frame the browser draws arrives
// as a lossless PNG with its time, and ffmpeg turns the list into the master video. (The video
// that Playwright records by itself is lossy VP8, whose noise makes every frame of a still page
// differ and the GIF several times larger.) The script does not touch the product: it moves a
// slider with the mouse, clicks two buttons and scrolls. The mouse pointer is not part of a
// screencast, so the clip shows the page reacting and no pointer. The time the page needs to load
// is cut from the start of the recording; nothing else is cut.
//
// Playwright is not a repository dependency. The record script puts the global npm folder on
// NODE_PATH, and build.sh refuses to start without the module.

const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { chromium } = require('playwright');

const WIDTH = 960;
const HEIGHT = 720;
// How long the still page stays in the clip before the first action.
const PRE_ROLL_S = 0.6;

function need(name) {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set`);
  return value;
}

function sleep(page, ms) {
  return page.waitForTimeout(ms);
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
}

// Scroll the page to `top`, or to the end of the page when that is nearer, and wait until it stops.
async function smoothScroll(page, top) {
  const target = await page.evaluate((y) => {
    const reachable = Math.min(y, document.documentElement.scrollHeight - window.innerHeight);
    window.scrollTo({ top: reachable, behavior: 'smooth' });
    return reachable;
  }, top);
  await page.waitForFunction((y) => Math.abs(window.scrollY - y) < 1.5, target, { timeout: 15000 });
}

async function pageTop(page, selector) {
  return page.locator(selector).first().evaluate((el) => el.getBoundingClientRect().top + window.scrollY);
}

// --- the recording -----------------------------------------------------------------------------

// Collects the frames of the page from `start()` on and writes them as one master video.
class Capture {
  constructor(page, context) {
    this.page = page;
    this.context = context;
    this.frames = [];
    this.begin = 0;
  }

  async start() {
    this.client = await this.context.newCDPSession(this.page);
    this.client.on('Page.screencastFrame', (frame) => {
      this.frames.push({ time: frame.metadata.timestamp, data: Buffer.from(frame.data, 'base64') });
      this.client.send('Page.screencastFrameAck', { sessionId: frame.sessionId }).catch(() => {});
    });
    await this.client.send('Page.startScreencast', {
      format: 'png',
      maxWidth: WIDTH,
      maxHeight: HEIGHT,
      everyNthFrame: 1,
    });
    // The screencast sends a frame only when the picture changes. A screenshot of the still page
    // is the first frame, so the recording opens on the page as it is.
    this.begin = Date.now() / 1000;
    const first = await this.page.screenshot({ type: 'png' });
    this.frames = [{ time: this.begin, data: first }, ...this.frames.filter((f) => f.time > this.begin)];
  }

  async write(master) {
    await this.client.send('Page.stopScreencast');
    const end = Date.now() / 1000;
    const frames = this.frames.filter((frame, index) => index === 0 || frame.time > this.begin);
    if (frames.length < 2) throw new Error('the screencast sent no frame after the first one');
    const folder = fs.mkdtempSync(path.join(process.cwd(), 'frames-'));
    const lines = [];
    frames.forEach((frame, index) => {
      const name = `f${String(index).padStart(5, '0')}.png`;
      fs.writeFileSync(path.join(folder, name), frame.data);
      const until = index + 1 < frames.length ? frames[index + 1].time : end;
      const seconds = Math.max(0.001, until - Math.max(frame.time, this.begin));
      lines.push(`file '${name}'`, `duration ${seconds.toFixed(4)}`);
    });
    lines.push(`file 'f${String(frames.length - 1).padStart(5, '0')}.png'`);
    fs.writeFileSync(path.join(folder, 'list.txt'), `${lines.join('\n')}\n`);
    const encode = spawnSync(
      'ffmpeg',
      ['-v', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', path.join(folder, 'list.txt'), '-an',
        '-vf', 'fps=25,format=yuv420p', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '10', master],
      { stdio: 'inherit' },
    );
    if (encode.status !== 0) throw new Error(`ffmpeg exited ${encode.status}`);
    return { frames: frames.length, seconds: end - this.begin };
  }
}

// --- the viewer --------------------------------------------------------------------------------

// The first query of a fresh server starts the CAD worker, which takes seconds. The clip is not
// about that wait, so one query and one run go through before the recording starts, and the caption
// says the kernel start is cut.
async function warmUp(base) {
  const post = async (route, body) => {
    const response = await fetch(new URL(route, base), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (!response.ok) throw new Error(`${route} answered HTTP ${response.status}`);
    return response.json();
  };
  await post('api/v1/evaluate', { angle_deg: 0, offset_mm: 0 });
  const run = await post('api/v1/runs', { kind: 'verify', angle_deg: 0, offset_mm: 0 });
  for (let attempt = 0; attempt < 240; attempt += 1) {
    const status = await (await fetch(new URL(`api/v1/runs/${run.run_id}/status`, base))).json();
    if (status.status === 'completed') return;
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error('the warm-up run did not finish');
}

async function viewerPose(page, snap, capture) {
  await warmUp(need('RM_URL'));
  await page.goto(need('RM_URL'), { waitUntil: 'load' });
  await page.getByRole('button', { name: 'Run verification' }).waitFor({ timeout: 60000 });
  await page.locator('[data-testid="scene-canvas"][data-ready="true"]').waitFor({ timeout: 60000 });
  await sleep(page, 1200);
  await capture.start();
  await snap('the page after it loaded');
  await sleep(page, PRE_ROLL_S * 1000);

  // The live scrubber: the offset goes to its lower end (-1.2 mm), then the angle thumb is dragged
  // from 0 to 45 degrees. Every position is one query to the real kernel through the local API.
  await page.getByLabel('Scrub offset (mm)').focus();
  await page.keyboard.press('Home');
  await sleep(page, 500);
  const box = await page.getByLabel('Scrub angle (deg)').boundingBox();
  if (!box) throw new Error('the angle slider has no box');
  const y = box.y + box.height / 2;
  const x = (degrees) => box.x + 8 + ((box.width - 16) * degrees) / 90;
  await page.mouse.move(x(0), y);
  await page.mouse.down();
  for (let degrees = 1; degrees <= 45; degrees += 1) {
    await page.mouse.move(x(degrees), y);
    await sleep(page, 45);
  }
  await page.mouse.up();
  await page.waitForFunction(
    () => {
      const text = document.querySelector('[data-testid="scrubber"]')?.innerText ?? '';
      return text.includes('Last value from the engine') && text.includes('45 deg, -1.2 mm');
    },
    null,
    { timeout: 60000 },
  );
  await sleep(page, 1300);
  await snap('the scrubber at 45 degrees');

  // Down to the 3D view. It still shows the committed sample pose, two pieces far apart. Then the
  // run at the pose the scrubber left in the fields (45 degrees, -1.2 mm): the pieces move.
  const sceneTop = (await pageTop(page, '.pose-line')) - 20;
  await smoothScroll(page, sceneTop);
  await sleep(page, 1100);
  await snap('the sample pose before the run');
  await page.getByRole('button', { name: 'Run verification' }).dispatchEvent('click');
  await page.waitForFunction(() => /run-[0-9a-f]+: completed/.test(document.body.innerText), null, {
    timeout: 120000,
  });
  await page.waitForFunction(
    () => document.querySelector('.pose-line')?.innerText.includes('Scene: Run run-'),
    null,
    { timeout: 60000 },
  );
  await page.locator('[data-testid="scene-canvas"][data-ready="true"]').waitFor({ timeout: 60000 });
  await sleep(page, 2000);
  await snap('the scene after the run');

  // The replay of that run, then the Findings and Replay panels.
  await page.getByRole('button', { name: 'Replay run' }).dispatchEvent('click');
  await page.getByRole('heading', { name: 'Replay', exact: true }).waitFor({ timeout: 120000 });
  const resultsTop = (await pageTop(page, '.finding')) - 70;
  await smoothScroll(page, resultsTop);
  await sleep(page, 3000);
  await snap('the findings and the replay');
}

// --- the gap map, clicked to a pose -------------------------------------------------------------

// Clip 4 (issue 57): the gap map of the whole measured box, and a click on its marked failing
// cell that jumps the live scrubber to that pose. The map and the jump both read stored or
// measured values only; this story clicks, scrolls and waits, and computes no pose itself.
async function gapMap(page, snap, capture) {
  await warmUp(need('RM_URL'));
  await page.goto(need('RM_URL'), { waitUntil: 'load' });
  await page.getByRole('button', { name: 'Run verification' }).waitFor({ timeout: 60000 });
  await page.locator('[data-testid="scene-canvas"][data-ready="true"]').waitFor({ timeout: 60000 });
  await sleep(page, 1200);
  await capture.start();
  await snap('the page after it loaded');
  await sleep(page, PRE_ROLL_S * 1000);

  const mapTop = (await pageTop(page, '.gap-map')) - 20;
  await smoothScroll(page, mapTop);
  await sleep(page, 1300);
  await snap('the gap map of the whole box');

  // The marked failing cell: the first violated pose of the stored lattice. The map names no
  // formula for it; it is the first cell whose stored verdict is "violated".
  const failing = page.getByRole('button', { name: /^Cell at 45 deg, -1\.2 mm$/ });
  await failing.waitFor({ timeout: 15000 });
  await sleep(page, 500);
  await failing.click();

  const scrubberTop = (await pageTop(page, '[data-testid="scrubber"]')) - 20;
  await smoothScroll(page, scrubberTop);
  await page.waitForFunction(
    () => {
      const text = document.querySelector('[data-testid="scrubber"]')?.innerText ?? '';
      return text.includes('Last value from the engine') && text.includes('45 deg, -1.2 mm');
    },
    null,
    { timeout: 60000 },
  );
  await sleep(page, 1200);
  await snap('the scrubber after the click jumped it to that pose');
  await sleep(page, 2600);
  await snap('the scrubber holds the result of the jump');
}

// --- the analyst's coverage map ----------------------------------------------------------------

const RECORD = 'analyst-2026-12-02-none-failure-found-14-poses';

function fontFace(root, family, pattern) {
  const assets = path.join(root, 'web', 'dist', 'assets');
  if (!fs.existsSync(assets)) return '';
  const file = fs.readdirSync(assets).find((name) => pattern.test(name));
  if (!file) return '';
  return `@font-face{font-family:"${family}";font-weight:400;src:url("file://${path.join(assets, file)}") format("woff2")}`;
}

function analystPage(root) {
  const record = JSON.parse(fs.readFileSync(path.join(root, 'assets', 'recorded', `${RECORD}.json`), 'utf8'));
  const map = `coverage-${RECORD.replace('analyst-', '')}-dark.svg`;
  const svg = fs.readFileSync(path.join(root, 'assets', map), 'utf8');
  const rows = record.measured.map((row, index) => ({ ...row, index: index + 1 }));
  const date = record.started_at.slice(0, 10);
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Recorded analyst run</title>
<style>
${fontFace(root, 'IBM Plex Sans', /^ibm-plex-sans-latin-400-normal-.*\.woff2$/)}
${fontFace(root, 'IBM Plex Mono', /^ibm-plex-mono-latin-400-normal-.*\.woff2$/)}
:root{color-scheme:dark;--bg:#101418;--text:#e6eaef;--muted:#a7b0ba;--border:#2b333d;--violation:#ff7a70}
*{box-sizing:border-box}
body{margin:0;width:${WIDTH}px;height:${HEIGHT}px;background:var(--bg);color:var(--text);
  font:15px/1.4 "IBM Plex Sans","Helvetica Neue",Arial,sans-serif;display:flex;flex-direction:column;align-items:center}
header{width:100%;padding:12px 24px 0;color:var(--muted);font-size:14px}
header b{color:var(--text);font-weight:400}
svg{width:864px;height:auto;margin-top:2px}
.measured{visibility:hidden}
.measured.shown{visibility:visible}
#readout{width:100%;padding:6px 24px;font:14px/1.5 "IBM Plex Mono","Courier New",monospace;color:var(--text);min-height:64px}
#readout .row{display:block;white-space:pre}
#readout .final{color:var(--violation)}
</style></head><body>
<header><b>Recorded analyst run, ${date}.</b> Playback of the committed record: the points of the committed map appear in the order the run requested them. No model is called.</header>
${svg}
<div id="readout"><span class="row">request 0 of ${rows.length}</span></div>
</body></html>`;
  return { html, rows };
}

// Replace the lines of the readout under the map.
function showLines(page, lines) {
  return page.evaluate((items) => {
    const readout = document.getElementById('readout');
    readout.replaceChildren();
    for (const [text, final] of items) {
      const line = document.createElement('span');
      line.className = final ? 'row final' : 'row';
      line.textContent = text;
      readout.appendChild(line);
    }
  }, lines);
}

async function analyst(page, snap, capture) {
  const root = need('RM_ROOT');
  const { html, rows } = analystPage(root);
  const file = path.join(process.cwd(), 'analyst.html');
  fs.writeFileSync(file, html);
  await page.goto(`file://${file}`, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  await sleep(page, 1000);
  await capture.start();
  await snap('the map before the first point');
  await sleep(page, 900);
  for (const row of rows) {
    await page.evaluate(
      (index) => document.querySelector(`g.measured[data-index="${index}"]`).classList.add('shown'),
      row.index,
    );
    await showLines(page, [
      [
        `request ${row.index} of ${rows.length}  ${row.result_id}  ` +
          `angle ${row.angle_deg} deg  offset ${row.offset_mm} mm  ` +
          `gap ${row.gap_mm.toFixed(2)} mm  ${row.verdict}`,
        row.verdict === 'violated',
      ],
    ]);
    await sleep(page, row.verdict === 'violated' ? 1800 : 520);
    await snap(`request ${row.index}`);
  }
  const lowest = rows.reduce((best, row) => (row.gap_mm < best.gap_mm ? row : best));
  await showLines(page, [
    [`all ${rows.length} requested poses are on the map`, false],
    [
      `smallest gap of the run: ${lowest.result_id}  angle ${lowest.angle_deg} deg  ` +
        `offset ${lowest.offset_mm} mm  gap ${lowest.gap_mm.toFixed(2)} mm  ${lowest.verdict}`,
      true,
    ],
  ]);
  await sleep(page, 3000);
  await snap('the run ends on its lowest gap');
}

// --- the prose-to-fixture record --------------------------------------------------------------

const PROSE_RECORD = 'fixture-2026-12-03-live-completed';

// The fields of the recorded run, in the order the record holds them, as table rows. The measured
// column is the value the run measured on the fixture it built; two quantities have none, as in
// the terminal echo of `arena fixture-from-prose`.
function proseRows(record) {
  const used = new Set();
  return Object.entries(record.proposal)
    .filter(([, field]) => field && typeof field === 'object' && !Array.isArray(field))
    .map(([name, field]) => {
      let start = -1;
      for (let from = record.description.indexOf(field.quote); from !== -1; ) {
        if (!used.has(from)) {
          start = from;
          break;
        }
        from = record.description.indexOf(field.quote, from + 1);
      }
      if (field.quote === '' || start === -1) throw new Error(`${name}: the quote is not in the description`);
      used.add(start);
      const measuredKey = [`${name}_mm`, `${name}_deg`].find((key) => key in record.measured);
      const unit = measuredKey && measuredKey.endsWith('_deg') ? 'deg' : 'mm';
      return {
        name,
        value: `${field.value} ${field.unit}`,
        quote: `"${field.quote}"`,
        measured: measuredKey ? `${record.measured[measuredKey]} ${unit}` : '-',
        start,
        end: start + field.quote.length,
      };
    });
}

function prosePage(root) {
  const record = JSON.parse(fs.readFileSync(path.join(root, 'assets', 'recorded', `${PROSE_RECORD}.json`), 'utf8'));
  const rows = proseRows(record);
  const marks = rows.map((row, index) => ({ ...row, index })).sort((a, b) => a.start - b.start);
  let description = '';
  let at = 0;
  for (const mark of marks) {
    if (mark.start < at) throw new Error(`${mark.name}: its quote overlaps another`);
    description += escapeHtml(record.description.slice(at, mark.start));
    description += `<mark data-row="${mark.index}">${escapeHtml(record.description.slice(mark.start, mark.end))}</mark>`;
    at = mark.end;
  }
  description += escapeHtml(record.description.slice(at).trim());
  const date = record.started_at.slice(0, 4) + '-' + record.started_at.slice(4, 6) + '-' + record.started_at.slice(6, 8);
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Recorded prose to fixture run</title>
<style>
${fontFace(root, 'IBM Plex Sans', /^ibm-plex-sans-latin-400-normal-.*\.woff2$/)}
${fontFace(root, 'IBM Plex Mono', /^ibm-plex-mono-latin-400-normal-.*\.woff2$/)}
:root{color-scheme:dark;--bg:#101418;--text:#e6eaef;--muted:#a7b0ba;--border:#2b333d;--gap:#4cc2ff}
*{box-sizing:border-box}
body{margin:0;width:${WIDTH}px;height:${HEIGHT}px;background:var(--bg);color:var(--text);
  font:15px/1.4 "IBM Plex Sans","Helvetica Neue",Arial,sans-serif;padding:14px 28px}
header{color:var(--muted);font-size:14px}
header b{color:var(--text);font-weight:400}
h2{margin:18px 0 6px;font-size:14px;font-weight:400;color:var(--muted)}
#description{font-size:19px;line-height:1.55;border:1px solid var(--border);border-radius:8px;padding:12px 16px}
mark{background:transparent;color:inherit;border-radius:3px;padding:1px 0}
mark.on{background:#1d3a4d;box-shadow:0 0 0 2px #1d3a4d}
table{border-collapse:collapse;table-layout:fixed;width:100%;font:14px/1.5 "IBM Plex Mono","Courier New",monospace}
th{color:var(--muted);font-weight:400;text-align:left;border-bottom:1px solid var(--border);padding:3px 8px 3px 0}
td{padding:3px 8px 3px 0;white-space:pre}
td:nth-child(4){color:var(--gap)}
#result{margin-top:12px;font:14px/1.6 "IBM Plex Mono","Courier New",monospace}
#result span{display:block;min-height:22px}
#result .hash{color:var(--gap)}
</style></head><body>
<header><b>Recorded prose-to-fixture run, ${date}.</b> Playback of the committed record: ${escapeHtml(record.model)} on ${escapeHtml(record.provider === 'groq' ? 'Groq' : record.provider)} read the description in ${record.budget.model_requests.used} request. No model is called and no CAD query runs while it plays.</header>
<h2>description</h2>
<div id="description">${description}</div>
<h2>what the run read from it, and what it measured on the fixture it built</h2>
<table id="echo"><colgroup><col style="width:300px"><col style="width:150px"><col style="width:300px"><col></colgroup><thead><tr><th>quantity</th><th>value read</th><th>quoted phrase</th><th>measured</th></tr></thead><tbody></tbody></table>
<div id="result"></div>
</body></html>`;
  return { html, rows, record };
}

async function prose(page, snap, capture) {
  const root = need('RM_ROOT');
  const { html, rows, record } = prosePage(root);
  const file = path.join(process.cwd(), 'prose.html');
  fs.writeFileSync(file, html);
  await page.goto(`file://${file}`, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  await sleep(page, 1000);
  await capture.start();
  await snap('the description before the first quantity');
  await sleep(page, 1200);
  for (const [index, row] of rows.entries()) {
    await page.evaluate(
      ([at, cells]) => {
        document.querySelector(`mark[data-row="${at}"]`).classList.add('on');
        const tr = document.createElement('tr');
        for (const text of cells) {
          const td = document.createElement('td');
          td.textContent = text;
          tr.appendChild(td);
        }
        document.querySelector('#echo tbody').appendChild(tr);
      },
      [index, [row.name, row.value, row.quote, row.measured]],
    );
    await sleep(page, 700);
    await snap(`quantity ${index + 1} of ${rows.length}`);
  }
  const lines = [
    [`status: ${record.status}`, ''],
    [`confirmation_sha256: ${record.echo_sha256}`, 'hash'],
    [`clearance verification: ${record.clearance_verification.replace('_', ' ')}`, ''],
  ];
  for (const [text, className] of lines) {
    await page.evaluate(
      ([line, name]) => {
        const span = document.createElement('span');
        span.textContent = line;
        span.className = name;
        document.getElementById('result').appendChild(span);
      },
      [text, className],
    );
    await sleep(page, 650);
  }
  await sleep(page, 3500);
  await snap('the run ends on its confirmation hash');
}

// --- main --------------------------------------------------------------------------------------

const STORIES = { 'viewer-pose': viewerPose, 'gap-map': gapMap, analyst, prose };

// Headless Chromium needs a software WebGL path to draw the three.js scene reliably: the same
// flags web/scripts/demo-browser-check.mjs uses. CHROMIUM_PATH overrides the browser build.sh
// found on PATH (RM_BROWSER), matching that script's own override variable.
const GL_FLAGS = [
  '--use-gl=angle',
  '--use-angle=swiftshader',
  '--enable-unsafe-swiftshader',
  '--ignore-gpu-blocklist',
  '--enable-webgl',
];

async function main() {
  const name = process.argv[2];
  const story = STORIES[name];
  if (!story) throw new Error(`usage: node clips.cjs ${Object.keys(STORIES).join('|')}`);
  const master = need('RM_MASTER');
  const textFile = need('RM_TEXT');
  const browser = await chromium.launch({
    headless: true,
    args: GL_FLAGS,
    executablePath: process.env.CHROMIUM_PATH || process.env.RM_BROWSER || undefined,
  });
  const context = await browser.newContext({
    viewport: { width: WIDTH, height: HEIGHT },
    colorScheme: 'dark',
  });
  const page = await context.newPage();
  const blocks = [];
  const snap = async (label) => {
    blocks.push(`== ${label} ==\n${await page.locator('body').innerText()}`);
  };
  const capture = new Capture(page, context);
  let result;
  try {
    await story(page, snap, capture);
    result = await capture.write(master);
  } finally {
    await browser.close();
  }
  fs.writeFileSync(textFile, `${blocks.join('\n')}\n`);
  console.log(`${name}: ${result.frames} frames over ${result.seconds.toFixed(2)} s`);
}

main().catch((error) => {
  console.error(`!! ${error.stack || error}`);
  process.exit(1);
});
