// ─────────────────────────────────────────────────────────────
// The demo backend: api.js routes its three primitives (request, generate,
// streamText) here while demo mode is on, so every component upstream runs
// unchanged against canned answers. Streaming is simulated word by word —
// the generated-live feel is the product, so the demo keeps it.
// ─────────────────────────────────────────────────────────────

import {
  DEMO_USER,
  DEMO_PREFS,
  GENERAL_DOORS,
  TOPICAL_DOORS,
  REALM_DOORS,
  PAGES,
  SURPRISE_PAGE,
  offScriptPage,
  GENERIC_MORE,
  GENERIC_LENS,
  GENERIC_ANSWER,
  demoAtlas,
  labelKey,
} from './fixtures.js';

// Mirrors ApiError's contract (status / code / message / quota) without
// importing from api.js — that import would be circular.
class DemoApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.quota = false;
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// ── session state (lives for the tab, reset by a reload) ─────
let prefs = { ...DEMO_PREFS, topics: [...DEMO_PREFS.topics] };
let user = DEMO_USER;
let wanderSeq = 0;
let pageSeq = 1000;
const moreServed = new Map(); // labelKey(title) → how many deeper paragraphs served

function resolvePage({ label, surprise }) {
  if (surprise || !label) return SURPRISE_PAGE;
  return PAGES[labelKey(label)] || offScriptPage(label);
}

// Deal `count` doors from a pool, skipping the exclude list but keeping the
// pool's order — the scripted first hand depends on it.
function deal(pool, count, exclude = []) {
  const out = [];
  const skip = new Set((exclude || []).map(labelKey));
  for (const d of pool) {
    if (skip.has(labelKey(d.label))) continue;
    out.push(d);
    if (out.length >= count) break;
  }
  return out;
}

function nextMore(title) {
  const key = labelKey(title);
  const p = PAGES[key];
  const served = moreServed.get(key) || 0;
  moreServed.set(key, served + 1);
  if (p && p.more && served < p.more.length) return p.more[served];
  return GENERIC_MORE;
}

function lensText(title, lens) {
  const p = PAGES[labelKey(title)];
  if (p && p.lenses && p.lenses[lens]) return p.lenses[lens];
  return GENERIC_LENS[lens] || GENERIC_LENS.zoom;
}

function answerFor(title, question) {
  const p = PAGES[labelKey(title)];
  if (p && p.qa) {
    const hit = p.qa.find((x) => labelKey(x.q) === labelKey(question));
    if (hit) return hit.a;
  }
  return GENERIC_ANSWER;
}

// ── the JSON side ────────────────────────────────────────────

export async function demoRequest(path, { method = 'GET', body } = {}) {
  const [route, query] = path.split('?');
  await sleep(method === 'GET' ? 120 : 250);

  // auth
  if (route === '/api/auth/me') return { user };
  if (route === '/api/auth/logout') {
    user = null;
    return {};
  }
  if (route === '/api/auth/login' || route === '/api/auth/signup') {
    throw new DemoApiError(403, 'demo', 'This is the demo — accounts live on the real Curio.');
  }

  // persistence that the demo quietly swallows
  if (route === '/api/saves' && method === 'GET') return { saves: [] };
  if (route === '/api/saves') return { ok: true };
  if (route.startsWith('/api/saves/')) return {};
  if (route === '/api/resume') return { wander: null, door: null };
  if (route === '/api/wanders' && method === 'POST') return { id: ++wanderSeq };
  if (route === '/api/wanders') return { wanders: [] };
  if (/^\/api\/wanders\/[^/]+\/pages$/.test(route)) return { id: ++pageSeq };
  if (/^\/api\/wanders\/[^/]+\//.test(route)) return {};
  if (/^\/api\/wanders\/[^/]+$/.test(route)) return { id: route.split('/').pop(), pages: [] };
  if (route.startsWith('/api/pages/')) return {};
  if (route === '/api/share') {
    throw new DemoApiError(403, 'demo', 'Sharing lives on the real Curio.');
  }
  if (route.startsWith('/api/door/') || route.startsWith('/api/share/')) {
    throw new DemoApiError(404, 'demo', "There's nothing at that address.");
  }

  // the grounding footnote
  if (route === '/api/wiki') {
    const topic = new URLSearchParams(query || '').get('topic') || '';
    const p = PAGES[labelKey(topic)];
    return p && p.wiki ? p.wiki : { found: false };
  }

  if (route === '/api/atlas') return demoAtlas();

  if (route === '/api/email-prefs' && method === 'GET') return { ...prefs };
  if (route === '/api/email-prefs' && method === 'PUT') {
    prefs = { ...prefs, ...body, topics: Array.isArray(body.topics) ? body.topics : prefs.topics };
    return { ...prefs };
  }

  // generation (the non-streaming shapes)
  if (route === '/api/seeds') {
    await sleep(350);
    const pool = (body && body.realm && REALM_DOORS[body.realm]) || GENERAL_DOORS;
    return { seeds: deal(pool, (body && body.count) || 4, body && body.exclude) };
  }
  if (route === '/api/seeds/topical') {
    await sleep(350);
    return { seeds: deal(TOPICAL_DOORS, (body && body.count) || 6, body && body.exclude) };
  }
  if (route === '/api/page/doors') {
    await sleep(500);
    const pool = [...GENERAL_DOORS, ...TOPICAL_DOORS];
    const exclude = [...((body && body.exclude) || []), body && body.title];
    return { seeds: deal(pool, 5, exclude) };
  }
  if (route === '/api/page') {
    await sleep(600);
    const p = resolvePage(body || {});
    return { title: p.title, blurb: p.blurb, buttons: p.buttons, terms: p.terms, realm: p.realm };
  }
  if (route === '/api/more') return { more: nextMore(body.title) };
  if (route === '/api/lens') return { more: lensText(body.title, body.lens) };
  if (route === '/api/ask') return { answer: answerFor(body.title, body.question) };
  if (route === '/api/recap') {
    await sleep(600);
    const path_ = (body && body.path) || [];
    const a = path_[0] || 'somewhere';
    const b = path_[path_.length - 1] || 'somewhere else';
    return {
      synthesis:
        path_.length > 1
          ? `From "${a}" to "${b}" in ${path_.length} stops — one thread of curiosity, pulled. ` +
            'On the real Curio this recap is written fresh from your exact path.'
          : `One stop at "${a}" — a short wander, but they all count. On the real Curio this recap is ` +
            'written fresh from your exact path.',
      thread: 'Where does this thread go next?',
    };
  }

  throw new DemoApiError(404, 'demo', `The demo has no answer for ${method} ${route}.`);
}

// ── the streaming side ───────────────────────────────────────
// Mirrors streamText's contract: feeds onChunk, resolves {full, done}.

async function streamWords(text, onChunk, pace = 26) {
  let full = '';
  const words = text.split(' ');
  for (let i = 0; i < words.length; i += 2) {
    const chunk = (full ? ' ' : '') + words.slice(i, i + 2).join(' ');
    full += chunk;
    if (onChunk) onChunk(chunk, full);
    await sleep(pace);
  }
  return full;
}

export async function demoStream(path, body, onChunk, onStatus) {
  if (path === '/api/page/stream') {
    const p = resolvePage(body || {});
    await sleep(650);
    if (onStatus) onStatus({ attempt: 1 });
    const full = await streamWords(p.blurb, onChunk);
    return {
      full,
      done: { title: p.title, blurb: p.blurb, buttons: p.buttons, terms: p.terms, realm: p.realm },
    };
  }
  let text = null;
  if (path === '/api/more/stream') text = nextMore(body.title);
  else if (path === '/api/lens/stream') text = lensText(body.title, body.lens);
  else if (path === '/api/ask/stream') text = answerFor(body.title, body.question);
  if (text === null) throw new DemoApiError(404, 'demo', `The demo has no stream for ${path}.`);
  await sleep(450);
  const full = await streamWords(text, onChunk);
  return { full, done: null };
}
