import { useState, useEffect, useRef } from 'react';
import * as api from '../api.js';
import { SEED_POOL, pickSeeds } from '../seedPool.js';
import { isDemo } from '../demo/demoMode.js';

// ─────────────────────────────────────────────────────────────
// The engine: the trail, the tree, the seed pool, and every call that
// feeds them. Ported wholesale from the prototype, with two additions —
// the backend does the generating, and when someone is signed in the
// wander is mirrored to the server as it happens.
//
// Persistence is strictly a side effect. Every call is fire-and-forget:
// if the server is down, the wander carries on exactly as it does for a
// signed-out visitor.
// ─────────────────────────────────────────────────────────────

// Restock the pool once fewer than this many never-dealt doors remain. Set so
// a refill is in flight well before the user can reach the end of the pool by
// shuffling — the deal is always instant, so a late refill shows up as repeats
// rather than as waiting.
const REFILL_BELOW = 24;

// The home hand: 6 doors in one grid, the last of them the surprise
// wildcard. When interests exist, 2 of the remaining 5 are topical — the
// general hand is dealt at 6 regardless so the grid never shrinks while the
// topical call is in flight.
const HAND = 6;
const TOPICAL_HAND = 2;

// Also restock every N shuffles regardless of how much pool is left.
//
// Without this the static pool is large enough to cover ~19 shuffles before the
// low-water mark trips, so a curious session sees nothing but the shipped list
// — which is exactly the "this feels hard coded" complaint, and it would be
// correct. One call per five shuffles keeps genuinely new doors trickling in
// while staying far inside the daily generation cap.
const REFILL_EVERY = 5;

// How much history to send as the exclude list. The backend caps at 80;
// anything bigger would just be trimmed server-side. Short lists taught the
// server to re-deal last week's doors — whatever falls off this list is
// fair game for the model to repeat.
const RECENT_EXCLUDE = 60;

// What a lens paragraph calls itself, stored as its first line ("The
// person:\n…"). Exported so the page can show the same label over the
// paragraph while it is still streaming in. The zoom lens is labelled by
// what it delivers, not by the button that asked for it.
export const LENS_LABELS = {
  argument: 'Why it matters',
  person: 'The person',
  zoom: 'The bigger picture',
};

// Persistence never breaks the wander. It only ever leaves a note.
function shrug(what, e) {
  console.warn(`[curio] ${what} didn't persist:`, e && e.message ? e.message : e);
}

// The topical row's answer to the static seed pool: the last visit's hand
// and pool, remembered per browser. The main row paints instantly from
// shipped JSON; this row's doors are personal, so its "shipped JSON" is
// whatever the last visit generated. Storage is a convenience, never a
// dependency — every access is guarded, and an empty cache just means the
// first-visit pop-in.
// In demo mode every per-browser memory lives under its own namespace —
// walked/dealt doors from the demo must never filter the real app's hands,
// and vice versa. demoMode.js wipes the namespace on each fresh entry so the
// demo always deals the scripted hand.
const CACHE_NS = isDemo() ? 'curio:demo:' : 'curio:';

const TOPICAL_CACHE_KEY = CACHE_NS + 'topical:v1';

function readTopicalCache() {
  try {
    const c = JSON.parse(localStorage.getItem(TOPICAL_CACHE_KEY));
    return c && Array.isArray(c.pool) && Array.isArray(c.hand) ? c : null;
  } catch {
    return null;
  }
}

function clearTopicalCache() {
  try {
    localStorage.removeItem(TOPICAL_CACHE_KEY);
  } catch {
    /* nothing to clear, or storage unavailable — same outcome */
  }
}

// Doors dealt on past visits, remembered per browser. This is what stops a
// new session opening on last week's hand — without it both the first paint
// (static pool) and the server (tiny exclude list) happily repeat themselves
// across sessions. Advisory only: every access is guarded, and losing the
// memory just means the odd familiar door.
const DEALT_CACHE_KEY = CACHE_NS + 'dealt:v1';
// Bigger than the shipped pool (92 doors) on purpose: at 60 a regular reader
// cycled back to doors from a few days ago and the app read as repetitive.
// The memory may well cover the whole static pool — every deal falls back to
// the least-recently-dealt doors rather than ever going blank.
const DEALT_REMEMBERED = 200;

// How long a hand may sit before coming back to home (or back to this tab)
// quietly deals a fresh one. "Today's doors" shouldn't mean "the doors from
// whenever the tab was opened".
const HAND_STALE_MS = 10 * 60 * 1000;

// Each door also has a lifespan of its own: shown this long without being
// opened, it retires and a fresh pool door takes its slot. Swaps are local —
// no network, no quota — so ignoring a door is never what spends anything.
// (Three minutes, down from five — an ignored door is a door not working.)
const DOOR_TTL_MS = 3 * 60 * 1000;
// How often the home screen checks for doors past their lifespan.
const DOOR_SWEEP_MS = 60 * 1000;

function readDealtCache() {
  try {
    const list = JSON.parse(localStorage.getItem(DEALT_CACHE_KEY));
    return Array.isArray(list) ? list.filter((l) => typeof l === 'string') : [];
  } catch {
    return [];
  }
}

// Pages actually walked through, remembered per browser — a different memory
// from the dealt one. Dealt knows which doors reached the screen; this knows
// which doors were opened and which page titles they landed on, however the
// reader got there: a home door, a page's own doors, a blurb link, the ask
// box, a saved or shared page. Without it, doors to already-visited pages
// kept coming back — cached pages serve the hand they were born with, and
// the server's exclude lists only ever saw the dealt labels.
const WALKED_CACHE_KEY = CACHE_NS + 'walked:v1';
// Longer than the dealt memory: walking through a door is a stronger signal
// than merely being shown one.
const WALKED_REMEMBERED = 300;
// How much of the walked tail rides along in server exclude lists. The hard
// guarantee is the client-side filter; the list just steers generation.
const WALKED_EXCLUDE = 20;

// One spelling for comparing door labels with page titles — the mirror of
// label_key in backend/curio/prompts.py, so both sides agree on what counts
// as the same door.
function labelKey(label) {
  return String(label)
    .replace(/’/g, "'")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ')
    .replace(/[?.! ]+$/, '');
}

function readWalkedCache() {
  try {
    const list = JSON.parse(localStorage.getItem(WALKED_CACHE_KEY));
    return Array.isArray(list) ? list.filter((l) => typeof l === 'string') : [];
  } catch {
    return [];
  }
}

export function useWander(user) {
  const signedIn = !!(user && user.id != null);

  const [view, setView] = useState('home'); // home | page | saved | map | atlas | recap | auth | settings | admin
  const [trail, setTrail] = useState([]); // current linear path (page objects)
  const [seeds, setSeeds] = useState(() => {
    // Instant first paint, avoiding doors remembered from past visits —
    // dealt and walked both. The memory now outgrows the shipped pool, so
    // when nothing truly new is left, top up avoiding only the recent tail —
    // the doors that come back are the ones from longest ago, not last
    // night's.
    const dealt = readDealtCache();
    const walked = readWalkedCache();
    const hand = pickSeeds(HAND, [...dealt, ...walked]);
    if (hand.length < HAND) {
      const avoid = [
        ...dealt.slice(-RECENT_EXCLUDE),
        ...walked.slice(-RECENT_EXCLUDE),
        ...hand.map((s) => s.label),
      ];
      hand.push(...pickSeeds(HAND - hand.length, avoid));
    }
    return hand.length ? hand : pickSeeds(HAND);
  });
  const [saved, setSaved] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [ask, setAsk] = useState('');
  const [followQ, setFollowQ] = useState('');
  const [moreLoading, setMoreLoading] = useState(false);
  const [doorsLoading, setDoorsLoading] = useState(false); // the page's door shuffle
  const [doorsError, setDoorsError] = useState(null); // quiet note under the page's doors
  const [activeLens, setActiveLens] = useState(null); // 'more' | lens id while one loads
  const [qaLoading, setQaLoading] = useState(false);
  const [recap, setRecap] = useState(null); // {path, synthesis, thread} | "loading" | {failed:msg}
  const [wanderRecaps, setWanderRecaps] = useState([]); // saved recaps of closed wanders, for the Saved view
  const [resumeHint, setResumeHint] = useState(null); // {wander, door} — shown once, quietly
  const [topicalSeeds, setTopicalSeeds] = useState([]); // doors near the user's saved interests
  const [pendingDoor, setPendingDoor] = useState(null); // {label, type, surprise} while a page loads
  const [streamingMore, setStreamingMore] = useState(null); // prose arriving token by token
  const [streamingQa, setStreamingQa] = useState(null); // {q, a} arriving token by token
  const [streamingBlurb, setStreamingBlurb] = useState(''); // page blurb arriving as the door opens
  const [streamStatus, setStreamStatus] = useState(null); // {attempt} | {fallback:true} while a door opens
  const [shareState, setShareState] = useState('idle'); // idle | busy | copied
  const [walkedRev, setWalkedRev] = useState(0); // bumps when the server adds to the walked memory
  // Whether the server's opened-door history reached this browser — surfaced
  // in Settings, because "is the filter actually fed?" must be answerable by
  // looking at the phone, not by reasoning about it.
  const [walkedSync, setWalkedSync] = useState(null); // null | {ok:true,count} | {ok:false,message}

  const scrollRef = useRef(null);
  const reqId = useRef(0); // ignore stale in-flight responses
  const didInit = useRef(false); // StrictMode double-mount guard
  const poolRef = useRef([...SEED_POOL]); // grows as the backend restocks it
  const seenRef = useRef(new Set()); // doors dealt in the current pass through the pool
  const dealtRef = useRef(null); // every door dealt — this session plus what past visits remember
  if (dealtRef.current === null) dealtRef.current = new Set(readDealtCache());
  const walkedRef = useRef(null); // walked labels/titles in order, for exclude lists
  if (walkedRef.current === null) walkedRef.current = readWalkedCache();
  const walkedKeysRef = useRef(null); // the same, normalised, for fast filtering
  if (walkedKeysRef.current === null)
    walkedKeysRef.current = new Set(walkedRef.current.map(labelKey));
  const walkedHydratedRef = useRef(false); // the server's walked memory arrived this session
  const walkedTriedAtRef = useRef(0); // throttles the return-home retry
  const walkedAttemptsRef = useRef(0); // self-rearming retries give up after a while
  const walkedRetryRef = useRef(null); // the pending retry timer
  const refillingRef = useRef(false); // one restock call at a time
  const seedsLoadingRef = useRef(false); // one hand refresh at a time
  const handFreshAtRef = useRef(Date.now()); // when the main hand was last dealt
  const doorAgesRef = useRef(new Map()); // label → when it reached the screen
  const shufflesRef = useRef(0); // drives the periodic restock
  // The topical row keeps its own pool, same machinery as the main one.
  const topicalPoolRef = useRef([]);
  const topicalSeenRef = useRef(new Set());
  const topicalRefillingRef = useRef(false);
  const topicalShufflesRef = useRef(0);
  const topicalLastTryRef = useRef(0); // throttles the return-home retry
  const topicalRetryRef = useRef(null); // pending timer after a failed load
  const topicalSeedsRef = useRef(topicalSeeds);
  topicalSeedsRef.current = topicalSeeds;
  const idRef = useRef(0); // unique ids for tree nodes
  const visitedRef = useRef([]); // every page opened this wander, with parent links — the tree
  const seedsRef = useRef(seeds); // seeds read from inside async callbacks
  seedsRef.current = seeds;

  // ── server mirror ──────────────────────────────────────────
  const wanderIdRef = useRef(null); // server id of the wander in progress
  const wanderPromiseRef = useRef(null); // in-flight create, so we only make one
  const wanderClosedRef = useRef(null); // id already closed with its recap attached
  const serverIdsRef = useRef(new Map()); // nodeId → Promise<serverId | null>

  const current = trail[trail.length - 1] || null;

  useEffect(() => {
    if (didInit.current) return;
    didInit.current = true;
    // Paint the topical row from the last visit's cache right away — before
    // auth has even resolved. The refresh that follows sign-in swaps in
    // fresh doors the same quiet way the main row does.
    const cached = readTopicalCache();
    if (cached && cached.hand.length) {
      topicalPoolRef.current = cached.pool;
      // Old caches may hold the 4-door hand of the separate-row era; the
      // folded grid wants exactly 3. Doors walked since the cache was
      // written stay out too — without the filter, a door opened on the
      // last visit greeted the reader again on the next one.
      setTopicalSeeds(cached.hand.filter(notWalked).slice(0, TOPICAL_HAND));
      for (const s of cached.hand) topicalSeenRef.current.add(s.label);
      markDealt(cached.hand.map((s) => s.label));
    }
    // The first-paint hand counts as dealt too — otherwise tomorrow's first
    // paint could deal today's doors right back.
    markDealt(seedsRef.current.map((s) => s.label));
    loadSeeds();
    const params = new URLSearchParams(window.location.search);
    const door = params.get('door');
    const share = params.get('share');
    const deepView = params.get('view');
    if (door) openDoorToken(door);
    else if (share) openShareToken(share);
    else if (['home', 'saved', 'map', 'atlas', 'recap', 'settings'].includes(deepView)) {
      // The daily email's tip and settings links land here (?view=atlas).
      // Clean the URL the same way door links do, then open that corner.
      window.history.replaceState({}, '', window.location.pathname);
      setView(deepView);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Back to the top when the view changes; navigation within the page view
  // scrolls explicitly at launch instead (scrollTop() in openPage and the
  // crumb/tree jumps). Keying this off trail.length used to yank the reader
  // to the top at the exact moment a streamed page landed, mid-read.
  const scrollTop = () => {
    if (scrollRef.current) scrollRef.current.scrollTo(0, 0);
  };
  useEffect(() => {
    scrollTop();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view]);

  // The Saved view also shows the recaps kept with "Save & close". Refreshed
  // each time the view opens — the list changes rarely and the payload is small.
  useEffect(() => {
    if (view !== 'saved' || !signedIn) return;
    let live = true;
    api
      .listWanders()
      .then((r) => {
        if (!live) return;
        setWanderRecaps(
          (r.wanders || []).filter((x) => x.recapSaved && x.recap && x.recap.synthesis)
        );
      })
      .catch((e) => shrug('closed wanders', e));
    return () => {
      live = false;
    };
  }, [view, signedIn]);

  // Signing in pulls down the durable half: saved pages, and the quiet
  // "you left off at ___". Signing out puts the screen back to anonymous.
  useEffect(() => {
    if (user === undefined) return; // auth still unknown

    if (!signedIn) {
      setSaved([]);
      setWanderRecaps([]);
      setResumeHint(null);
      setTopicalSeeds([]);
      topicalPoolRef.current = [];
      topicalSeenRef.current = new Set();
      topicalShufflesRef.current = 0;
      clearTopicalCache();
      clearTimeout(topicalRetryRef.current);
      wanderIdRef.current = null;
      wanderPromiseRef.current = null;
      serverIdsRef.current = new Map();
      // The next account starts its own history sync from scratch.
      setWalkedSync(null);
      walkedHydratedRef.current = false;
      walkedAttemptsRef.current = 0;
      clearTimeout(walkedRetryRef.current);
      return;
    }

    let live = true;
    api
      .listSaves()
      .then((r) => {
        if (!live) return;
        const fromServer = (r.saves || []).map((p) => ({
          ...p,
          serverId: p.id,
          more: p.more || [],
          qa: p.qa || [],
          buttons: p.buttons || [],
        }));
        // Anything saved before signing in stays put, at the top.
        setSaved((local) => {
          const have = new Set(fromServer.map((p) => p.title));
          return [...local.filter((p) => !have.has(p.title)), ...fromServer];
        });
      })
      .catch((e) => shrug('saved pages', e));

    api
      .resume()
      .then((r) => {
        if (!live) return;
        if (r && (r.wander || r.door)) setResumeHint(r);
      })
      .catch((e) => shrug('resume', e));

    // The mount-time hydration trusted the cache blindly; now that we know
    // who this is, doors cached by a different account get wiped before the
    // refresh runs.
    const cachedTopical = readTopicalCache();
    if (cachedTopical && cachedTopical.userId !== user.id) {
      clearTopicalCache();
      topicalPoolRef.current = [];
      topicalSeenRef.current = new Set();
      setTopicalSeeds([]);
    }

    // One gated call, same shape as loadSeeds. The server checks whether any
    // topics are saved (they never travel to the client for this); an empty
    // answer just means the row stays hidden.
    loadTopicalSeeds(() => live);

    // The server's walked memory joins the browser's. The demo keeps its
    // scripted hand: its fixture backend has no atlas to listen to.
    if (!isDemo()) hydrateWalked(() => live);

    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, signedIn]);

  // The row must not depend on one call at sign-in succeeding — free models
  // fail routinely, and a session-long blank row for one flaky call reads as
  // a broken feature. Coming back to home retries quietly: at most once per
  // half minute, never while a load is in flight, free when no topics exist
  // (the server answers empty before the quota gate).
  useEffect(() => {
    if (view !== 'home' || !signedIn) return;
    if (topicalSeedsRef.current.length || topicalRefillingRef.current) return;
    if (Date.now() - topicalLastTryRef.current < 30000) return;
    loadTopicalSeeds();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, signedIn]);

  // One failed fetch at sign-in must not mean a whole session without the
  // server's walked memory — that call is what keeps already-opened doors
  // away on a device whose own memory is blank. Coming back home retries,
  // gently: at most once per half minute, never once it has succeeded.
  useEffect(() => {
    if (view !== 'home' || !signedIn || isDemo()) return;
    if (walkedHydratedRef.current) return;
    if (Date.now() - walkedTriedAtRef.current < 30000) return;
    hydrateWalked(() => true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, signedIn]);

  // The main row ages too. Coming back to the home screen — or back to this
  // tab — after the hand has sat a while deals a fresh one, so a session left
  // open overnight doesn't greet the morning with yesterday's doors.
  useEffect(() => {
    if (view !== 'home') return;
    const refreshIfStale = () => {
      if (document.visibilityState === 'hidden') return;
      if (Date.now() - handFreshAtRef.current < HAND_STALE_MS) return;
      loadSeeds();
    };
    refreshIfStale();
    document.addEventListener('visibilitychange', refreshIfStale);
    return () => document.removeEventListener('visibilitychange', refreshIfStale);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view]);

  // Each door's clock starts when it reaches the screen. Labels that leave
  // the hand take their stamps with them, so a door dealt again later starts
  // a fresh life.
  useEffect(() => {
    const onScreen = new Set([...seeds, ...topicalSeeds].map((s) => s.label));
    const ages = doorAgesRef.current;
    const now = Date.now();
    for (const l of onScreen) if (!ages.has(l)) ages.set(l, now);
    for (const l of [...ages.keys()]) if (!onScreen.has(l)) ages.delete(l);
  }, [seeds, topicalSeeds]);

  // The per-door lifespan: while home is in view, doors that have sat
  // unclicked past DOOR_TTL_MS retire one by one — each swap keeps its slot,
  // so the hand never jumps, just quietly turns over.
  useEffect(() => {
    if (view !== 'home') return;
    const sweep = () => {
      if (document.visibilityState === 'hidden') return;
      retireStaleDoors();
    };
    sweep();
    const iv = setInterval(sweep, DOOR_SWEEP_MS);
    document.addEventListener('visibilitychange', sweep);
    return () => {
      clearInterval(iv);
      document.removeEventListener('visibilitychange', sweep);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view]);

  // ── server mirror helpers ──────────────────────────────────

  function ensureWander() {
    if (!signedIn) return Promise.resolve(null);
    if (wanderIdRef.current != null) return Promise.resolve(wanderIdRef.current);
    if (!wanderPromiseRef.current) {
      const p = api
        .createWander()
        .then((r) => {
          // A fresh start may have landed while the create was in flight; the
          // id then belongs to the abandoned wander, not to whatever the
          // reader is doing now.
          if (wanderPromiseRef.current === p) wanderIdRef.current = r.id;
          return r.id;
        })
        .catch((e) => {
          shrug('new wander', e);
          if (wanderPromiseRef.current === p) wanderPromiseRef.current = null;
          return null;
        });
      wanderPromiseRef.current = p;
    }
    return wanderPromiseRef.current;
  }

  function attachServerId(nodeId, serverId) {
    const vi = visitedRef.current.findIndex((n) => n.nodeId === nodeId);
    if (vi >= 0) visitedRef.current[vi] = { ...visitedRef.current[vi], serverId };
    setTrail((t) => t.map((p) => (p.nodeId === nodeId ? { ...p, serverId } : p)));
  }

  function persistPage(page) {
    if (!signedIn) return;
    const p = ensureWander()
      .then((wid) => {
        if (wid == null) return null;
        return api
          .appendPage(wid, {
            clientNodeId: page.nodeId,
            parentClientNodeId: page.parentId,
            kind: page.kind,
            title: page.title,
            blurb: page.blurb,
            buttons: page.buttons,
            realm: page.realm,
          })
          .then((r) => {
            attachServerId(page.nodeId, r.id);
            return r.id;
          });
      })
      .catch((e) => {
        shrug('page', e);
        return null;
      });
    serverIdsRef.current.set(page.nodeId, p);
  }

  // The append may still be in flight when someone hits "Tell me more".
  function resolveServerId(nodeId) {
    const pending = serverIdsRef.current.get(nodeId);
    if (pending) return pending;
    const node = visitedRef.current.find((n) => n.nodeId === nodeId);
    return Promise.resolve(node && node.serverId != null ? node.serverId : null);
  }

  function persistPatch(nodeId, patch) {
    if (!signedIn) return;
    resolveServerId(nodeId)
      .then((id) => (id == null ? null : api.patchPage(id, patch)))
      .catch((e) => shrug('page detail', e));
  }

  // ── seeds ──────────────────────────────────────────────────

  function addToPool(newSeeds) {
    const have = new Set(poolRef.current.map((s) => s.label));
    for (const s of newSeeds) {
      if (s && s.label && !have.has(s.label)) poolRef.current.push(s);
    }
  }

  // Every deal goes through here so the memory of dealt doors survives the
  // session (capped — the tail is the recent past, which is what matters).
  // Idempotent on purpose: StrictMode re-runs state updaters that call this.
  function markDealt(labels) {
    for (const l of labels) dealtRef.current.add(l);
    try {
      localStorage.setItem(
        DEALT_CACHE_KEY,
        JSON.stringify([...dealtRef.current].slice(-DEALT_REMEMBERED))
      );
    } catch {
      /* storage blocked — the memory just lives for this session */
    }
  }

  // Walking through a door — or landing on a page by any other road — goes in
  // the walked memory: original spelling in the list (for exclude lists the
  // server reads), normalised key in the set (for filtering). Falsy entries
  // are skipped so a surprise door's null label can be passed without
  // ceremony.
  function markWalked(labels) {
    let grew = false;
    for (const l of labels) {
      if (!l) continue;
      const key = labelKey(l);
      if (walkedKeysRef.current.has(key)) continue;
      walkedKeysRef.current.add(key);
      walkedRef.current.push(l);
      grew = true;
    }
    if (!grew) return;
    if (walkedRef.current.length > WALKED_REMEMBERED) {
      walkedRef.current = walkedRef.current.slice(-WALKED_REMEMBERED);
      walkedKeysRef.current = new Set(walkedRef.current.map(labelKey));
    }
    try {
      localStorage.setItem(WALKED_CACHE_KEY, JSON.stringify(walkedRef.current));
    } catch {
      /* storage blocked — the memory just lives for this session */
    }
    // Walking through a door retires it from the screen too — coming home
    // from the page it opened shouldn't find the same door still on offer.
    sweepWalkedOffScreen();
  }

  // Doors that lead somewhere already walked leave the screen: the hand
  // swaps replacements into the emptied slots (the same quiet turn-over the
  // per-door lifespan does), the topical row simply closes the gap.
  function sweepWalkedOffScreen() {
    setSeeds((cur) => {
      const keep = cur.filter(notWalked);
      if (keep.length === cur.length) return cur;
      const fresh = dealNovel(
        poolRef.current,
        cur.length - keep.length,
        keep.map((s) => s.label),
        seenRef.current
      );
      markDealt(fresh.map((s) => s.label));
      return [...keep, ...fresh];
    });
    setTopicalSeeds((cur) => cur.filter(notWalked));
  }

  // The filter every hand goes through: a door whose label matches a walked
  // page (by the shared key, so "Why cats purr?" and "Why Cats Purr" agree)
  // never reaches the screen while anything fresh is available.
  function notWalked(s) {
    return !walkedKeysRef.current.has(labelKey(s.label));
  }

  // The browser's walked memory, backed by the server's. localStorage
  // forgets — a new phone, a cleared cache — while the atlas remembers every
  // page this account ever opened. Folding those titles in at sign-in is
  // what keeps "doors I've already opened" off the screen on every device,
  // not just the one that did the opening.
  async function hydrateWalked(isLive) {
    walkedTriedAtRef.current = Date.now();
    walkedAttemptsRef.current += 1;
    try {
      const j = await api.getWalked();
      walkedHydratedRef.current = true; // the server answered — no retries needed
      if (!isLive()) return;
      const titles = (j && j.titles) || [];
      setWalkedSync({ ok: true, count: titles.length });
      let grew = false;
      for (const t of titles) {
        if (!t) continue;
        const key = labelKey(t);
        if (walkedKeysRef.current.has(key)) continue;
        walkedKeysRef.current.add(key);
        grew = true;
      }
      // Keys only: the localStorage list stays the browser's own diary, and
      // the server already knows these titles — no need to echo them back
      // in exclude lists.
      if (!grew) return;
      // The hand on screen was dealt before the server's memory arrived;
      // swap out whatever it now rules out, keeping the clean doors put.
      sweepWalkedOffScreen();
      setWalkedRev((n) => n + 1); // home's shelves re-deal off this
    } catch (e) {
      shrug('walked history', e); // the browser memory still covers the usual case
      if (!isLive()) return;
      setWalkedSync({ ok: false, message: e && e.message ? e.message : String(e) });
      // Failing silently once was how a whole session could run with no
      // server memory. Re-arm quietly — the backend may be mid-restart or
      // the radio mid-wake — and stop insisting after ten tries.
      if (walkedAttemptsRef.current < 10) {
        clearTimeout(walkedRetryRef.current);
        walkedRetryRef.current = setTimeout(() => {
          if (!walkedHydratedRef.current) hydrateWalked(isLive);
        }, 30000);
      }
    }
  }

  async function loadSeeds() {
    // Background refresh: home is already showing pool seeds; fresh doors
    // swap in with a fade. The exclude list is the remembered past, not just
    // the four on screen — with only those four the server was free to
    // regenerate last week's doors, and did.
    if (seedsLoadingRef.current) return;
    seedsLoadingRef.current = true;
    try {
      const onScreen = seedsRef.current.map((s) => s.label);
      // Most-important-first: the server keeps only the first 80 entries, so
      // the on-screen hand and the walked tail must never be what trimming
      // throws away.
      const exclude = [
        ...new Set([
          ...onScreen,
          ...walkedRef.current.slice(-WALKED_EXCLUDE),
          ...[...dealtRef.current].slice(-RECENT_EXCLUDE),
        ]),
      ];
      const j = await api.generateSeeds({ count: HAND, exclude });
      // Take whatever came back rather than insisting on a full hand. Free
      // models miscount constantly, and demanding the exact count meant a
      // perfectly good smaller hand was thrown away — leaving the static pool
      // on screen and making the app look like it never generates anything.
      if (j.seeds && j.seeds.length) {
        addToPool(j.seeds);
        // The dealt memory is longer than the exclude list the server saw,
        // so a "fresh" hand can still carry a door from further back. Deal
        // the genuinely new ones first; repeats only fill what's left.
        const novel = j.seeds.filter((s) => !dealtRef.current.has(s.label) && notWalked(s));
        const unwalked = novel.length ? novel : j.seeds.filter(notWalked);
        const hand = (unwalked.length ? unwalked : j.seeds).slice(0, HAND);
        if (hand.length < HAND) {
          hand.push(
            ...dealNovel(poolRef.current, HAND - hand.length, hand.map((s) => s.label), seenRef.current)
          );
        }
        markDealt(hand.map((s) => s.label));
        handFreshAtRef.current = Date.now();
        setSeeds(hand); // fresh doors, fades in
      }
    } catch {
      /* keep pool seeds */
    } finally {
      seedsLoadingRef.current = false;
    }
  }

  // Quietly restock the pool with novel doors when the supply the user has
  // never been dealt runs low.
  //
  // The count is taken against dealtRef, not seenRef. seenRef gets reset every
  // time the pool wraps, and refilling off it meant that after the first wrap
  // the app believed it had a full pool of unseen doors forever — so it stopped
  // asking the backend for new ones entirely, and the home screen became the
  // static list on a loop. That is the bug behind "it feels hard coded".
  async function maybeRefillPool(force = false) {
    if (refillingRef.current) return;
    const novel = poolRef.current.filter((s) => !dealtRef.current.has(s.label) && notWalked(s));
    if (!force && novel.length >= REFILL_BELOW) return;
    refillingRef.current = true;
    const recent = [
      ...new Set([
        ...walkedRef.current.slice(-WALKED_EXCLUDE),
        ...[...dealtRef.current].slice(-RECENT_EXCLUDE),
      ]),
    ];
    try {
      const j = await api.generateSeeds({ count: 6, exclude: recent });
      if (j.seeds && j.seeds.length) addToPool(j.seeds);
    } catch {
      /* pool just cycles until the next attempt */
    } finally {
      refillingRef.current = false;
    }
  }

  // Deal n doors with a strict preference order: doors never dealt in any
  // session beat doors merely unseen in this one, which beat doors not on
  // screen right now. Recurrence only happens when the pool truly holds
  // nothing newer — which is exactly when the background restock kicks in.
  function dealNovel(pool, n, avoid, seen) {
    const taken = [...avoid];
    // A door that leads somewhere already walked is dead weight however
    // novel the dealt memory thinks it is — every tier skips those, and only
    // the last resort reaches back into the full pool, because the one thing
    // worse than a familiar door is an empty slot.
    const unwalked = pool.filter(notWalked);
    const hand = pickSeeds(n, taken, unwalked.filter((s) => !dealtRef.current.has(s.label)));
    if (hand.length < n) {
      hand.push(
        ...pickSeeds(
          n - hand.length,
          [...taken, ...hand.map((s) => s.label)],
          unwalked.filter((s) => !seen.has(s.label))
        )
      );
    }
    if (hand.length < n) {
      hand.push(...pickSeeds(n - hand.length, [...taken, ...hand.map((s) => s.label)], unwalked));
    }
    if (hand.length < n) {
      hand.push(...pickSeeds(n - hand.length, [...taken, ...hand.map((s) => s.label)], pool));
    }
    return hand;
  }

  // Home's shelves and kind chips deal through this: unwalked doors only,
  // never-dealt ones first. Unlike the hand — which must never go blank, so
  // dealNovel's last resort may reach back into walked doors — a shelf that
  // runs short simply stays short: re-offering a door the reader has walked
  // through reads as a broken memory, while a gap just reads as a quiet
  // day. A short deal also asks the backend for fresh doors, so the next
  // look at home has new stock to deal from.
  function dealShelf(n, avoid, kind) {
    if (!(n > 0)) return [];
    const pool = poolRef.current.filter((s) => (s.type || 'topic') === kind && notWalked(s));
    const hand = pickSeeds(n, avoid, pool.filter((s) => !dealtRef.current.has(s.label)));
    if (hand.length < n) {
      hand.push(...pickSeeds(n - hand.length, [...avoid, ...hand.map((s) => s.label)], pool));
    }
    // Deferred: this runs inside Home's render pass, and a fetch is not a
    // render's business.
    if (hand.length < n) setTimeout(() => maybeRefillPool(true), 0);
    return hand;
  }

  function shuffleDoors() {
    // Instant: deal the most novel hand the pool can give. If the session
    // has exhausted it, recycle the oldest rather than ever making the user
    // wait.
    setSeeds((currentSeeds) => {
      for (const s of currentSeeds) seenRef.current.add(s.label);
      const onScreen = currentSeeds.map((s) => s.label);
      markDealt(onScreen);
      const fresh = dealNovel(poolRef.current, HAND, onScreen, seenRef.current);
      markDealt(fresh.map((s) => s.label));
      return fresh;
    });
    handFreshAtRef.current = Date.now(); // a shuffled hand is a fresh hand
    shufflesRef.current += 1;
    maybeRefillPool(shufflesRef.current % REFILL_EVERY === 0);
  }

  // A door that has been shown DOOR_TTL_MS without being opened retires: it
  // joins the dealt memory (so it won't be re-dealt soon) and the most novel
  // pool door available takes its exact slot — recycling the least-recent
  // only when nothing newer exists, because even a familiar door beats one
  // the reader has already ignored for three minutes. Purely local — the
  // pool restock afterwards goes through the same throttled background call
  // every shuffle uses.
  function retireStaleDoors() {
    const now = Date.now();
    const ages = doorAgesRef.current;
    const expiredOf = (hand) =>
      new Set(hand.filter((s) => now - (ages.get(s.label) ?? now) > DOOR_TTL_MS).map((s) => s.label));

    let swapped = false;
    const onScreen = () => [
      ...seedsRef.current.map((s) => s.label),
      ...topicalSeedsRef.current.map((s) => s.label),
    ];

    const expired = expiredOf(seedsRef.current);
    if (expired.size) {
      for (const l of expired) seenRef.current.add(l);
      markDealt([...expired]);
      const fresh = dealNovel(
        poolRef.current.filter((s) => !expired.has(s.label)),
        expired.size,
        onScreen(),
        seenRef.current
      );
      if (fresh.length) {
        markDealt(fresh.map((s) => s.label));
        let i = 0;
        setSeeds(seedsRef.current.map((s) => (expired.has(s.label) && i < fresh.length ? fresh[i++] : s)));
        swapped = true;
      }
    }

    const topicalExpired = expiredOf(topicalSeedsRef.current);
    if (topicalExpired.size) {
      for (const l of topicalExpired) topicalSeenRef.current.add(l);
      markDealt([...topicalExpired]);
      const fresh = dealNovel(
        topicalPoolRef.current,
        topicalExpired.size,
        onScreen(),
        topicalSeenRef.current
      );
      if (fresh.length) {
        markDealt(fresh.map((s) => s.label));
        let i = 0;
        setTopicalSeeds(
          topicalSeedsRef.current.map((s) =>
            topicalExpired.has(s.label) && i < fresh.length ? fresh[i++] : s
          )
        );
        swapped = true;
      }
      maybeRefillTopicalPool();
    }

    if (swapped) {
      // A hand that just turned over is fresh content — don't let the 10-min
      // whole-hand refresh immediately churn it again.
      handFreshAtRef.current = now;
      maybeRefillPool();
    }
  }

  // ── topical seeds ("things you're curious about") ──────────
  //
  // Same pool-and-shuffle machinery as the main doors, fed from the user's
  // saved interests instead of random domains. Everything dealt here is also
  // recorded in dealtRef so the two rows exclude each other's doors.

  function addToTopicalPool(newSeeds) {
    const have = new Set(topicalPoolRef.current.map((s) => s.label));
    for (const s of newSeeds) {
      if (s && s.label && !have.has(s.label)) topicalPoolRef.current.push(s);
    }
  }

  // Remember the pool and the hand on screen, so the next visit paints them
  // before any network happens. Owner-stamped: sign-in as someone else wipes
  // it rather than showing another account's doors.
  function persistTopical(hand) {
    try {
      if (!user || user.id == null) return;
      localStorage.setItem(
        TOPICAL_CACHE_KEY,
        JSON.stringify({ userId: user.id, pool: topicalPoolRef.current.slice(-40), hand })
      );
    } catch {
      /* storage full or blocked — the row just loads the slow way next time */
    }
  }

  async function loadTopicalSeeds(stillLive = () => true) {
    if (topicalRefillingRef.current) return;
    topicalRefillingRef.current = true;
    topicalLastTryRef.current = Date.now();
    try {
      // 8 (the API cap) rather than 6: dealing 4 out of 6 left the pool two
      // doors deep, which put a fresh generation behind nearly every shuffle.
      const exclude = [
        ...new Set([
          ...walkedRef.current.slice(-WALKED_EXCLUDE),
          ...[...dealtRef.current].slice(-RECENT_EXCLUDE),
        ]),
      ];
      const j = await api.generateTopicalSeeds({ count: 8, exclude });
      if (!stillLive()) return;
      if (j.seeds && j.seeds.length) {
        addToTopicalPool(j.seeds);
        // Same novelty-first deal as the main row: repeats from beyond the
        // server's exclude window go to the back of the hand, not the screen.
        const novel = j.seeds.filter((s) => !dealtRef.current.has(s.label) && notWalked(s));
        const unwalked = novel.length ? novel : j.seeds.filter(notWalked);
        const hand = (unwalked.length ? unwalked : j.seeds).slice(0, TOPICAL_HAND);
        for (const s of hand) topicalSeenRef.current.add(s.label);
        markDealt(hand.map((s) => s.label));
        setTopicalSeeds(hand);
      }
    } catch (e) {
      // Free models fail routinely, and the return-home retry only re-fires
      // on navigation — a failure while sitting on home would otherwise
      // dead-end the row until the user left and came back. One quiet timer
      // covers that. Quota errors don't retry: every try would charge again.
      if (signedIn && !e.quota && !topicalSeedsRef.current.length) {
        clearTimeout(topicalRetryRef.current);
        topicalRetryRef.current = setTimeout(() => {
          if (!topicalSeedsRef.current.length && !topicalRefillingRef.current) loadTopicalSeeds();
        }, 31000);
      }
    } finally {
      topicalRefillingRef.current = false;
    }
  }

  // Whatever hand is showing is what the next visit paints first.
  useEffect(() => {
    if (topicalSeeds.length) persistTopical(topicalSeeds);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [topicalSeeds]);

  // Settings saved (topics may have changed): forget the old pool and deal a
  // fresh hand, so the row reflects the new interests without a page reload.
  function refreshTopicalSeeds() {
    clearTopicalCache(); // the old pool answers the old topics
    topicalPoolRef.current = [];
    topicalSeenRef.current = new Set();
    topicalShufflesRef.current = 0;
    topicalLastTryRef.current = 0; // let the reload happen immediately
    setTopicalSeeds([]);
    loadTopicalSeeds();
  }

  async function maybeRefillTopicalPool(force = false) {
    if (topicalRefillingRef.current) return;
    const novel = topicalPoolRef.current.filter(
      (s) => !dealtRef.current.has(s.label) && notWalked(s)
    );
    if (!force && novel.length >= 8) return;
    topicalRefillingRef.current = true;
    try {
      const exclude = [
        ...new Set([
          ...walkedRef.current.slice(-WALKED_EXCLUDE),
          ...[...dealtRef.current].slice(-RECENT_EXCLUDE),
        ]),
      ];
      const j = await api.generateTopicalSeeds({ count: 8, exclude });
      if (j.seeds && j.seeds.length) {
        addToTopicalPool(j.seeds);
        persistTopical(topicalSeedsRef.current);
      }
    } catch {
      /* pool just cycles until the next attempt */
    } finally {
      topicalRefillingRef.current = false;
    }
  }

  function shuffleTopicalDoors() {
    setTopicalSeeds((current) => {
      for (const s of current) topicalSeenRef.current.add(s.label);
      const onScreen = current.map((s) => s.label);
      markDealt(onScreen);
      const fresh = dealNovel(topicalPoolRef.current, TOPICAL_HAND, onScreen, topicalSeenRef.current);
      markDealt(fresh.map((s) => s.label));
      return fresh;
    });
    topicalShufflesRef.current += 1;
    maybeRefillTopicalPool(topicalShufflesRef.current % REFILL_EVERY === 0);
  }

  // ── the core tap ───────────────────────────────────────────

  async function openPage(label, type, resetTo = null, surprise = false) {
    const myReq = ++reqId.current;
    setLoading(true);
    setError(null);
    // The tapped door is known before any network happens — the loading view
    // shows it as a provisional title instead of a bare spinner. reqSeq gives
    // the loading view a per-tap key that works even for label-less surprise
    // doors (caption timers and the wait card reset on every tap).
    setPendingDoor({ label: surprise ? null : label, type, surprise, reqSeq: myReq });
    setStreamStatus(null);
    clearPageExtras();
    setResumeHint(null); // shown once; opening any door retires it
    setView('page');
    scrollTop(); // start reading at the top of the skeleton, not mid-old-page
    // Last 4 steps are enough context; unbounded history slows every deep tap.
    const priorTitles = (resetTo !== null ? [] : trail).map((p) => p.title).slice(-4);
    // Tree bookkeeping: capture the parent before the await.
    const parentId = resetTo !== null ? null : current ? current.nodeId : null;
    // The surprise promise is "somewhere I haven't been" — the walked memory
    // is the honest record of that, across sessions, not just this wander's
    // tree. The server keeps the first 20 entries: 14 walked + the 6 on
    // screen fit exactly.
    const exclude = surprise
      ? [...walkedRef.current.slice(-14), ...seedsRef.current.map((s) => s.label)]
      : [];
    try {
      const j = await api.streamPage(
        {
          label: surprise ? null : label,
          kind: type,
          path: priorTitles,
          surprise,
          exclude,
        },
        // Blurb words as the model writes them — shown under the provisional
        // title while the rest of the page finishes. Guarded against stale
        // taps the same way the final result is.
        (_chunk, full) => {
          if (myReq === reqId.current) setStreamingBlurb(full);
        },
        // Honest wait news — the server moved to another model, or the
        // stream gave way to the slower JSON path. The loading caption
        // turns it into words; no model names ever arrive here.
        (status) => {
          if (myReq === reqId.current) setStreamStatus(status);
        }
      );
      if (myReq !== reqId.current) return; // user navigated away — drop stale result
      const title = j.title || label || 'Somewhere unexpected';
      // The walked memory records both the label tapped and the title it
      // landed on (they often differ) — marked before the buttons filter so
      // a cached page pointing back where the reader has been, or at itself,
      // sheds those doors on arrival.
      markWalked([label, title]);
      const page = {
        nodeId: ++idRef.current,
        parentId,
        kind: type,
        title,
        blurb: j.blurb || '',
        buttons: (j.buttons || []).filter((b) => b && b.label && notWalked(b)).slice(0, 5),
        terms: (j.terms || []).slice(0, 4),
        realm: j.realm || null, // atlas territory, tagged at generation
        mood: j.mood || null, // the mascot director's pick, same breath
        move: j.move || null, // and his chosen entrance
      };
      visitedRef.current.push(page);
      setTrail((t) => (resetTo !== null ? [page] : [...t, page]));
      persistPage(page);
    } catch (e) {
      if (myReq !== reqId.current) return;
      setError({ label, type, resetTo, surprise, quota: !!e.quota, message: e.message });
    } finally {
      if (myReq === reqId.current) {
        setLoading(false);
        setPendingDoor(null);
        setStreamingBlurb('');
        setStreamStatus(null);
      }
    }
  }

  function clearPageExtras() {
    setFollowQ('');
    setMoreLoading(false);
    setQaLoading(false);
    setShareState('idle');
    setDoorsError(null); // the note belonged to the page it appeared on
  }

  // ── the page's own shuffle ("Where to next?") ──────────────
  // Unlike the home shuffle there is no pool to deal from — a page's hand is
  // whatever its generation produced — so a shuffle here is one generation:
  // fresh doors grown from this page's own subject. The passed-over labels
  // join the dealt memory so no row deals them back, and the swap is
  // view-only: the stored wander keeps the page's original doors.
  async function shufflePageDoors() {
    if (!current || doorsLoading) return;
    const idx = trail.length - 1;
    const { title, blurb, buttons = [] } = current;
    setDoorsLoading(true);
    setDoorsError(null);
    try {
      // Most-important-first — the server keeps only the first 80 entries:
      // the hand being replaced, then the walked tail (which covers the
      // trail's titles too), then the dealt tail.
      const exclude = [
        ...new Set([
          ...buttons.map((b) => b.label),
          ...walkedRef.current.slice(-WALKED_EXCLUDE),
          ...[...dealtRef.current].slice(-RECENT_EXCLUDE),
        ]),
      ];
      const j = await api.generatePageDoors({ title, said: blurb, exclude });
      const fresh = (j.seeds || []).filter(notWalked).slice(0, 5);
      if (fresh.length) {
        markDealt(buttons.map((b) => b.label)); // shown, and passed over
        // Guarded by title: a result landing after the user walked on
        // patches nothing.
        patchPage(idx, title, () => ({ buttons: fresh }));
      } else {
        setDoorsError("New doors didn't come — try again.");
      }
    } catch (e) {
      setDoorsError(e.quota ? e.message : "New doors didn't come — try again.");
    } finally {
      setDoorsLoading(false);
    }
  }

  function goToCrumb(i) {
    reqId.current++; // cancel any in-flight page
    setLoading(false);
    setError(null);
    clearPageExtras();
    setRecap(null); // leaving via the header must not strand a stale recap
    if (i < 0) {
      setView('home');
      return;
    }
    setTrail((t) => t.slice(0, i + 1));
    setView('page');
    scrollTop();
  }

  function openSaved(p) {
    // Show the exact page that was saved — no refetch, no API call.
    reqId.current++;
    setLoading(false);
    setError(null);
    clearPageExtras();
    markWalked([p.title]); // reopening a stored page counts as walking it
    const page = {
      ...p,
      nodeId: ++idRef.current,
      parentId: null,
      buttons: (p.buttons || []).filter((b) => b && b.label && notWalked(b)),
    };
    visitedRef.current.push(page);
    setTrail([page]);
    setView('page');
    scrollTop();
  }

  // Jump anywhere in the tree: rebuild the linear trail from root to that node.
  function jumpToNode(n) {
    reqId.current++;
    setLoading(false);
    setError(null);
    clearPageExtras();
    const byId = new Map(visitedRef.current.map((x) => [x.nodeId, x]));
    const path = [];
    let cur = n;
    while (cur) {
      path.unshift(cur);
      cur = cur.parentId != null ? byId.get(cur.parentId) : null;
    }
    setTrail(path);
    setView('page');
    scrollTop();
  }

  // Update the current page in place, but only if the user hasn't navigated away.
  function patchPage(idx, title, patch) {
    setTrail((t) => {
      if (!(t[idx] && t[idx].title === title)) return t;
      const updated = { ...t[idx], ...patch(t[idx]) };
      const vi = visitedRef.current.findIndex((n) => n.nodeId === updated.nodeId);
      if (vi >= 0) visitedRef.current[vi] = updated; // keep the tree copy current
      return t.map((p, i) => (i === idx ? updated : p));
    });
  }

  // With no lens: one level deeper, as ever. With one ('argument' | 'person'
  // | 'zoom'): the same page turned a different way. Either way the result
  // is one more deeper-paragraph — same streaming, same persistence, same
  // place in a share.
  //
  // A lens paragraph opens with its angle's name ("The person:") on a line
  // of its own, stored as plain text in front of the prose — so saves,
  // shares and read-aloud all keep the label without any schema change.
  async function tellMore(lens = null) {
    if (!current || moreLoading) return;
    const idx = trail.length - 1;
    const { nodeId, title, blurb, more = [], qa = [] } = current;
    setMoreLoading(true);
    setActiveLens(lens || 'more');
    setStreamingMore('');
    try {
      // Streams into a provisional paragraph as tokens arrive; the finished
      // text is then committed to the page like the non-streaming path did.
      // Stored more-paragraphs carry [[term]] markers for the links; the
      // model shouldn't see its own markup echoed back as context.
      const said = [blurb, ...more].join(' ').replace(/\[\[|\]\]/g, '');
      const onChunk = (_chunk, full) => setStreamingMore(full);
      const text = lens
        ? await api.streamLens({ title, said, lens }, onChunk)
        : await api.streamMore({ title, said }, onChunk);
      if (text) {
        const labelled =
          lens && LENS_LABELS[lens] ? `${LENS_LABELS[lens]}:\n${text}` : text;
        patchPage(idx, title, (p) => ({ more: [...(p.more || []), labelled] }));
        persistPatch(nodeId, { more: [...more, labelled], qa });
      }
    } catch {
      /* leave page as-is; button simply stops loading */
    } finally {
      setStreamingMore(null);
      setMoreLoading(false);
      setActiveLens(null);
    }
  }

  async function askFollowUp() {
    const q = followQ.trim();
    if (!q || !current || qaLoading) return;
    const idx = trail.length - 1;
    const { nodeId, title, blurb, more = [], qa = [] } = current;
    setFollowQ('');
    setQaLoading(true);
    setStreamingQa({ q, a: '' });
    try {
      const answer = await api.streamAsk(
        { title, said: [blurb, ...more].join(' ').replace(/\[\[|\]\]/g, ''), question: q },
        (_chunk, full) => setStreamingQa({ q, a: full })
      );
      if (answer) {
        patchPage(idx, title, (p) => ({ qa: [...(p.qa || []), { q, a: answer }] }));
        persistPatch(nodeId, { more, qa: [...qa, { q, a: answer }] });
      }
    } catch (e) {
      const a = e.quota ? e.message : "That one didn't come through — try asking again.";
      patchPage(idx, title, (p) => ({ qa: [...(p.qa || []), { q, a }] }));
    } finally {
      setStreamingQa(null);
      setQaLoading(false);
    }
  }

  // ── Closing the wander ─────────────────────────────────────
  // The user decides when they're done: a quiet "Close the wander" appears
  // once they've walked 3+ pages. No timers, no nudges.
  async function closeWander() {
    const path = visitedRef.current.map((n) => n.title);
    reqId.current++; // cancel any in-flight page
    setLoading(false);
    setError(null);
    clearPageExtras();
    setRecap('loading');
    setView('recap');
    try {
      const j = await api.generateRecap({ path });
      const done = { path, synthesis: j.synthesis || '', thread: j.thread || '' };
      setRecap(done);
      if (signedIn && wanderIdRef.current != null) {
        wanderClosedRef.current = wanderIdRef.current;
        api.closeWander(wanderIdRef.current, done).catch((e) => shrug('recap', e));
      }
    } catch (e) {
      setRecap({ failed: e.quota ? e.message : "Couldn't close the book." });
    }
  }

  function keepWandering() {
    setRecap(null);
    setView(trail.length ? 'page' : 'home');
  }

  // "Save & close": keep the recap where the Saved view can find it, then
  // leave the way Start fresh does. The wander row already exists server-side;
  // the recap rides along in case the close's fire-and-forget persist failed.
  async function saveAndClose() {
    const done = recap && recap.synthesis ? recap : null;
    const wid = wanderIdRef.current;
    if (signedIn && wid != null && done) {
      try {
        await api.saveRecap(wid, done);
      } catch (e) {
        shrug('saving the recap', e); // the user asked to leave — leave anyway
      }
    }
    startFresh();
  }

  function removeRecap(id) {
    setWanderRecaps((rs) => rs.filter((x) => x.id !== id));
    api.unsaveRecap(id).catch((e) => shrug('unsave recap', e));
  }

  function startFresh() {
    reqId.current++;
    // Walking out finishes the wander server-side too — left open, the next
    // visit's "Still open — you left off at ___" would offer back the very
    // wander the reader just walked away from. The recap flow has already
    // closed it with the recap attached; closing again here would wipe that,
    // hence the marker.
    if (signedIn) {
      const wid = wanderIdRef.current;
      const pending = wanderPromiseRef.current;
      if (wid != null && wanderClosedRef.current !== wid) {
        api.closeWander(wid, null).catch((e) => shrug('leaving the wander', e));
      } else if (wid == null && pending) {
        // The very first page's create is still in flight — close the wander
        // as soon as it exists, or it would linger open with no way back.
        pending.then((id) => {
          if (id != null && id !== wanderIdRef.current && wanderClosedRef.current !== id) {
            api.closeWander(id, null).catch((e) => shrug('leaving the wander', e));
          }
        });
      }
    }
    visitedRef.current = [];
    setRecap(null);
    setTrail([]);
    setError(null);
    clearPageExtras();
    setView('home');
    wanderIdRef.current = null;
    wanderPromiseRef.current = null;
    serverIdsRef.current = new Map();
    shuffleDoors(); // fresh hand of doors for the new wander
    if (topicalSeedsRef.current.length) shuffleTopicalDoors(); // the interest third too
  }

  function toggleSave() {
    if (!current) return;
    const already = saved.find((p) => p.title === current.title);
    setSaved((s) =>
      already ? s.filter((p) => p.title !== current.title) : [{ ...current }, ...s]
    );
    if (!signedIn) return;
    if (already) {
      const sid = already.serverId != null ? already.serverId : already.id;
      if (sid != null) api.removeSave(sid).catch((e) => shrug('unsave', e));
      return;
    }
    const title = current.title;
    resolveServerId(current.nodeId)
      .then((id) => {
        if (id == null) return null;
        setSaved((s) => s.map((p) => (p.title === title ? { ...p, serverId: id } : p)));
        return api.addSave(id);
      })
      .catch((e) => shrug('save', e));
  }

  function submitAsk() {
    const q = ask.trim();
    if (!q) return;
    setAsk('');
    openPage(q, 'topic');
  }

  // ── the return hook ────────────────────────────────────────
  // Pick a wander back up exactly where it was left — tree, map and all.
  async function resumeWander(id) {
    const myReq = ++reqId.current;
    setLoading(true);
    setError(null);
    clearPageExtras();
    setResumeHint(null);
    setView('page');
    try {
      const r = await api.getWander(id);
      if (myReq !== reqId.current) return;
      const pages = r.pages || [];
      if (!pages.length) {
        setView('home');
        return;
      }
      const nodes = pages.map((p) => ({
        nodeId: p.clientNodeId != null ? p.clientNodeId : p.id,
        parentId: p.parentClientNodeId != null ? p.parentClientNodeId : null,
        serverId: p.id,
        kind: p.kind,
        title: p.title,
        blurb: p.blurb,
        more: p.more || [],
        qa: p.qa || [],
        buttons: p.buttons || [],
      }));
      idRef.current = nodes.reduce((m, n) => Math.max(m, n.nodeId || 0), idRef.current);
      // Every page of the reopened wander was walked — remember them, then
      // let each page shed its doors to places the reader has since been.
      markWalked(nodes.map((n) => n.title));
      for (const n of nodes) n.buttons = n.buttons.filter((b) => b && b.label && notWalked(b));
      visitedRef.current = nodes;
      wanderIdRef.current = r.id != null ? r.id : id;
      wanderPromiseRef.current = null;
      serverIdsRef.current = new Map();
      const byId = new Map(nodes.map((n) => [n.nodeId, n]));
      const path = [];
      let cur = nodes[nodes.length - 1];
      while (cur) {
        path.unshift(cur);
        cur = cur.parentId != null ? byId.get(cur.parentId) : null;
      }
      setTrail(path);
    } catch (e) {
      if (myReq !== reqId.current) return;
      shrug('reopening the wander', e);
      setView('home');
    } finally {
      if (myReq === reqId.current) setLoading(false);
    }
  }

  function dismissResume() {
    setResumeHint(null);
  }

  // An email door: /d/:token lands here as /?door=:token. Exchange the token
  // for the door and walk through it. A stale token just leaves you at home.
  async function openDoorToken(token) {
    const myReq = ++reqId.current;
    setLoading(true);
    setError(null);
    setView('page');
    try {
      window.history.replaceState({}, '', window.location.pathname);
    } catch {
      /* the token is single-use anyway */
    }
    try {
      const d = await api.getDoor(token);
      if (myReq !== reqId.current) return;
      if (!d || !d.label) {
        setLoading(false);
        setView('home');
        return;
      }
      openPage(d.label, d.type || 'topic', true);
    } catch (e) {
      if (myReq !== reqId.current) return;
      shrug('door link', e);
      setLoading(false);
      setView('home');
    }
  }

  // A shared link: /s/:token lands here as /?share=:token. The snapshot is
  // shown exactly as it was frozen — no refetch, no persistence (like a
  // saved page). Wandering onward from it works signed in or out.
  async function openShareToken(token) {
    const myReq = ++reqId.current;
    setLoading(true);
    setError(null);
    setView('page');
    try {
      window.history.replaceState({}, '', window.location.pathname);
    } catch {
      /* the link still works without cleaning the URL */
    }
    try {
      const p = await api.getShare(token);
      if (myReq !== reqId.current) return;
      if (!p || !p.title) {
        setView('home');
        return;
      }
      markWalked([p.title]); // a shared page read is a page walked
      const page = {
        nodeId: ++idRef.current,
        parentId: null,
        kind: p.kind || 'topic',
        title: p.title,
        blurb: p.blurb || '',
        more: p.more || [],
        qa: p.qa || [],
        buttons: (p.buttons || []).filter((b) => b && b.label && notWalked(b)).slice(0, 5),
        terms: (p.terms || []).slice(0, 4),
      };
      visitedRef.current.push(page);
      setTrail([page]);
    } catch (e) {
      if (myReq !== reqId.current) return;
      shrug('shared page', e);
      setView('home');
    } finally {
      if (myReq === reqId.current) setLoading(false);
    }
  }

  async function sharePage() {
    if (!current || !signedIn || shareState === 'busy') return;
    setShareState('busy');
    try {
      const { title, blurb, kind, more = [], qa = [], buttons = [], terms = [] } = current;
      const r = await api.createShare({ title, blurb, kind, more, qa, buttons, terms });
      // Built from the address bar, not the server — a stale PUBLIC_URL on
      // the backend must never produce a link that points somewhere else.
      const url = `${window.location.origin}/s/${r.token}`;
      if (navigator.share) {
        try {
          await navigator.share({ title, url });
          setShareState('idle');
          return;
        } catch (e) {
          if (e && e.name === 'AbortError') {
            setShareState('idle'); // user closed the share sheet
            return;
          }
          // Share sheet unavailable after all — fall through to the clipboard.
        }
      }
      await navigator.clipboard.writeText(url);
      setShareState('copied');
      setTimeout(() => setShareState((s) => (s === 'copied' ? 'idle' : s)), 2000);
    } catch (e) {
      shrug('share', e);
      setShareState('idle');
    }
  }

  // Share a recap the way a page is shared: frozen as a snapshot, viewable
  // with no account and no quota. The doors that built the summary ride along
  // as buttons, and the thread as a question — everything stays walkable.
  async function shareRecap(r) {
    if (!signedIn || !r || !r.synthesis) return null;
    const path = r.path || [];
    const doors = path.slice(0, r.thread ? 4 : 5).map((t) => ({ label: t, type: 'topic' }));
    if (r.thread) doors.push({ label: r.thread, type: 'question' });
    const title =
      path.length > 1 ? `${path[0]} › … › ${path[path.length - 1]}` : path[0] || 'A wander, closed';
    try {
      const res = await api.createShare({
        title,
        blurb: r.synthesis,
        kind: 'topic',
        more: [],
        qa: [],
        buttons: doors,
        terms: [],
      });
      const url = `${window.location.origin}/s/${res.token}`;
      if (navigator.share) {
        try {
          await navigator.share({ title, url });
          return 'shared';
        } catch (e) {
          if (e && e.name === 'AbortError') return null;
          // share sheet unavailable after all — fall through to the clipboard
        }
      }
      await navigator.clipboard.writeText(url);
      return 'copied';
    } catch (e) {
      shrug('share', e);
      return null;
    }
  }

  const isSaved = !!(current && saved.some((p) => p.title === current.title));

  return {
    // state
    view,
    setView,
    trail,
    current,
    seeds,
    topicalSeeds,
    saved,
    isSaved,
    wanderRecaps,
    loading,
    error,
    ask,
    setAsk,
    followQ,
    setFollowQ,
    moreLoading,
    activeLens,
    qaLoading,
    doorsLoading,
    doorsError,
    recap,
    resumeHint,
    pendingDoor,
    streamingBlurb,
    streamStatus,
    streamingMore,
    streamingQa,
    shareState,
    signedIn,
    walkedRev,
    walkedSync,
    // refs the views read directly
    scrollRef,
    visitedRef,
    // actions
    dealShelf,
    shuffleDoors,
    shuffleTopicalDoors,
    shufflePageDoors,
    refreshTopicalSeeds,
    openPage,
    goToCrumb,
    openSaved,
    jumpToNode,
    tellMore,
    askFollowUp,
    closeWander,
    keepWandering,
    startFresh,
    saveAndClose,
    removeRecap,
    shareRecap,
    toggleSave,
    sharePage,
    submitAsk,
    setRecap,
    resumeWander,
    dismissResume,
  };
}
