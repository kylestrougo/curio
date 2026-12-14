#!/usr/bin/env node
// The tour's tripwire: every selector a tour step points at must still exist
// in the source it points into. A redesign that renames a class or drops a
// data-tour pin fails THIS, loudly, instead of quietly orphaning a scene.
//
// Static on purpose — no build, no browser — so it runs anywhere in a
// second: `npm run check:tour`. The full click-through lives in
// scripts/tour-e2e.mjs and needs a built demo bundle plus Playwright.

import { readFileSync, readdirSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const src = join(dirname(fileURLToPath(import.meta.url)), '..', 'src');

function* files(dir) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) yield* files(p);
    else if (/\.(jsx?|css)$/.test(e.name)) yield p;
  }
}

const corpus = [...files(src)].map((p) => readFileSync(p, 'utf8')).join('\n');

// Each simple selector inside a tour target must be anchored in the source:
// a data-tour pin, a data-lens pin, or a class the components render.
const steps = readFileSync(join(src, 'demo', 'tourSteps.js'), 'utf8');
const selectors = [...steps.matchAll(/sel:\s*'([^']+)'/g)].map((m) => m[1]);
const clicked = [...steps.matchAll(/ctx\.(?:click|setInput|waitFor)\(\s*'([^']+)'/g)].map((m) => m[1]);

const missing = [];
for (const selector of [...selectors, ...clicked]) {
  for (const part of selector.split(/[\s>]+/)) {
    const attr = part.match(/^\[data-(tour|lens)="([^"]+)"\]$/);
    if (attr) {
      const needle = attr[1] === 'tour' ? `"${attr[2]}"` : `data-lens`;
      const anchored =
        attr[1] === 'tour'
          ? corpus.includes(`data-tour="${attr[2]}"`) || corpus.includes(`'${attr[2]}'`) // via tour prop
          : corpus.includes('data-lens={l.id}') || corpus.includes(`data-lens="${attr[2]}"`);
      if (!anchored) missing.push(`${selector} (no ${needle} in src)`);
      continue;
    }
    for (const cls of part.match(/\.[\w-]+/g) || []) {
      const name = cls.slice(1);
      if (
        !corpus.includes(`className="${name}"`) &&
        !corpus.includes(`className={'${name}`) &&
        !new RegExp(`className=.{0,80}["'\\s]${name}[\\s"']`).test(corpus) &&
        !corpus.includes(`'${name} '`)
      ) {
        missing.push(`${selector} (class .${name} not rendered anywhere in src)`);
      }
    }
  }
}

if (missing.length) {
  console.error('Tour steps point at UI that no longer exists:');
  for (const m of [...new Set(missing)]) console.error(`  - ${m}`);
  process.exit(1);
}
console.log(`check-tour: all ${selectors.length + clicked.length} tour selectors anchored in src.`);
