#!/usr/bin/env node
// Click through the whole demo tour in a real browser, against the built
// demo bundle (site/), served under /curio/ the way GitHub Pages serves it.
// Asserts every scene lands in order and the page logs no errors.
//
// Needs a chromium-equipped Playwright (preinstalled in the dev container):
//   npm run build:demo && node scripts/tour-e2e.mjs [--shots DIR]

import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { join, dirname, extname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createRequire } from 'node:module';

// The dev container preinstalls Playwright globally where require() finds it
// but ESM resolution doesn't; createRequire bridges the two.
const { chromium } = createRequire(import.meta.url)('playwright');

const docs = join(dirname(fileURLToPath(import.meta.url)), '..', '..', 'site');
const shotsAt = process.argv.includes('--shots')
  ? process.argv[process.argv.indexOf('--shots') + 1]
  : null;

const MIME = {
  '.html': 'text/html',
  '.js': 'text/javascript',
  '.css': 'text/css',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.webmanifest': 'application/manifest+json',
};

const server = createServer(async (req, res) => {
  let path = decodeURIComponent(req.url.split('?')[0]);
  if (!path.startsWith('/curio')) {
    res.writeHead(404).end();
    return;
  }
  path = path.slice('/curio'.length) || '/';
  if (path === '/') path = '/index.html';
  try {
    const body = await readFile(join(docs, path));
    res.writeHead(200, { 'content-type': MIME[extname(path)] || 'application/octet-stream' });
    res.end(body);
  } catch {
    res.writeHead(404).end();
  }
});
await new Promise((r) => server.listen(0, r));
const url = `http://127.0.0.1:${server.address().port}/curio/`;

const EXPECTED = [
  'The hand',
  'The topical doors',
  'The ask box',
  'Opening a door',
  'The blurb',
  'Going deeper',
  'The lenses',
  'Ask the page',
  'The grounding check',
  'Where to next',
  'Page two',
  'Doubling back',
  'The trail map',
  'The atlas',
  'Settings & the daily email',
  'That’s Curio',
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 420, height: 820 } });
const errors = [];
page.on('pageerror', (e) => errors.push(`pageerror: ${e.message}`));
page.on('console', (m) => {
  if (m.type() === 'error') errors.push(`console: ${m.text()}`);
});

await page.goto(url);
await page.getByRole('button', { name: 'Take the tour' }).click({ timeout: 10000 });

const seen = [];
for (let i = 0; i < EXPECTED.length; i++) {
  const card = page.locator('.tour-card');
  await card.waitFor({ timeout: 45000 });
  const eyebrow = (await card.locator('.tour-eyebrow').textContent()).trim();
  seen.push(eyebrow);
  if (eyebrow !== EXPECTED[i]) {
    console.error(`scene ${i + 1}: expected "${EXPECTED[i]}", saw "${eyebrow}"`);
    process.exitCode = 1;
    break;
  }
  console.log(`scene ${i + 1}/${EXPECTED.length}: ${eyebrow}`);
  if (shotsAt) await page.screenshot({ path: join(shotsAt, `scene-${String(i + 1).padStart(2, '0')}.png`) });
  if (i < EXPECTED.length - 1) {
    await card.getByRole('button', { name: 'Next' }).click();
    // The card unmounts during scene changes; wait for THIS card to go.
    await page.waitForFunction(
      (prev) => {
        const el = document.querySelector('.tour-card .tour-eyebrow');
        return !el || el.textContent.trim() !== prev;
      },
      eyebrow,
      { timeout: 45000 }
    );
  } else {
    await card.getByRole('button', { name: 'Explore freely' }).click();
  }
}

await page.waitForSelector('.tour-card', { state: 'detached', timeout: 10000 });
// After the tour: free exploration should still work — open one door.
await page.locator('[data-tour="doors"] .door').first().click();
await page.waitForSelector('.page p.blurb', { timeout: 20000 });

const fatal = errors.filter((e) => !/favicon|manifest/.test(e));
if (fatal.length) {
  console.error('browser errors:\n  ' + fatal.join('\n  '));
  process.exitCode = 1;
}
if (!process.exitCode) console.log(`tour-e2e: all ${EXPECTED.length} scenes in order, no browser errors.`);

await browser.close();
server.close();
