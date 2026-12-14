// ─────────────────────────────────────────────────────────────
// Demo mode: the real UI running on canned content.
//
// Two doors in: the public demo build (VITE_DEMO baked in at build time,
// deployed to GitHub Pages) and the in-app "Take the tour" button in
// Settings (a sessionStorage flag plus a reload, so the demo boots with
// clean state and leaves the real session untouched). Either way, api.js
// answers every call from fixtures and nothing reaches a backend.
// ─────────────────────────────────────────────────────────────

export const isDemoBuild = import.meta.env.VITE_DEMO === '1';

function flag(key) {
  try {
    return sessionStorage.getItem(key) === '1';
  } catch {
    return false;
  }
}

function setFlag(key, on) {
  try {
    if (on) sessionStorage.setItem(key, '1');
    else sessionStorage.removeItem(key);
  } catch {
    /* no storage — the demo just won't survive a reload */
  }
}

export function isDemo() {
  return isDemoBuild || flag('curio:demo');
}

// The tour auto-starts when this was set by whoever sent us here (the
// landing page's "Take the tour", the Settings button, a replay).
export function tourRequested() {
  return flag('curio:demo:tour');
}

export function setTourRequested(on) {
  setFlag('curio:demo:tour', on);
}

// The demo uses its own localStorage namespace (curio:demo:*) so its walked/
// dealt memories never leak into the real app's — and gets wiped at every
// fresh entry so each run of the demo deals the same hand.
export function clearDemoCaches() {
  try {
    for (const k of Object.keys(localStorage)) {
      if (k.startsWith('curio:demo:')) localStorage.removeItem(k);
    }
  } catch {
    /* nothing stored, nothing to clear */
  }
}

// Landing page bookkeeping (demo build only): shown once per tab session.
export function hasEntered() {
  return flag('curio:demo:entered');
}

export function markEntered() {
  setFlag('curio:demo:entered', true);
}

// In-app entry (Settings button): flag it, clean the slate, boot fresh.
export function startDemo({ tour = true } = {}) {
  setFlag('curio:demo', true);
  setFlag('curio:demo:tour', tour);
  clearDemoCaches();
  window.location.reload();
}

export function exitDemo() {
  setFlag('curio:demo', false);
  setFlag('curio:demo:tour', false);
  setFlag('curio:demo:entered', false);
  clearDemoCaches();
  window.location.reload();
}

export function replayTour() {
  clearDemoCaches();
  setFlag('curio:demo:tour', true);
  setFlag('curio:demo:entered', true);
  window.location.reload();
}

// A fresh tab session in the demo build starts from zero: last visit's
// walked/dealt memories would filter the scripted doors out of the hand.
// Runs at import time, before useWander ever reads a cache.
if (isDemoBuild && !hasEntered()) clearDemoCaches();
