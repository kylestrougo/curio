// ─────────────────────────────────────────────────────────────
// The one place Curio talks to its backend.
//
// The prototype called api.anthropic.com straight from the browser and did its
// own fence-stripping and brace-extraction on the reply. All of that now lives
// server-side: every endpoint here returns parsed JSON, already shaped.
// ─────────────────────────────────────────────────────────────

import { isDemo } from './demo/demoMode.js';
import { demoRequest, demoStream } from './demo/demoApi.js';

export class ApiError extends Error {
  constructor(status, code, message) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    // The one failure worth its own words: the shared free-model quota.
    this.quota = status === 429 || code === 'quota';
  }
}

const QUOTA_MESSAGE =
  "That's the day's generating spent — the free models take the night off. " +
  'Your trail is still here whenever you come back.';

function fallbackMessage(status, code) {
  if (status === 429 || code === 'quota') return QUOTA_MESSAGE;
  if (status === 401) return 'You need to be signed in for that.';
  if (status === 403) return "That isn't yours to open.";
  if (status === 404) return "There's nothing at that address.";
  if (status === 0) return "The connection didn't hold.";
  return "Something on our side didn't cooperate.";
}

async function request(path, { method = 'GET', body } = {}) {
  // Demo mode: the whole backend is a fixture file. Everything upstream —
  // retries, callers, components — runs unchanged against canned answers.
  if (isDemo()) return demoRequest(path, { method, body });
  let res;
  try {
    res = await fetch(path, {
      method,
      credentials: 'include',
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'network', fallbackMessage(0, 'network'));
  }

  let data = null;
  const text = await res.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = null;
    }
  }

  if (!res.ok) {
    const code = (data && data.error) || `http_${res.status}`;
    const message = (data && data.message) || fallbackMessage(res.status, code);
    throw new ApiError(res.status, code, message);
  }
  return data === null ? {} : data;
}

// Generation is the slow, flaky path: free models rate-limit and hiccup in
// bursts. This wrapper quietly re-asks before surfacing anything — including
// `generation_failed`, which means the whole server-side chain was walked and
// used to be final; in practice a fresh walk a few seconds later routinely
// succeeds (that's exactly what everyone's manual "Try again" taps proved).
// The pauses grow so the rate limits get air. Never retry a quota — a second
// ask can't buy back a spent daily cap — and failed generations are refunded
// server-side, so the quiet retries don't eat into it either.
const RETRY_PAUSES_MS = [1500, 3500];

async function generate(path, body, tries = 3) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await request(path, { method: 'POST', body });
    } catch (e) {
      const transient = e instanceof ApiError && !e.quota && (e.status === 0 || e.status >= 500);
      if (!transient || attempt + 1 >= tries) throw e;
      await new Promise((r) => setTimeout(r, RETRY_PAUSES_MS[Math.min(attempt, RETRY_PAUSES_MS.length - 1)]));
    }
  }
}

// ── Generation ───────────────────────────────────────────────

// ── streaming ────────────────────────────────────────────────
//
// more/ask can stream: they're single prose fields, so tokens go straight to
// the screen. The server only falls back between models BEFORE the first
// token; a mid-stream death arrives as an SSE error event, and callers are
// expected to retry the non-streaming endpoint (one fresh call, not a loop).

async function streamText(path, body, onChunk, onStatus) {
  // Demo mode streams too — the word-by-word arrival is part of the product.
  if (isDemo()) return demoStream(path, body, onChunk, onStatus);
  let res;
  try {
    res = await fetch(path, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, 'network', fallbackMessage(0, 'network'));
  }

  const ctype = res.headers.get('content-type') || '';
  if (!res.ok || !ctype.includes('text/event-stream') || !res.body) {
    // The gate and validation errors still arrive as ordinary JSON.
    let data = null;
    try {
      data = JSON.parse(await res.text());
    } catch {
      data = null;
    }
    const code = (data && data.error) || `http_${res.status}`;
    throw new ApiError(res.status, code, (data && data.message) || fallbackMessage(res.status, code));
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = '';
  let full = '';
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let sep;
    while ((sep = buf.indexOf('\n\n')) >= 0) {
      const frame = buf.slice(0, sep);
      buf = buf.slice(sep + 2);
      let event = 'message';
      let dataStr = '';
      for (const line of frame.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim();
        else if (line.startsWith('data:')) dataStr += line.slice(5).trim();
      }
      if (event === 'done') {
        // more/ask send an empty done; page's done carries the finished page.
        let payload = null;
        try {
          payload = dataStr ? JSON.parse(dataStr) : null;
        } catch {
          payload = null;
        }
        return { full, done: payload };
      }
      if (event === 'error') {
        throw new ApiError(502, 'stream_failed', dataStr ? JSON.parse(dataStr) : 'The stream broke off.');
      }
      if (event === 'status') {
        // Server-side progress (e.g. {attempt: 2} — trying another model).
        if (onStatus && dataStr) {
          try {
            onStatus(JSON.parse(dataStr));
          } catch {
            // A malformed status frame is cosmetic — never fatal.
          }
        }
        continue;
      }
      // Only unnamed frames are text; an event name this client doesn't know
      // must not leak into the blurb.
      if (event === 'message' && dataStr) {
        const chunk = JSON.parse(dataStr);
        full += chunk;
        if (onChunk) onChunk(chunk, full);
      }
    }
  }
  // Connection closed without a done event — trust nothing partial.
  throw new ApiError(0, 'stream_failed', 'The stream broke off.');
}

// Streams tokens via onChunk and resolves with the full text; falls back to
// the JSON endpoint on any streaming failure (except quota — a second ask
// can't buy back a spent cap).
export async function streamMore({ title, said }, onChunk) {
  try {
    const r = await streamText('/api/more/stream', { title, said }, onChunk);
    return r.full;
  } catch (e) {
    if (e instanceof ApiError && e.quota) throw e;
    const j = await generateMore({ title, said });
    return j.more;
  }
}

export async function streamAsk({ title, said, question }, onChunk) {
  try {
    const r = await streamText('/api/ask/stream', { title, said, question }, onChunk);
    return r.full;
  } catch (e) {
    if (e instanceof ApiError && e.quota) throw e;
    const j = await generateAsk({ title, said, question });
    return j.answer;
  }
}

// A lens is "tell me more", turned: same prose-paragraph shape on the wire
// (and in the page's `more` list afterwards), different angle. `lens` is one
// of 'argument' | 'person' | 'zoom'.
export async function streamLens({ title, said, lens }, onChunk) {
  try {
    const r = await streamText('/api/lens/stream', { title, said, lens }, onChunk);
    return r.full;
  } catch (e) {
    if (e instanceof ApiError && e.quota) throw e;
    const j = await generateLens({ title, said, lens });
    return j.more;
  }
}

// Streaming door-open: onChunk receives blurb text as the model writes it;
// resolves with the finished page {title, blurb, buttons}. Falls back to the
// JSON endpoint on any stream failure except quota. onStatus (optional) hears
// {attempt} while the server walks its chain and {fallback: true} when the
// stream is abandoned for the slower JSON path.
export async function streamPage(body, onChunk, onStatus) {
  try {
    const r = await streamText('/api/page/stream', body, onChunk, onStatus);
    if (r.done && r.done.title) return r.done;
    throw new ApiError(502, 'stream_failed', 'The page never finished.');
  } catch (e) {
    if (e instanceof ApiError && e.quota) throw e;
    if (onStatus) onStatus({ fallback: true });
    return generatePage(body);
  }
}

// → { seeds: [{label, type}] }
// Home seeds load in the background and fail silently into the static pool,
// so the default is a single attempt: camping on retries would hammer the
// free tier with nothing user-visible at stake. The atlas territory deal is
// the opposite — a user-initiated tap with an error message behind it — so
// that caller passes `tries` to get the standard quiet re-asks.
export function generateSeeds({ count = 4, exclude = [], realm = null, region = null, tries = 1 } = {}) {
  // `realm` narrows the deal to one atlas territory ("open doors here");
  // `region` narrows it further, to one region inside the territory.
  const body = { count, exclude };
  if (realm) body.realm = realm;
  if (region) body.region = region;
  return generate('/api/seeds', body, tries);
}

// → { seeds: [{label, type}] } — anchored to the signed-in user's saved
// interests, which stay server-side; {seeds: []} when none are configured.
// Single attempt like generateSeeds: the topical row has its own retry cadence.
export function generateTopicalSeeds({ count = 6, exclude = [] } = {}) {
  return generate('/api/seeds/topical', { count, exclude }, 1);
}

// → { seeds: [{label, type}] } — a fresh hand of onward doors for the page
// on screen (the page view's shuffle). A user-initiated tap with a visible
// button behind it, so it gets the standard quiet re-asks.
export function generatePageDoors({ title, said = '', exclude = [] } = {}) {
  return generate('/api/page/doors', { title, said, exclude });
}

// → { title, blurb, buttons: [{label, type}] }  (exactly 5 buttons)
export function generatePage({ label = null, kind = 'topic', path = [], surprise = false, exclude = [] } = {}) {
  return generate('/api/page', { label, kind, path, surprise, exclude });
}

// → { more }
export function generateMore({ title, said }) {
  return generate('/api/more', { title, said });
}

// → { answer }
export function generateAsk({ title, said, question }) {
  return generate('/api/ask', { title, said, question });
}

// → { more } — the non-streaming lens fallback.
export function generateLens({ title, said, lens }) {
  return generate('/api/lens', { title, said, lens });
}

// → { synthesis, thread }
export function generateRecap({ path }) {
  return generate('/api/recap', { path });
}

// → { found:false } | { found:true, title, extract, url, thumb } — the
// Wikipedia footnote for a page. Cheap on the server (cached, no LLM).
export function getWiki(topic) {
  return request('/api/wiki?topic=' + encodeURIComponent(topic));
}

// ── Door plates (free image API, fetched and cached server-side) ──

// Ask the server to have an engraving for this title, fetching it if needed.
// Slow by design (the free endpoint is rate-spaced), so callers fire it in
// the background and render only on 'ok'.
// → { key, status: 'ok'|'retry'|'failed'|'later' }
export function requestPlate(title) {
  return request('/api/plate', { method: 'POST', body: { title } });
}

export function plateUrl(key) {
  return '/api/plate/' + key;
}

// ── Daily quiz (signed-in only) ──────────────────────────────

// The device's own IANA zone: the quiz's "today" must roll at the midnight
// the user is watching, so every quiz call reports where that midnight is.
function deviceTz() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch {
    return '';
  }
}

// Peek: → { day, questions: [...]|null, streak, level? } — null questions
// means today's deck hasn't been dealt. Cheap; never generates.
export function getQuizToday() {
  const tz = deviceTz();
  return request('/api/quiz/today' + (tz ? '?tz=' + encodeURIComponent(tz) : ''));
}

// Deal today's deck. Normally the deal-quizzes cron already wrote it and
// this returns the cached deck instantly; building on demand (first-ever
// quiz, cron not installed) costs up to two generations server-side. Gets
// the standard quiet re-asks — a visible tap waits behind it.
export function dealQuiz({ level = 3 } = {}) {
  return generate('/api/quiz/today', { level, tz: deviceTz() || undefined });
}

// Persist the challenge dial. Today's deck is already dealt by the time the
// dial moves, so this sets how tomorrow's pre-dealt deck is written.
export function setQuizLevel(level) {
  return request('/api/quiz/level', { method: 'POST', body: { level } });
}

// Self-grade one question. → { streak }
export function gradeQuiz({ day, qnum, correct }) {
  return request('/api/quiz/answer', { method: 'POST', body: { day, qnum, correct } });
}

// ── Auth ─────────────────────────────────────────────────────

// Whether door plates are on, per the server (admin switch + env kill
// switch). Learned from /auth/me before anything signed-in renders, so the
// page knows whether to reserve the vignette slot at all.
let platesOn = true;
export function platesEnabled() {
  return platesOn;
}

// The admin page flips this directly after a successful save, so the
// running tab honors the switch at once — not on the next full reload.
export function setPlatesEnabled(v) {
  platesOn = !!v;
}

// → { user, plates } | { user: null, plates } — never 401
export function me() {
  return request('/api/auth/me').then((r) => {
    if (r && typeof r.plates === 'boolean') platesOn = r.plates;
    return r;
  });
}

export function login({ email, password }) {
  return request('/api/auth/login', { method: 'POST', body: { email, password } });
}

export function signup({ email, password }) {
  return request('/api/auth/signup', { method: 'POST', body: { email, password } });
}

export function logout() {
  return request('/api/auth/logout', { method: 'POST', body: {} });
}

// ── Persistence (signed-in only) ─────────────────────────────

// → { realms: [{realm, name, count, pages:[{id,kind,title,blurb,buttons,visits,createdAt}]}], untagged }
export function getAtlas() {
  return request('/api/atlas');
}

// → { titles: [...] } — every distinct page title this user has opened,
// newest first. The wander folds these into its walked memory, so doors to
// pages already read stay off the home screen even when the browser's own
// memory is gone (a new phone, a cleared cache).
export function getWalked() {
  return request('/api/walked');
}

export function listWanders() {
  return request('/api/wanders');
}

export function getWander(id) {
  return request(`/api/wanders/${encodeURIComponent(id)}`);
}

export function createWander() {
  return request('/api/wanders', { method: 'POST', body: {} });
}

// page: {clientNodeId, parentClientNodeId, kind, title, blurb, buttons} → {id}
export function appendPage(wanderId, page) {
  return request(`/api/wanders/${encodeURIComponent(wanderId)}/pages`, { method: 'POST', body: page });
}

// patch: {more?: [...], qa?: [...]}
export function patchPage(pageId, patch) {
  return request(`/api/pages/${encodeURIComponent(pageId)}`, { method: 'PATCH', body: patch });
}

// recap: {path, synthesis, thread}
export function closeWander(id, recap) {
  return request(`/api/wanders/${encodeURIComponent(id)}/close`, { method: 'POST', body: { recap } });
}

// The recap travels along in case the close's fire-and-forget persist hasn't landed.
export function saveRecap(wanderId, recap) {
  return request(`/api/wanders/${encodeURIComponent(wanderId)}/save-recap`, {
    method: 'POST',
    body: { recap },
  });
}

export function unsaveRecap(wanderId) {
  return request(`/api/wanders/${encodeURIComponent(wanderId)}/save-recap`, { method: 'DELETE' });
}

export function listSaves() {
  return request('/api/saves');
}

export function addSave(pageId) {
  return request('/api/saves', { method: 'POST', body: { pageId } });
}

export function removeSave(pageId) {
  return request(`/api/saves/${encodeURIComponent(pageId)}`, { method: 'DELETE' });
}

// → { wander: {id, lastTitle, pageCount} | null, door: {label, type} | null }
export function resume() {
  return request('/api/resume');
}

// Email deep link: /d/:token redirects to /?door=:token, and this exchanges
// that token for the door itself. → { label, type }
export function getDoor(token) {
  return request(`/api/door/${encodeURIComponent(token)}`);
}

// Snapshot share: freeze the current page, get a token for /s/:token. → { token, url }
export function createShare(page) {
  return request('/api/share', { method: 'POST', body: page });
}

// → { title, blurb, kind, more, qa, buttons, terms } — public, no login needed.
export function getShare(token) {
  return request(`/api/share/${encodeURIComponent(token)}`);
}

// ── Admin ────────────────────────────────────────────────────

export function adminModels() {
  return request('/api/admin/models');
}

export function adminConfig() {
  return request('/api/admin/config');
}

export function saveAdminConfig(cfg) {
  return request('/api/admin/config', { method: 'PUT', body: cfg });
}

// → { ok, raw, parsed, latencyMs, error }
export function adminTest({ model, intent }) {
  return request('/api/admin/test', { method: 'POST', body: { model, intent } });
}

// → { users: [{email, today, week, month}], timezone }
export function adminUsage() {
  return request('/api/admin/usage');
}

export function adminStats() {
  return request('/api/admin/stats');
}

// ── Email ────────────────────────────────────────────────────

export function getEmailPrefs() {
  return request('/api/email-prefs');
}

// prefs: {enabled, topics: [], wildcard, sendHour, frequency, timezone}
// timezone is the browser's IANA zone — sendHour is on the user's clock.
export function putEmailPrefs(p) {
  return request('/api/email-prefs', { method: 'PUT', body: p });
}
