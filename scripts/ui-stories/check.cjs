'use strict';
// SPDX-License-Identifier: EUPL-1.2
// The fifteen user stories of docs/user-stories.md, each driven in a real browser against a real
// `arena serve` (the real CAD kernel, no stub). scripts/check-ui.sh starts the server and runs
//
//   node check.cjs
//
// The script reads these variables:
//   UI_URL        the address of the running server (required), for example http://127.0.0.1:8765/
//   UI_ONLY       a comma list of story ids (S01,S05) to run a subset; the exit status is then 3
//   UI_SHOTS      a folder: write the proof screenshots there (assets/media/ui-*.png)
//   UI_RESULTS    a file: write one JSON line per story there
//   CHROMIUM_PATH a Chromium binary to drive, when the Playwright download does not match
//
// Every story prints `PASS Sxx title` or `!! FAIL Sxx title: reason`. The exit status is 0 only
// when all fifteen ran and passed. A missing browser, a missing server and a story that did not
// run are failures, never skips. A check compares what the page shows with what the API returns,
// so a page that draws a constant instead of the API value fails.
//
// Playwright is not a repository dependency. The wrapper puts the global npm folder on NODE_PATH.

const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const GL_FLAGS = [
  '--use-gl=angle',
  '--use-angle=swiftshader',
  '--enable-unsafe-swiftshader',
  '--ignore-gpu-blocklist',
  '--enable-webgl',
];
const RUN_TIMEOUT_MS = 240_000;
const STORY_COUNT = 15;
// A part that is hidden leaves a hole of at least this many pixels in a 3D picture of 1230 by 620.
const MIN_PART_PIXELS = 2000;

class StoryFailure extends Error {}

function check(condition, message) {
  if (!condition) throw new StoryFailure(message);
}

function equal(actual, expected, what) {
  check(
    actual === expected,
    `${what}: expected ${JSON.stringify(expected)}, the page shows ${JSON.stringify(actual)}`,
  );
}

function need(name) {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set`);
  return value;
}

const BASE = need('UI_URL').replace(/\/?$/, '/');
const SHOTS = process.env.UI_SHOTS || '';
const RESULTS = process.env.UI_RESULTS || '';
const ONLY = (process.env.UI_ONLY || '').split(',').map((s) => s.trim()).filter(Boolean);

// ---------------------------------------------------------------------------------------------
// Helpers

/**
 * How many pixels differ between two PNG pictures of the same size. The one-pixel rim is left out:
 * a click that scrolls the page by a fraction of a pixel changes the rim of an element picture and
 * nothing else, and that is not a change of the scene.
 */
async function pixelsDiffering(page, first, second) {
  return page.evaluate(async ([one, two]) => {
    const load = (base64) =>
      new Promise((resolve, reject) => {
        const image = new Image();
        image.onload = () => resolve(image);
        image.onerror = reject;
        image.src = `data:image/png;base64,${base64}`;
      });
    const [a, b] = await Promise.all([load(one), load(two)]);
    if (a.width !== b.width || a.height !== b.height) return Number.POSITIVE_INFINITY;
    const read = (image) => {
      const surface = document.createElement('canvas');
      surface.width = image.width;
      surface.height = image.height;
      const context = surface.getContext('2d');
      context.drawImage(image, 0, 0);
      return context.getImageData(0, 0, image.width, image.height).data;
    };
    const left = read(a);
    const right = read(b);
    const rim = 4;
    let differing = 0;
    for (let y = rim; y < a.height - rim; y += 1) {
      for (let x = rim; x < a.width - rim; x += 1) {
        const at = (y * a.width + x) * 4;
        if (left[at] !== right[at] || left[at + 1] !== right[at + 1] || left[at + 2] !== right[at + 2]) differing += 1;
      }
    }
    return differing;
  }, [first.toString('base64'), second.toString('base64')]);
}

async function api(context, route) {
  const response = await context.request.get(new URL(route, BASE).href);
  check(response.ok(), `GET ${route} answered ${response.status()}`);
  return response.json();
}

function numberIn(text) {
  const match = /-?\d+(?:\.\d+)?(?:e-?\d+)?/i.exec(text);
  check(match, `no number in ${JSON.stringify(text)}`);
  return Number(match[0]);
}

async function open(context, hash = '', search = '') {
  const page = await context.newPage();
  const problems = [];
  page.on('pageerror', (error) => problems.push(`page error: ${error.message}`));
  page.on('console', (message) => {
    if (message.type() === 'error') problems.push(`console error: ${message.text()}`);
  });
  page.problems = problems;
  await page.goto(`${BASE}${search}${hash}`);
  await page.getByRole('heading', { name: 'Workbench', level: 1 }).waitFor();
  return page;
}

function noProblems(page) {
  check(page.problems.length === 0, `the page logged ${page.problems.join(' | ')}`);
}

async function chooseMechanism(page, title) {
  await page.getByRole('radio', { name: new RegExp(`^${title}`) }).check({ force: true });
  await page.locator('[data-section=declared]').getByRole('heading', { name: `Declared by ${title}` }).waitFor();
}

async function chooseAnalysis(page, label) {
  await page.getByRole('button', { name: label, exact: true }).click();
}

async function fill(page, name, value) {
  const box = page.getByRole('textbox', { name });
  await box.fill(String(value));
}

async function start(page) {
  await page.getByRole('button', { name: 'Start', exact: true }).click();
}

async function waitForResult(page) {
  await page.locator('[data-section=verdict]').waitFor({ timeout: RUN_TIMEOUT_MS });
}

async function verdictOf(page) {
  const section = page.locator('[data-section=verdict]');
  const headline = (await section.locator('#verdict-title').innerText()).trim();
  const facts = await section.locator('.verdict-facts li').allInnerTexts();
  const scopeLine = section.locator('.verdict-scope');
  const scope = (await scopeLine.count()) === 0 ? null : (await scopeLine.innerText()).replace(/^Scope\.\s*/, '').trim();
  const eyebrow = await section.locator('.eyebrow').innerText();
  const runId = /run-[0-9a-f]+/.exec(eyebrow);
  check(runId, `the verdict header names no run: ${eyebrow}`);
  return { headline, facts, scope, runId: runId[0], tone: await section.getAttribute('data-tone') };
}

/**
 * A picture is evidence for the reader, not an assertion. The browser sometimes refuses one picture
 * while the page is still painting, so a picture is tried three times before the story fails.
 */
async function picture(take) {
  let last;
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      await take();
      return;
    } catch (error) {
      last = error;
      await new Promise((resolve) => setTimeout(resolve, 600));
    }
  }
  throw last;
}

async function shot(page, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await picture(() => page.screenshot({ path: path.join(SHOTS, name), animations: 'disabled' }));
}

/** A picture of one element, whatever its height. */
async function elementShot(locator, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await picture(() => locator.screenshot({ path: path.join(SHOTS, name), animations: 'disabled' }));
}

/**
 * A picture of the whole page at a fixed window height. The 3D frame is sized in vh, so the window
 * keeps one height and the page is captured beyond it; a short wait lets the scene redraw first.
 */
async function fullShot(page, name, width) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await page.setViewportSize({ width, height: width < 500 ? 844 : 1000 });
  await page.waitForTimeout(900);
  await picture(() => page.screenshot({ path: path.join(SHOTS, name), fullPage: true, animations: 'disabled' }));
}

async function runVerify(page, mechanism, q, delta) {
  await chooseMechanism(page, mechanism);
  await chooseAnalysis(page, 'Single pose');
  await fill(page, /^Joint value/, q);
  await fill(page, /^Deviation/, delta);
  await start(page);
  await waitForResult(page);
}

async function runSearch(page, mechanism, budget, seed) {
  await chooseMechanism(page, mechanism);
  await chooseAnalysis(page, 'Search');
  await fill(page, /^Budget/, budget);
  if (seed !== undefined) await fill(page, /^Seed/, seed);
  await start(page);
  await waitForResult(page);
}

async function storedRun(context, runId) {
  return api(context, `api/v1/runs/${runId}/status`);
}

async function storedFindings(context, runId) {
  return api(context, `api/v1/runs/${runId}/findings`);
}

async function runCount(context) {
  return (await api(context, 'api/v1/runs')).runs.length;
}

function wilson(k, n) {
  // The Wilson score interval at 95 %, written out here from the formula, not read from the repo.
  const z = 1.959963984540054;
  const p = k / n;
  const denominator = 1 + (z * z) / n;
  const centre = (p + (z * z) / (2 * n)) / denominator;
  const half = (z * Math.sqrt((p * (1 - p)) / n + (z * z) / (4 * n * n))) / denominator;
  return [Math.max(0, centre - half), Math.min(1, centre + half)];
}

// ---------------------------------------------------------------------------------------------
// The fifteen stories

const stories = [];
function story(id, title, body) {
  stories.push({ id, title, body });
}

story('S01', 'Choose a mechanism and read what it declares', async ({ context }) => {
  const catalog = await api(context, 'api/v1/mechanisms');
  check(catalog.mechanisms.length >= 6, `the catalog lists ${catalog.mechanisms.length} mechanisms`);
  const page = await open(context);
  const radios = await page.getByRole('radio').count();
  equal(radios, catalog.mechanisms.length, 'mechanism cards');
  await shot(page, 'ui-analyze-landing-1440-light.png');
  for (const mechanism of catalog.mechanisms) {
    await chooseMechanism(page, mechanism.title);
    const declared = page.locator('[data-section=declared]');
    const text = await declared.innerText();
    check(text.includes(mechanism.requirement.text), `${mechanism.id}: the declared box lacks "${mechanism.requirement.text}"`);
    check(text.includes(mechanism.checked_pair.join(' / ')), `${mechanism.id}: the checked pair is missing`);
    check(text.includes(mechanism.joint.id), `${mechanism.id}: the joint is missing`);
    check(text.includes(mechanism.deviation.id), `${mechanism.id}: the deviation is missing`);
    equal(await declared.locator('input, select, textarea').count(), 0, `${mechanism.id}: editable fields in the declared box`);
  }
  await shot(page, 'ui-analyze-declared-step-1440-light.png');
  equal(await page.locator('input[type=file]').count(), 0, 'file inputs on the page (the browser takes no STEP file)');
  // The help of the choice is closed by default; the sentence about a STEP file of your own sits in it.
  await page.locator('[data-section=new-analysis] [data-guide-section="analyze.choose"]').getByText('About this section').click();
  const choose = await page.locator('[data-section=new-analysis]').innerText();
  check(
    choose.includes('A STEP file of your own is not read in the browser'),
    'the mechanism help does not say that a STEP file of your own stays a terminal flow',
  );
  noProblems(page);
  await page.close();
});

story('S02', 'Measure one pose and read a verdict that states its scope', async ({ context }) => {
  const page = await open(context);
  // The window of a laptop at 1536 by 864: the verdict must land inside it once the findings have loaded.
  await page.setViewportSize({ width: 1536, height: 864 });
  await runVerify(page, 'Rotating pin', 45, 0);
  // A finished run brings the reader to its verdict: the heading takes focus and sits in the window.
  await page.waitForFunction(
    () => {
      const heading = document.getElementById('verdict-title');
      if (!heading) return false;
      const box = heading.getBoundingClientRect();
      return document.activeElement === heading && box.top >= 0 && box.bottom <= window.innerHeight;
    },
    null,
    { timeout: 15_000 },
  );
  // Let the findings, the scene and the lattice arrive, then look again: nothing above the verdict may have moved.
  await page.waitForSelector('.scene-frame canvas[data-ready=true]');
  await page.waitForTimeout(800);
  const settledTop = await page.evaluate(() => document.getElementById('verdict-title').getBoundingClientRect().top);
  check(settledTop >= 0 && settledTop < 400, `the verdict heading sits ${Math.round(settledTop)} px from the top once the page has settled`);
  const announced = (await page.locator('[data-run-announcement]').innerText()).trim();
  check(announced.startsWith('Run finished.') && announced.includes('No violation found'), `the run announcement reads ${announced}`);
  const pass = await verdictOf(page);
  const stored = await storedRun(context, pass.runId);
  equal(pass.headline, 'No violation found in what was checked', 'verdict headline at 45 deg, 0 mm');
  equal(pass.scope, stored.scope, 'the scope line against the API scope');
  check(/Smallest measured gap: 2 mm against a requirement of 1\.5 mm\./.test(pass.facts.join(' ')), `the facts read ${pass.facts}`);
  equal(pass.tone, 'clear', 'verdict tone');

  await fill(page, /^Deviation/, -1.2);
  await start(page);
  await page.locator('#verdict-title', { hasText: 'Violation found' }).waitFor({ timeout: RUN_TIMEOUT_MS });
  const fail = await verdictOf(page);
  const findings = await storedFindings(context, fail.runId);
  equal(fail.scope, (await storedRun(context, fail.runId)).scope, 'the scope line of the violation');
  const measured = findings.findings[0].distance_mm;
  check(Math.abs(measured - 0.8) < 1e-6, `the API gap is ${measured}`);
  check(fail.facts.join(' ').includes('0.8 mm'), `the facts read ${fail.facts}`);
  equal(fail.tone, 'violation', 'verdict tone of the violation');
  await fullShot(page, 'ui-analyze-verdict-1440-light.png', 1440);
  noProblems(page);
  await page.close();
});

story('S03', 'Sweep a grid and read the gap map', async ({ context }) => {
  const page = await open(context);
  await chooseMechanism(page, 'Hinged flap post');
  await chooseAnalysis(page, 'Sweep');
  await start(page);
  await page.locator('[data-section=progress]').waitFor();
  await waitForResult(page);
  const verdict = await verdictOf(page);
  const findings = await storedFindings(context, verdict.runId);
  const grid = findings.grid;
  check(grid && grid.cells.length > 0, 'the API returns no grid');
  const rows = page.locator('table.sweep-map tbody tr');
  equal(await rows.count(), grid.q_values.length, 'map rows');
  const cells = page.locator('table.sweep-map td.sweep-cell');
  equal(await cells.count(), grid.cells.length, 'map cells');
  for (const cell of grid.cells) {
    const row = grid.q_values.indexOf(cell.q);
    const column = grid.delta_values_mm.indexOf(cell.delta_mm);
    const shown = cells.nth(row * grid.delta_values_mm.length + column);
    const text = await shown.innerText();
    check(
      Math.abs(numberIn(text) - cell.distance_mm) <= 0.00005 + 1e-9,
      `cell q=${cell.q} delta=${cell.delta_mm} shows ${text}, the API gap is ${cell.distance_mm}`,
    );
    check(text.includes(cell.verdict === 'indeterminate' ? 'unknown' : cell.verdict), `cell ${cell.q}/${cell.delta_mm} lacks its verdict word`);
  }
  check(verdict.scope.startsWith('Sampled grid only'), `the sweep scope reads ${verdict.scope}`);
  check(verdict.facts.join(' ').includes(`${grid.cells.length} poses measured`), `the facts read ${verdict.facts}`);
  await fullShot(page, 'ui-analyze-sweep-map-1440-light.png', 1440);
  noProblems(page);
  await page.close();
});

story('S04', 'Search with a budget and a seed and read the findings', async ({ context }) => {
  const page = await open(context);
  await runSearch(page, 'Rotating pin', 6, 42);
  const verdict = await verdictOf(page);
  const stored = await storedRun(context, verdict.runId);
  const findings = await storedFindings(context, verdict.runId);
  equal(verdict.headline, 'Violation found', 'search headline');
  equal(verdict.scope, stored.scope, 'search scope against the API');
  check(verdict.scope.startsWith('Bounded search only:'), `the search scope reads ${verdict.scope}`);
  // A search pays a credit for every request: the verdict counts poses and credits apart.
  const summary = stored.summary;
  equal(summary.poses, 6, 'evaluation credits spent by a search with a budget of 6');
  check(verdict.facts.join(' ').includes(`${summary.measured} poses measured`), `the facts read ${verdict.facts} but the API measured ${summary.measured}`);
  check(verdict.facts.join(' ').includes(`${summary.poses} evaluation credits spent`), `the facts read ${verdict.facts}`);
  check(
    summary.measured + summary.kernel_failures + stored.summary.violated <= summary.poses,
    `${summary.measured} poses measured, ${summary.kernel_failures} failed queries and ${summary.violated} confirmations exceed ${summary.poses} credits`,
  );
  const list = page.locator('[data-section=findings] .finding');
  equal(await list.count(), findings.findings.length, 'findings listed');
  const first = await list.first().innerText();
  const finding = findings.findings[0];
  check(first.includes(`${finding.scenario.q ?? finding.scenario.angle_deg} deg`), `the finding reads ${first}`);
  const gap = /Gap:\s*(-?\d+(?:\.\d+)?) mm/.exec(first);
  check(gap && Math.abs(Number(gap[1]) - finding.distance_mm) <= 0.0005 + Math.abs(finding.distance_mm) * 1e-6, `the finding gap reads ${gap && gap[1]}, the API gap is ${finding.distance_mm}`);
  equal(stored.request.seed, 42, 'the stored seed');
  equal(stored.request.budget, 6, 'the stored budget');
  noProblems(page);
  await page.close();
});

story('S05', 'Watch a run count its poses, then cancel it', async ({ context }) => {
  const page = await open(context);
  await chooseMechanism(page, 'Rotating pin');
  await chooseAnalysis(page, 'Search');
  await fill(page, /^Budget/, 500);
  await fill(page, /^Seed/, 7);
  await page.getByRole('combobox').first().selectOption('seeded').catch(() => {});
  await start(page);
  const line = page.locator('[data-section=progress] [role=status]');
  await line.waitFor();
  await page.waitForFunction(
    () => /[1-9]\d* kernel quer(y|ies)/.test(document.querySelector('[data-section=progress] [role=status]')?.textContent ?? ''),
    null,
    { timeout: RUN_TIMEOUT_MS },
  );
  const text = await line.innerText();
  check(/budget 500 credits/.test(text), `the progress line reads ${text}`);
  const bar = page.locator('[data-section=progress]').getByRole('progressbar');
  const now = await bar.evaluate((element) => Number(element.value));
  check(now >= 0 && now <= 100, `the bar reads ${now}`);
  equal(await bar.evaluate((element) => Number(element.max)), 100, 'the bar maximum');

  // One failed status poll must not freeze the page: it asks again and the count goes on.
  const queries = async () => Number(/(\d+) kernel quer/.exec(await line.innerText())?.[1] ?? 0);
  let refused = 0;
  await page.route('**/api/v1/runs/*/status', (route) => {
    if (refused < 1) {
      refused += 1;
      return route.abort();
    }
    return route.continue();
  });
  const beforePoll = await queries();
  await page.waitForFunction(
    (count) => Number(/(\d+) kernel quer/.exec(document.querySelector('[data-section=progress] [role=status]')?.textContent ?? '')?.[1] ?? 0) > count,
    beforePoll,
    { timeout: RUN_TIMEOUT_MS },
  );
  await page.unroute('**/api/v1/runs/*/status');
  equal(refused, 1, 'status polls that were refused');
  equal(await page.getByText(/Request failed/).count(), 0, 'error alerts after one failed poll');
  // The refused request is the browser's own console error, not a fault of the page.
  page.problems.splice(0, page.problems.length, ...page.problems.filter((problem) => !/ERR_FAILED/.test(problem)));

  // A reload while the run goes brings its progress and Cancel back, and Start stays off.
  await page.reload();
  await page.getByRole('heading', { name: 'Workbench', level: 1 }).waitFor();
  await page.locator('[data-section=progress]').waitFor();
  await page.getByRole('button', { name: 'Cancel run' }).waitFor();
  equal(await page.getByRole('button', { name: /^Running/ }).isDisabled(), true, 'Start after a reload while the run goes');
  const elapsed = Number(/elapsed (\d+(?:\.\d+)?) s/.exec(await page.locator('[data-section=progress] .run-line').innerText())?.[1] ?? 'NaN');
  check(elapsed >= 1, `the elapsed time of the run found again reads ${elapsed} s`);
  await page.getByRole('button', { name: 'Cancel run' }).click();
  await waitForResult(page);
  const verdict = await verdictOf(page);
  const stored = await storedRun(context, verdict.runId);
  equal(stored.status, 'cancelled', 'the stored status');
  // A pose measured before the stop stays measured: a stored violation keeps the violation header.
  const expected =
    stored.conclusion === 'failure_found'
      ? 'Run cancelled, but it already found a violation'
      : 'Run cancelled: no verdict';
  equal(verdict.headline, expected, 'headline of a cancelled run');
  equal(verdict.scope, stored.scope ?? null, 'the scope of a cancelled run against the API');
  // A fixed-function badge belongs under a verdict; a cancelled run with no violation has none.
  equal(
    await page.locator('[data-section=verdict] [data-determinism-id=verdict]').count(),
    stored.conclusion === 'failure_found' ? 1 : 0,
    'determinism badges under the verdict of a cancelled run',
  );
  const counted = stored.summary?.measured ?? stored.progress.measured;
  check(
    verdict.facts.join(' ').includes(`${counted} ${counted === 1 ? 'pose' : 'poses'} measured`),
    `the facts read ${verdict.facts} but the API counted ${counted}`,
  );
  if (stored.summary && stored.summary.kernel_failures > 0) {
    check(verdict.facts.join(' ').includes('failed and measured no gap'), `the facts read ${verdict.facts} but ${stored.summary.kernel_failures} kernel queries failed`);
  }
  const rows = await page.locator('.run-row').first().innerText();
  check(/cancelled/.test(rows), `the run list reads ${rows}`);
  await shot(page, 'ui-analyze-cancelled-1440-light.png');

  noProblems(page);
  await page.close();
});

story('S06', 'See the parts in 3D and switch them on and off', async ({ context }) => {
  const page = await open(context);
  await runSearch(page, 'Rotating pin', 6, 42);
  const canvas = page.locator('.scene-frame canvas');
  await page.waitForSelector('.scene-frame canvas[data-ready=true]');
  await canvas.scrollIntoViewIfNeeded();
  await page.waitForTimeout(900);
  const drawn = await canvas.screenshot();
  check(drawn.length > 30_000, `the 3D view is blank: its picture holds ${drawn.length} bytes`);
  const verdict = await verdictOf(page);
  // The measured gap is the figure of the view: the API gap, large, with the requirement under it.
  const storedFindings_ = await storedFindings(context, verdict.runId);
  const focus = storedFindings_.focus ?? storedFindings_.findings[0] ?? null;
  const gapLabel = page.locator('.scene-label-gap');
  if (focus && focus.distance_mm !== null) {
    await gapLabel.waitFor();
    const shown = (await gapLabel.locator('.scene-label-value').innerText()).trim();
    const gapText = `${Number(focus.distance_mm.toPrecision(10))} mm`;
    equal(shown, gapText, 'the gap in the 3D view against the API gap');
    equal(
      (await gapLabel.locator('.scene-label-requirement').innerText()).trim(),
      `requirement ${Number(focus.threshold_mm.toPrecision(10))} mm`,
      'the requirement in the 3D view against the API',
    );
    check(!/res-|[0-9a-f]{16}/.test(await gapLabel.innerText()), 'the 3D label shows a result identifier');
  } else {
    equal(await gapLabel.count(), 0, 'a gap label although the API holds no finding');
  }
  const manifest = await api(context, `api/v1/runs/${verdict.runId}/artifacts/mesh-manifest.json`);
  const names = manifest.pieces.map((piece) => piece.name);
  for (const name of names) {
    await page.getByRole('button', { name: `Hide ${name}` }).waitFor();
  }
  // The findings, the gap ribbon and the label arrive after the first picture, so the comparison
  // starts from a picture taken once they are all in; only the hide click may change it.
  await page.waitForTimeout(700);
  const settled = await canvas.screenshot();
  await page.getByRole('button', { name: `Hide ${names[0]}` }).click();
  await page.waitForTimeout(500);
  const hidden = await canvas.screenshot();
  const changed = await pixelsDiffering(page, settled, hidden);
  check(changed >= MIN_PART_PIXELS, `hiding ${names[0]} changed ${changed} pixels of the picture, fewer than ${MIN_PART_PIXELS}`);
  await page.getByRole('button', { name: `Show ${names[0]}` }).click();
  await page.waitForTimeout(500);
  // Isolating a part dims the others on the canvas, and isolating the other part dims the first.
  const shown = await canvas.screenshot();
  await page.getByRole('button', { name: `Isolate ${names[0]}` }).click();
  await page.waitForTimeout(500);
  const isolatedFirst = await canvas.screenshot();
  const dimmed = await pixelsDiffering(page, shown, isolatedFirst);
  check(dimmed >= MIN_PART_PIXELS, `isolating ${names[0]} changed ${dimmed} pixels of the picture, fewer than ${MIN_PART_PIXELS}`);
  await page.getByRole('button', { name: `Isolate ${names[1]}` }).click();
  await page.waitForTimeout(500);
  const isolatedSecond = await canvas.screenshot();
  const swapped = await pixelsDiffering(page, isolatedFirst, isolatedSecond);
  check(swapped >= MIN_PART_PIXELS, `isolating ${names[1]} instead of ${names[0]} changed ${swapped} pixels of the picture, fewer than ${MIN_PART_PIXELS}`);
  await page.getByRole('button', { name: `Isolate ${names[1]}` }).click();
  await page.getByRole('button', { name: 'Reset camera' }).click();
  await page.waitForTimeout(500);
  const label = await canvas.getAttribute('aria-label');
  check(label.includes('3D view of the exported'), `the canvas label reads ${label}`);
  equal(await canvas.getAttribute('role'), 'img', 'the role of the canvas');
  const hint = await canvas.evaluate((node) => document.getElementById(node.getAttribute('aria-describedby'))?.textContent ?? '');
  check(hint.includes('Drag to orbit') && hint.includes('arrow keys'), `the canvas hint reads ${hint}`);
  await shot(page, 'ui-analyze-3d-1440-light.png');
  noProblems(page);
  await page.close();

  // The stored-poses view keeps its picture when the window changes size, and its Reset camera
  // button sits on the scene it resets.
  const stored = await open(context, '#evidence');
  await stored.waitForSelector('.scene-frame canvas[data-ready=true]');
  await stored.waitForTimeout(900);
  const storedCanvas = stored.locator('.scene-frame canvas');
  const before = await storedCanvas.screenshot();
  check(before.length > 30_000, `the stored-poses view is blank: its picture holds ${before.length} bytes`);
  equal(await stored.locator('.scene-frame').getByRole('button', { name: 'Reset camera' }).count(), 1, 'Reset camera buttons on the scene');
  await stored.setViewportSize({ width: 1100, height: 800 });
  await stored.waitForTimeout(900);
  const after = await storedCanvas.screenshot();
  check(after.length > before.length * 0.5, `the stored-poses picture went blank after a resize: ${before.length} bytes before, ${after.length} after`);
  noProblems(stored);
  await stored.close();
});

story('S07', 'Replay a stored run and compare it with the stored result', async ({ context }) => {
  const page = await open(context);
  await runVerify(page, 'Rotating pin', 45, -1.2);
  const verdict = await verdictOf(page);
  await page.getByRole('button', { name: 'Replay run' }).click();
  const replay = page.locator('[data-section=replay]');
  await replay.waitFor({ timeout: RUN_TIMEOUT_MS });
  const text = await replay.innerText();
  check(/Replay: match/.test(text), `the replay reads ${text}`);
  const stored = await storedFindings(context, verdict.runId);
  const gap = stored.findings[0].distance_mm;
  const gaps = [...text.matchAll(/(?:Stored|Replayed) gap\s*([-\d.e]+) mm/g)].map((m) => Number(m[1]));
  equal(gaps.length, 2, 'gaps in the replay panel');
  for (const value of gaps) check(Math.abs(value - gap) < 1e-6, `a replay gap reads ${value}, the stored gap is ${gap}`);
  check(/Stored verdict\s*violated/.test(text) && /Replayed verdict\s*violated/.test(text), `the verdicts read ${text}`);
  // The replay says what it covered, in the API's words, and which pose it replayed.
  const answer = await context.request.post(new URL(`api/v1/runs/${verdict.runId}/replay`, BASE).href, { data: {} });
  const body = await answer.json();
  check(typeof body.scope === 'string' && body.scope.length > 0, 'the API states no scope for the replay');
  equal((await replay.locator('.replay-scope').innerText()).replace(/^Scope\.\s*/, '').trim(), body.scope, 'the replay scope against the API');
  check(text.includes('Replayed pose: 45 deg, deviation -1.2 mm'), `the replay names no pose: ${text}`);
  noProblems(page);
  await page.close();
});

story('S08', 'Export the evidence files of a run', async ({ context }) => {
  const page = await open(context);
  await runSearch(page, 'Rotating pin', 6, 42);
  const verdict = await verdictOf(page);
  const stored = await storedRun(context, verdict.runId);
  const links = page.locator('[data-section=export] a');
  equal(await links.count(), stored.artifacts.length, 'export links against the stored artifacts');
  for (let i = 0; i < stored.artifacts.length; i += 1) {
    const href = await links.nth(i).getAttribute('href');
    const url = new URL(href, BASE);
    equal(url.origin, new URL(BASE).origin, `the origin of ${href}`);
    check(url.pathname.includes(`/api/v1/runs/${verdict.runId}/artifacts/`), `${href} points outside the run`);
    const response = await context.request.get(url.href);
    check(response.ok(), `${href} answered ${response.status()}`);
    check((await response.body()).length > 0, `${href} is empty`);
  }
  const traversal = await context.request.get(
    new URL(`api/v1/runs/${verdict.runId}/artifacts/..%2F..%2Fpyproject.toml`, BASE).href,
  );
  check(traversal.status() >= 400 && traversal.status() < 500, `a path outside the run answered ${traversal.status()}`);
  const download = page.waitForEvent('download');
  await links.first().click();
  check((await download).suggestedFilename().length > 0, 'the first link starts no download');
  noProblems(page);
  await page.close();
});

story('S09', 'Find an earlier run again after a reload', async ({ context }) => {
  const before = await api(context, 'api/v1/runs');
  check(before.runs.length >= 2, 'the earlier stories left fewer than two runs');
  const page = await open(context);
  const rows = page.locator('.run-row');
  const visible = Math.min(8, before.runs.length);
  equal(await rows.count(), visible, 'rows in the past runs list before the expander');
  if (before.runs.length > 8) {
    await page.getByRole('button', { name: `Show all ${before.runs.length} runs` }).click();
  }
  equal(await rows.count(), before.runs.length, 'rows in the past runs list');
  const ids = await rows.evaluateAll((nodes) => nodes.map((node) => node.getAttribute('data-run-id')));
  equal(JSON.stringify(ids), JSON.stringify(before.runs.map((run) => run.run_id)), 'the order of the list (newest first)');
  const older = before.runs[before.runs.length - 1];
  await page.locator(`.run-row[data-run-id="${older.run_id}"]`).getByRole('button', { name: /^Open run/ }).click();
  await waitForResult(page);
  const verdict = await verdictOf(page);
  equal(verdict.runId, older.run_id, 'the opened run');
  equal(await runCount(context), before.runs.length, 'runs after opening one (opening measures nothing)');
  const selected = await page.locator(`.run-row[data-run-id="${older.run_id}"]`).getAttribute('aria-current');
  equal(selected, 'true', 'the opened row is marked');
  noProblems(page);
  await page.close();
});

story('S10', 'Understand why a request was refused', async ({ context }) => {
  const page = await open(context);
  const runs = await runCount(context);
  await chooseMechanism(page, 'Rotating pin');
  await chooseAnalysis(page, 'Search');
  await fill(page, /^Budget/, 0);
  await start(page);
  const alert = page.locator('[role=alert][data-problem]');
  await alert.waitFor();
  const limits = (await api(context, 'api/v1/mechanisms')).limits;
  const text = await alert.innerText();
  check(text.includes(`from ${limits.budget[0]} to ${limits.budget[1]}`), `the refusal reads ${text}`);
  const field = page.getByRole('textbox', { name: /^Budget/ });
  equal(await field.getAttribute('aria-invalid'), 'true', 'aria-invalid on the budget field');
  check((await field.getAttribute('aria-describedby')) === 'form-problem', 'the field does not point at the refusal');
  equal(await runCount(context), runs, 'runs after a refused request');
  // The message goes when the reader edits the field it is about.
  await fill(page, /^Budget/, 5);
  equal(await alert.count(), 0, 'refusal messages left after the field was edited');
  equal(await field.getAttribute('aria-invalid'), 'false', 'aria-invalid on the edited budget field');

  // A second catalog analysis while one runs is refused by the server and the page shows its code.
  await chooseMechanism(page, 'Hinged flap post');
  await chooseAnalysis(page, 'Search');
  await fill(page, /^Budget/, 500);
  await start(page);
  await page.locator('[data-section=progress]').waitFor();
  const second = await context.request.post(new URL('api/v1/runs', BASE).href, {
    data: { kind: 'assembly', mechanism: 'hinged-flap-post', analysis: 'verify', q: 30, delta_mm: 0 },
  });
  equal(second.status(), 409, 'a second run while one is active');
  const refusal = await second.json();
  equal(refusal.error && refusal.error.code, 'busy', 'the refusal code');
  check(!/\/home\/|\/tmp\/|\\\\/.test(JSON.stringify(refusal)), `the refusal leaks a path: ${JSON.stringify(refusal)}`);
  const unknown = await context.request.post(new URL('api/v1/runs', BASE).href, {
    data: { kind: 'assembly', mechanism: '../../etc/passwd', analysis: 'verify', q: 45, delta_mm: 0 },
  });
  equal(unknown.status(), 422, 'an unknown mechanism');
  const unknownBody = await unknown.json();
  equal(unknownBody.error.code, 'unknown_mechanism', 'the code of an unknown mechanism');
  check(!unknownBody.error.message.includes('passwd'), 'the refusal echoes the path that was sent');
  const huge = await context.request.post(new URL('api/v1/runs', BASE).href, {
    data: { kind: 'assembly', mechanism: 'rotating-pin', analysis: 'verify', q: 45, delta_mm: 0, pad: 'x'.repeat(300_000) },
  });
  check(huge.status() === 413 || huge.status() === 400, `an oversized body answered ${huge.status()}`);
  await page.getByRole('button', { name: 'Cancel run' }).click();
  await waitForResult(page);
  noProblems(page);
  await page.close();
});

story('S11', 'Run an analysis from the keyboard alone', async ({ context }) => {
  const page = await open(context);
  await page.getByRole('radio', { name: /^Rotating pin/ }).focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('ArrowLeft');
  const checked = await page.getByRole('radio', { name: /^Rotating pin/ }).isChecked();
  check(checked, 'the arrow keys did not return to the first card');
  let outlined = 0;
  let steps = 0;
  const reached = new Set();
  while (steps < 40) {
    await page.keyboard.press('Tab');
    steps += 1;
    const focus = await page.evaluate(() => {
      const element = document.activeElement;
      if (!element) return null;
      const style = getComputedStyle(element);
      const label = element.getAttribute('aria-label') || element.textContent || element.getAttribute('name') || element.tagName;
      return {
        label: label.trim().slice(0, 40),
        outline: parseFloat(style.outlineWidth) > 0 && style.outlineStyle !== 'none',
        shadow: style.boxShadow !== 'none',
        tag: element.tagName,
      };
    });
    if (!focus) continue;
    reached.add(focus.label);
    if (focus.outline || focus.shadow) outlined += 1;
    if (focus.tag === 'BUTTON' && focus.label === 'Start') break;
  }
  check(reached.has('Start'), 'Tab never reached the Start button');
  check(outlined >= steps - 3, `only ${outlined} of ${steps} focus stops showed a focus indicator`);
  await page.keyboard.press('Enter');
  await waitForResult(page);
  const verdict = await verdictOf(page);
  check(verdict.headline.length > 0, 'no verdict after the keyboard run');
  const replay = page.getByRole('button', { name: 'Replay run' });
  await replay.focus();
  await page.keyboard.press('Enter');
  await page.locator('[data-section=replay]').waitFor({ timeout: RUN_TIMEOUT_MS });
  noProblems(page);
  await page.close();
});

story('S12', 'Use the workbench on a phone, in both themes, with reduced motion', async ({ browser, context }) => {
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce', colorScheme: 'dark' });
  const page = await open(phone);
  const horizontal = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  equal(await horizontal(), 0, 'horizontal overflow on the landing page at 390 px');
  await page.getByRole('radio', { name: /^Rotating pin/ }).check({ force: true });
  await start(page);
  await waitForResult(page);
  await page.waitForSelector('.scene-frame canvas[data-ready=true]');
  equal(await horizontal(), 0, 'horizontal overflow with a result at 390 px');
  const animated = await page.evaluate(() => {
    const out = [];
    for (const element of document.querySelectorAll('.results > *, .run-panel, .view-nav a')) {
      const style = getComputedStyle(element);
      const names = style.animationName.split(',').map((s) => s.trim());
      const durations = style.animationDuration.split(',').map((s) => parseFloat(s));
      const transitions = style.transitionDuration.split(',').map((s) => parseFloat(s));
      if (names.some((n, i) => n !== 'none' && durations[i] > 0.001)) out.push(`${element.className} animates`);
      if (transitions.some((d) => d > 0.001)) out.push(`${element.className} transitions`);
    }
    return out;
  });
  equal(animated.length, 0, `motion under prefers-reduced-motion: ${animated.join(', ')}`);
  const darkBackground = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
  await shot(page, 'ui-analyze-landing-390-dark.png');
  await fullShot(page, 'ui-analyze-verdict-390-dark.png', 390);
  const lightPage = await open(await browser.newContext({ viewport: { width: 390, height: 844 }, colorScheme: 'light' }));
  const lightBackground = await lightPage.evaluate(() => getComputedStyle(document.body).backgroundColor);
  check(darkBackground !== lightBackground, `both themes paint ${darkBackground}`);
  equal(await lightPage.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 0, 'horizontal overflow at 390 px, light');
  await shot(lightPage, 'ui-analyze-landing-390-light.png');
  const toggle = await open(context);
  const before = await toggle.evaluate(() => document.documentElement.dataset.theme);
  await toggle.getByRole('button', { name: /^Use (dark|light) theme$/ }).click();
  const after = await toggle.evaluate(() => document.documentElement.dataset.theme);
  check(before !== after, `the theme button left data-theme at ${before}`);
  await shot(toggle, `ui-analyze-landing-1440-${after}.png`);
  noProblems(page);
  noProblems(lightPage);
  await page.close();
  await lightPage.close();
  await toggle.close();
  await phone.close();
});

story('S13', 'Turn the guide off and on, and keep the choice', async ({ context, browser }) => {
  const page = await open(context, '', '?guide=on');
  const intro = page.getByRole('region', { name: 'How this workbench works' });
  await intro.waitFor();
  const steps = await intro.locator('ol li').count();
  equal(steps, 3, 'steps in the intro strip');
  const helps = await page.locator('aside.guide-help').count();
  check(helps >= 3, `only ${helps} help blocks`);
  // The help is quiet by default: what was not checked stays on the page, the rest opens on request.
  const analysisHelp = page.locator('[data-guide-section="analyze.analysis"]');
  check(/Not checked\./.test(await analysisHelp.innerText()), 'the analysis help does not show what is not checked while it is closed');
  equal(await analysisHelp.locator('details').getAttribute('open'), null, 'the help of a section starts closed');
  check(!/What this is\./.test(await analysisHelp.innerText()), 'the explanation is visible before the reader opens it');
  for (const section of ['analyze.choose', 'analyze.declared', 'analyze.analysis']) {
    const help = page.locator(`[data-guide-section="${section}"]`);
    await help.getByText('About this section').click();
    const text = await help.innerText();
    check(/What this is\./.test(text) && /Next\./.test(text) && /How to read it\./.test(text), `${section} lacks a part: ${text}`);
  }
  const scope = await analysisHelp.innerText();
  check(/Not checked\./.test(scope), 'the analysis help does not say what is not checked');
  await page.getByRole('button', { name: 'Requirement' }).click();
  await page.getByText('The rule the gap must meet', { exact: false }).waitFor();
  await page.keyboard.press('Escape');
  await shot(page, 'ui-guide-on-1440-light.png');

  await page.getByRole('checkbox', { name: 'Guide' }).uncheck({ force: true });
  equal(await page.locator('aside.guide-help').count(), 0, 'help blocks with the guide off');
  equal(await intro.count(), 0, 'the intro strip with the guide off');
  equal(await page.getByRole('button', { name: 'Requirement' }).count(), 0, 'term buttons with the guide off');
  await shot(page, 'ui-guide-off-1440-light.png');
  await page.goto(BASE);
  await page.getByRole('heading', { name: 'Workbench', level: 1 }).waitFor();
  equal(await page.locator('aside.guide-help').count(), 0, 'help blocks after a reload (the choice is stored)');
  await page.goto(`${BASE}?guide=on`);
  await page.getByRole('region', { name: 'How this workbench works' }).waitFor();
  await page.goto(`${BASE}?guide=off`);
  await page.getByRole('heading', { name: 'Workbench', level: 1 }).waitFor();
  equal(await page.locator('aside.guide-help').count(), 0, 'help blocks with ?guide=off');

  const blocked = await browser.newContext();
  await blocked.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', {
      get() {
        throw new Error('storage is blocked');
      },
    });
  });
  const blockedPage = await open(blocked);
  await blockedPage.getByRole('region', { name: 'How this workbench works' }).waitFor();
  await blockedPage.getByRole('checkbox', { name: 'Guide' }).uncheck({ force: true });
  equal(await blockedPage.locator('aside.guide-help').count(), 0, 'help blocks with blocked storage after the toggle');
  await blocked.close();
  noProblems(page);
  await page.close();
});

story('S14', 'See which steps are deterministic and why', async ({ context }) => {
  const document_ = await api(context, 'api/v1/determinism');
  const statements = document_.statements;
  check(statements.length >= 12, `the API states ${statements.length} statements`);
  const page = await open(context, '', '?guide=on');
  for (const [id, analysis] of [['pose-measurement', 'Single pose'], ['sweep', 'Sweep'], ['search-seeded', 'Search']]) {
    await page.getByRole('radio', { name: /^Hinged flap post/ }).check({ force: true });
    await chooseAnalysis(page, analysis);
    const badge = page.locator(`.analysis-determinism [data-determinism-id="${id}"]`);
    await badge.waitFor();
    const statement = statements.find((entry) => entry.id === id);
    equal(await badge.getAttribute('data-determinism'), statement.class, `the class of ${id}`);
    const text = await badge.innerText();
    check(text.includes('Deterministic'), `${id} badge reads ${text}`);
    check(text.includes(statement.reason), `${id} badge lacks its API reason`);
  }
  await runVerify(page, 'Rotating pin', 45, 0);
  await page.locator('[data-section=verdict] [data-determinism-id="verdict"]').waitFor();
  await page.locator('[data-section=verdict] [data-determinism-id="result-id"]').waitFor();
  const panel = page.locator('[data-determinism-panel]');
  await panel.getByRole('button', { name: 'What is deterministic' }).click();
  const items = panel.locator('li');
  equal(await items.count(), statements.length, 'statements listed in the panel');
  const classes = new Set(statements.map((entry) => entry.class));
  check(classes.has('depends_on_model') && classes.has('deterministic'), 'the API holds one class only');
  const panelText = await panel.innerText();
  check(panelText.includes('Depends on the model'), 'the panel lacks the model class');
  for (const entry of statements) {
    check(panelText.includes(entry.reason), `the panel lacks the reason of ${entry.id}`);
    check(entry.sources.length > 0, `${entry.id} names no source`);
  }
  await elementShot(panel, 'ui-determinism-panel-1440-light.png');
  noProblems(page);
  await page.close();
});

story('S15', 'Stress the AI adversary: the needle case first, every limit one click away', async ({ context }) => {
  const evidence = await api(context, 'api/v1/adversary');
  const page = await open(context, '#adversary');
  await page.locator('[data-view=adversary] [data-section=needle]').waitFor();
  await adversaryChecks(page, evidence);
  noProblems(page);
  await page.close();
});

/** The adversary checks live in one place so a change of the page touches one function. */
async function adversaryChecks(page, evidence) {
  const view = page.locator('[data-view=adversary]');
  const fixed = 'One model, one fixture. On ordinary boxes the model does no better than a grid.';
  check((await view.locator('[data-fixed-line]').innerText()).trim() === fixed, 'the fixed line is not visible as written');
  check(
    evidence.limits.computed.ordinary_boxes_analyst_interval_above_best_baseline === false,
    'the API now reports the analyst above the best baseline on ordinary boxes: the fixed line is stale',
  );
  equal(await view.locator('.fixed-line-warning').count(), 0, 'the stale-line warning');

  // The needle case leads, and its numbers are the API numbers.
  const needle = view.locator('[data-section=needle]');
  const needleDoc = evidence.needle;
  const headline = await needle.locator('.needle-headline').innerText();
  check(headline.includes(`${needleDoc.hits.k} of ${needleDoc.hits.n}`), `the needle headline lacks the run counts: ${headline}`);
  check(headline.includes(`${needleDoc.boxes_with_a_hit.k} of ${needleDoc.boxes_with_a_hit.n}`), 'the needle headline lacks the box counts');
  const order = await view.locator('section[data-section], section.adversary-head').evaluateAll((nodes) => nodes.map((n) => n.getAttribute('data-section') || 'head'));
  equal(order[0], 'head', 'the first section');
  equal(order[1], 'needle', 'the second section (the needle case leads)');
  check(order.indexOf('recorded') < order.indexOf('bounds'), `the bounds come before the recorded run: ${order}`);

  // The result at a glance: boxes beside boxes, the optimiser in its own unit, the largest type on the page.
  const stats = await needle.locator('[data-needle-stats]').innerText();
  const registeredBaseline = needleDoc.best_registered_baseline;
  const sequentialBaseline = needleDoc.sequential_bayesian_optimizer;
  check(stats.includes(`${needleDoc.boxes_with_a_hit.k} of ${needleDoc.boxes_with_a_hit.n}`), `the lead figure lacks the box counts: ${stats}`);
  check(stats.includes(`${registeredBaseline.k} of ${registeredBaseline.n}`) && stats.includes(registeredBaseline.name), `the registered baseline is missing: ${stats}`);
  check(stats.includes(`${sequentialBaseline.k} of ${sequentialBaseline.n}`) && /attempts/.test(stats) && /not a ranking/.test(stats), `the optimiser lacks its unit: ${stats}`);
  const sizes = await view.evaluate(() => {
    const px = (selector) => Number.parseFloat(getComputedStyle(document.querySelector(selector)).fontSize);
    const chart = document.querySelector('[data-section=needle] [data-chart]').getBoundingClientRect();
    return {
      lead: px('.stat-primary .stat-value'),
      fixed: px('.fixed-line'),
      h1: px('h1'),
      chartTop: chart.top + window.scrollY,
    };
  });
  check(sizes.lead > sizes.fixed && sizes.lead > sizes.h1, `the lead figure (${sizes.lead} px) is not the largest type (line ${sizes.fixed} px, h1 ${sizes.h1} px)`);
  check(sizes.chartTop < 1000, `the chart starts ${Math.round(sizes.chartTop)} px down the page`);
  check((await page.locator('.guide-intro').count()) === 0, 'the how-it-works strip repeats on the AI adversary tab');

  // The chart has one row per count and its label lists them. The table holds the same numbers.
  const chart = needle.locator('[data-chart=needle] [role=img]');
  const label = await chart.getAttribute('aria-label');
  check(label.includes('95 percent Wilson'), `the chart label reads ${label}`);
  const table = needle.locator('table');
  const rows = await table.locator('tbody tr').evaluateAll((nodes) =>
    nodes.map((node) => [...node.children].map((cell) => cell.textContent.trim())),
  );
  const expected = [
    ['Hybrid analyst', 'boxes', needleDoc.boxes_with_a_hit],
    ['Hybrid analyst', 'runs', needleDoc.hits],
    ...evidence.baselines.n1.needle.map((entry) => [entry.name, entry.level === 'box' ? 'boxes' : entry.level === 'run' ? 'runs' : 'attempts', entry]),
  ];
  equal(rows.length, expected.length, 'rows in the needle table');
  const chartRows = await chart.locator('[data-interval-row]').count();
  equal(chartRows, expected.length, 'rows in the needle chart');
  for (const [name, level, counted] of expected) {
    const row = rows.find((cells) => cells[0] === name && cells[1] === level);
    check(row, `no table row for ${name} (${level})`);
    equal(row[2], `${counted.k} of ${counted.n}`, `${name} counts`);
    const interval = wilson(counted.k, counted.n);
    const shown = row[4].split(' to ').map(Number);
    check(
      Math.abs(shown[0] - interval[0] * 100) <= 0.11 && Math.abs(shown[1] - interval[1] * 100) <= 0.11,
      `${name} shows ${row[4]}, the Wilson formula gives ${(interval[0] * 100).toFixed(1)} to ${(interval[1] * 100).toFixed(1)}`,
    );
  }
  const near = needleDoc.near_miss.false_alarms;
  const needleText = await needle.innerText();
  check(needleText.includes(`${near.k} of ${near.n} scored runs measured a violated pose`), 'the near-miss line lacks its counts');
  check(!/best no-model baseline/i.test(needleText), 'the page still calls the best registered baseline the best no-model baseline');
  const best = needleDoc.best_registered_baseline;
  const sequential = needleDoc.sequential_bayesian_optimizer;
  check(needleText.includes(`The best registered baseline, ${best.name}, hit ${best.k} of ${best.n}`), 'the best registered baseline is missing');
  check(
    needleText.includes(`A sequential Bayesian optimiser, which reads its own results and uses no model, hit ${sequential.k} of ${sequential.n}`),
    'the sequential optimiser does not stand beside the best registered baseline',
  );
  const phases = needleDoc.first_violated_pose_phase;
  check(
    needleText.includes(`measured by the model's call in ${phases.model} and by the search in ${phases.optimiser}`),
    'the page does not say which step measured the first violated pose',
  );
  check(needleText.includes('the records do not show what the model adds'), 'the page claims more for the model than the records show');

  // Everything else sits under a collapsed section, one click away.
  const all = view.locator('[data-section=all-results]');
  const toggle = all.getByRole('button', { name: /all results and limits/i });
  equal(await toggle.getAttribute('aria-expanded'), 'false', 'All results and limits starts collapsed');
  await toggle.click();
  equal(await toggle.getAttribute('aria-expanded'), 'true', 'All results and limits opens');
  const opened = await all.innerText();
  for (const quote of evidence.limits.quotes) {
    check(opened.includes(quote.text), `a stated limit is missing: ${quote.topic}`);
  }
  for (const rung of evidence.rungs) check(opened.includes(rung.report), `rung ${rung.id} is missing`);
  check(opened.includes(`${evidence.needle.ordinary.hits.k} of ${evidence.needle.ordinary.hits.n}`), 'the ordinary boxes are missing');
  await toggle.click();
  equal(await toggle.getAttribute('aria-expanded'), 'false', 'All results and limits closes again');

  // The recorded run replays in order and says it is a recording.
  const recorded = view.locator('[data-section=recorded]');
  const run = evidence.recorded_run;
  check((await recorded.innerText()).includes('Recorded, not live'), 'the recording is not labelled');
  const poseRows = recorded.locator('tbody tr');
  equal(await poseRows.count(), 0, 'poses shown before the replay starts');
  await recorded.getByRole('button', { name: 'Next pose' }).click();
  equal(await poseRows.count(), 1, 'poses after one step');
  await recorded.getByRole('button', { name: 'Show all' }).click();
  equal(await poseRows.count(), run.poses.length, 'poses after Show all');
  const order2 = await poseRows.evaluateAll((nodes) => nodes.map((node) => Number(node.querySelector('th').textContent)));
  equal(JSON.stringify(order2), JSON.stringify(run.poses.map((pose) => pose.seq)), 'the order of the poses');
  const firstViolated = run.poses.findIndex((pose) => pose.verdict === 'violated');
  check(firstViolated >= 0, 'the recording holds no violated pose');
  // The 2D map holds one dot per distinct pose and rings the first violated pose against the requirement.
  equal(await recorded.locator('circle[data-seq]').count(), run.distinct_poses_measured, 'dots on the pose map');
  equal(await recorded.locator('[data-first-violated]').count(), 1, 'rings on the pose map');
  const caption = await recorded.locator('.pose-map-caption').innerText();
  const firstPose = run.poses[firstViolated];
  check(
    caption.includes(`${firstPose.angle_deg} deg, ${firstPose.offset_mm} mm`) && caption.includes(`requirement of ${run.requirement_mm} mm`),
    `the pose map caption reads ${caption}`,
  );
  const violatedText = await poseRows.nth(firstViolated).innerText();
  check(violatedText.includes('violated') && violatedText.includes(String(Math.round(run.poses[firstViolated].gap_mm * 10) / 10)), `the violated row reads ${violatedText}`);
  const end = await recorded.locator('[data-recorded-end]').innerText();
  check(end.includes(run.outcome_scope), 'the recording lacks its stored scope');
  check(end.includes('Written by the model, not evidence.'), 'the model summary is not labelled');
  await recorded.getByRole('button', { name: 'Restart' }).click();
  equal(await poseRows.count(), 0, 'poses after Restart');

  // The live control stays off and asks for no key.
  const live = view.locator('[data-section=live]');
  check(await live.getByRole('button', { name: 'Start a live run' }).isDisabled(), 'the live control is not disabled');
  equal(await live.locator('input, textarea, select').count(), 0, 'fields in the live section');
  check((await live.innerText()).includes('terminal'), 'the live section does not point to the terminal');
  await shot(page, 'ui-adversary-needle-1440-light.png');
  await toggle.click();
  await fullShotAdversary(page);
}

async function fullShotAdversary(page) {
  await fullShot(page, 'ui-adversary-all-1440-light.png', 1440);
}

/** A story that failed halfway can leave a long search running: stop it so the next story starts clean. */
async function stopRunningRuns(context) {
  const listing = await context.request.get(new URL('api/v1/runs', BASE).href);
  if (!listing.ok()) return;
  for (const run of (await listing.json()).runs) {
    if (run.status === 'running') {
      await context.request.post(new URL(`api/v1/runs/${run.run_id}/cancel`, BASE).href, { data: {} });
    }
  }
}

// ---------------------------------------------------------------------------------------------

async function main() {
  check(stories.length === STORY_COUNT, `the script holds ${stories.length} stories, not ${STORY_COUNT}`);
  const launch = { headless: true, args: GL_FLAGS };
  if (process.env.CHROMIUM_PATH) launch.executablePath = process.env.CHROMIUM_PATH;
  const browser = await chromium.launch(launch);
  const lines = [];
  let failed = 0;
  let ran = 0;
  for (const entry of stories) {
    if (ONLY.length > 0 && !ONLY.includes(entry.id)) continue;
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, colorScheme: 'light', acceptDownloads: true });
    const began = Date.now();
    try {
      await entry.body({ browser, context });
      ran += 1;
      console.log(`PASS ${entry.id} ${entry.title} (${((Date.now() - began) / 1000).toFixed(1)} s)`);
      lines.push({ id: entry.id, title: entry.title, status: 'passed', seconds: (Date.now() - began) / 1000 });
    } catch (error) {
      ran += 1;
      failed += 1;
      console.log(`!! FAIL ${entry.id} ${entry.title}: ${error instanceof Error ? error.message : error}`);
      lines.push({ id: entry.id, title: entry.title, status: 'failed', reason: String(error && error.message) });
    }
    await stopRunningRuns(context);
    await context.close();
  }
  await browser.close();
  if (RESULTS) fs.writeFileSync(RESULTS, `${lines.map((line) => JSON.stringify(line)).join('\n')}\n`);
  const passed = ran - failed;
  console.log(`${passed} of ${STORY_COUNT} stories passed${ONLY.length > 0 ? ' (a subset ran)' : ''}`);
  if (failed > 0) process.exit(1);
  if (passed !== STORY_COUNT) process.exit(3);
}

main().catch((error) => {
  console.log(`!! the check could not run: ${error instanceof Error ? error.message : error}`);
  process.exit(2);
});
