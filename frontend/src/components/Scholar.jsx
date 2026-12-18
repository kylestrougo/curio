import { useEffect, useRef, useState } from 'react';

// ─────────────────────────────────────────────────────────────────────────
// The Scholar — Curio's mascot. A small bespectacled fellow in engraving
// linework, book in hand, who reacts to what you're reading.
//
// The puppet principle: generated frames carry only *expression*; all
// *motion* is CSS. And the intelligence is a director, not an actor — the
// LLM picks a mood per page from a closed menu (one field riding the page
// call, validated server-side), so the worst possible output is a boring
// choice, never a wrong fact. Everything at runtime here is deterministic:
// no network, no model, works in the static demo.
//
// Frames are engraved cameo medallions (public/mascot/*.png, circular
// alpha): the generator drew him as portrait miniatures, and a Victorian
// cameo beside the plates suits the house better than a cutout ever would.
// ─────────────────────────────────────────────────────────────────────────

// What the director may pick (mirrors prompts.MOODS server-side).
const MOODS = ['curious', 'awed', 'amused', 'eerie', 'puzzled', 'triumphant'];

// The movement menu (mirrors prompts.MOVES). The director may pick one
// directly; MOOD_PLAY is the fallback when he only picked a mood (or for
// pages from before moves existed).
const MOVES = ['settle', 'peer', 'hop', 'shiver', 'bounce', 'nod'];
const MOOD_PLAY = {
  curious: 'settle',
  awed: 'peer',
  amused: 'bounce',
  eerie: 'shiver',
  puzzled: 'peer',
  triumphant: 'hop',
};

// Event reactions are deliberately not LLM-addressable — the event itself
// is the signal (a right answer needs no taste to celebrate).
const EVENT_FRAME = { right: 'delighted', wrong: 'wince', streak: 'delighted', sleep: 'drowsy' };
const EVENT_PLAY = { right: 'hop', wrong: 'settle', streak: 'hop', sleep: 'nod-off' };

// Old pages and legacy cache rows have no mood; the realm stands in.
const REALM_MOOD = {
  universe: 'awed',
  nature: 'curious',
  technology: 'puzzled',
  mind: 'puzzled',
  history: 'eerie',
  society: 'amused',
  arts: 'amused',
  lifestyle: 'amused',
};

export function mascotOn() {
  try {
    return localStorage.getItem('curio:mascot') !== '0';
  } catch {
    return true;
  }
}

export function setMascotOn(on) {
  try {
    localStorage.setItem('curio:mascot', on ? '1' : '0');
  } catch {
    /* private mode: the toggle just doesn't stick */
  }
}

function frameUrl(frame) {
  return `${import.meta.env.BASE_URL}mascot/${frame}.png`;
}

const reducedMotion = () =>
  typeof window !== 'undefined' &&
  window.matchMedia &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// Whether the frame artwork is actually deployed — probed once per session.
// Until it loads (or if it's missing), the Scholar renders nothing at all:
// no reserved space, no empty perch nudging titles around.
let framesState = null; // null unknown, then true | false
const framesWaiters = [];
function probeFrames(onKnown) {
  if (framesState !== null) return onKnown(framesState);
  framesWaiters.push(onKnown);
  if (framesWaiters.length > 1) return undefined;
  const img = new Image();
  img.onload = () => {
    framesState = true;
    framesWaiters.splice(0).forEach((cb) => cb(true));
  };
  img.onerror = () => {
    framesState = false;
    framesWaiters.splice(0).forEach((cb) => cb(false));
  };
  img.src = frameUrl('curious');
  return undefined;
}

// To replay a reaction (e.g. a new quiz answer), remount with a changed
// `key` — the entrance animation runs once per mount by design.
// `still` skips the entrance (a door revisited on back-nav shouldn't make
// him perform again) but keeps the idle breathing.
export default function Scholar({ mood, move, realm, event, size = 56, still = false }) {
  // Captured at mount: whether the entrance plays is decided when he steps
  // on stage, not re-litigated by later re-renders mid-performance. A new
  // door remounts him (callers key by page), so this re-captures then.
  const [stillLocked] = useState(still);
  const [haveFrames, setHaveFrames] = useState(framesState);
  useEffect(() => {
    if (framesState === null) probeFrames(setHaveFrames);
  }, []);
  const resolved =
    (event && EVENT_FRAME[event]) ||
    (MOODS.includes(mood) ? mood : REALM_MOOD[realm] || 'curious');
  const play =
    (event && EVENT_PLAY[event]) ||
    (MOVES.includes(move) ? move : MOOD_PLAY[resolved] || 'settle');

  // The blink: only from 'curious' (the one pose the blink frame shares),
  // a brief mask swap on a jittered timer so idling reads as alive, never
  // metronomic. Other moods hold their expression — a crossfade between
  // independently drawn poses would read as a glitch, not a blink.
  const [blinking, setBlinking] = useState(false);
  const timers = useRef([]);
  useEffect(() => {
    if (resolved !== 'curious' || event || reducedMotion()) return undefined;
    let live = true;
    const schedule = () => {
      const t = setTimeout(() => {
        if (!live) return;
        setBlinking(true);
        const t2 = setTimeout(() => {
          if (!live) return;
          setBlinking(false);
          schedule();
        }, 160);
        timers.current.push(t2);
      }, 4000 + Math.random() * 3000);
      timers.current.push(t);
    };
    schedule();
    return () => {
      live = false;
      timers.current.forEach(clearTimeout);
      timers.current = [];
    };
  }, [resolved, event]);

  if (!mascotOn() || haveFrames !== true) return null;

  const frame = blinking ? 'blink' : resolved;
  const src = frameUrl(frame);
  const cls = 'scholar' + (reducedMotion() ? '' : stillLocked ? ' sch-still' : ` sch-${play}`);
  return (
    <img
      className={cls}
      src={src}
      alt=""
      aria-hidden="true"
      data-mood={resolved}
      data-move={play}
      data-event={event || undefined}
      style={{ width: size, height: size }}
    />
  );
}
