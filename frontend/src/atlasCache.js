// The atlas answer, kept warm between visits. /api/atlas carries every page
// a reader owns, and on the Pi that ride is the whole wait — so the last
// good answer is shown instantly while a fresh one loads behind it, and App
// warms it once after sign-in so even the first tap on Atlas usually finds
// the map already unrolled. In-memory only: a reload starts clean, and
// sign-in/out clears it so nobody ever glimpses another account's map.
import * as api from './api.js';

let cached = null; // the last good /api/atlas response
let inflight = null; // the one refresh in progress, shared by every caller

export function peekAtlas() {
  return cached;
}

export function loadAtlas() {
  if (!inflight) {
    inflight = api
      .getAtlas()
      .then((r) => {
        cached = r;
        return r;
      })
      .finally(() => {
        inflight = null;
      });
  }
  return inflight;
}

// Fire-and-forget warm-up: a failure here is nobody's problem until the
// atlas is actually open, and then loadAtlas tries again anyway.
export function prefetchAtlas() {
  loadAtlas().catch(() => {});
}

export function clearAtlas() {
  cached = null;
  inflight = null;
}
