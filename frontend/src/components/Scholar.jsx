import { useEffect, useRef, useState } from 'react';

// ─────────────────────────────────────────────────────────────────────────
// The Scholar — Curio's mascot. A little egg-headed fellow with enormous
// spectacles, wild side tufts, a pencil behind his ear and his nose buried
// in a big green book. Hand-built SVG, rendered inline: no image files,
// no probe, works everywhere the bundle does (demo included).
//
// The puppet principle: this file carries *expression* (per-mood faces:
// pupils, brows, lids, the odd prop), CSS carries all *motion* (the sch-*
// classes in curio.css). Motion is restricted by a firm user rule to page
// turns, hands, head, and eyes — the move class on the svg root selects a
// recurring HEAD gesture; the body itself never rotates, scales, or
// slides. The intelligence is a director, not an actor — the LLM picks a
// mood and a move per page from closed menus (fields riding the page
// call, validated server-side), so the worst possible output is a boring
// choice, never a wrong fact. Runtime is deterministic: no network, no
// model.
//
// Master design: frontend/design/scholar-reference.html (user-approved).
// Geometry below is copied from it verbatim; change the reference first.
// ─────────────────────────────────────────────────────────────────────────

// What the director may pick (mirrors prompts.MOODS server-side).
const MOODS = ['curious', 'awed', 'amused', 'eerie', 'puzzled', 'triumphant'];

// The movement menu (mirrors prompts.MOVES). The director may pick one
// directly; MOOD_PLAY is the fallback when he only picked a mood (or for
// pages from before moves existed).
const MOVES = ['settle', 'peer', 'shiver', 'bounce', 'nod'];
const MOOD_PLAY = {
  curious: 'settle',
  awed: 'peer',
  amused: 'bounce',
  eerie: 'shiver',
  puzzled: 'peer',
  triumphant: 'bounce',
};

// Event reactions are deliberately not LLM-addressable — the event itself
// is the signal (a right answer needs no taste to celebrate).
const EVENT_FACE = { right: 'triumphant', wrong: 'puzzled', streak: 'triumphant', sleep: 'drowsy' };
const EVENT_PLAY = { right: 'bounce', wrong: 'settle', streak: 'bounce', sleep: 'nod-off' };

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

const reducedMotion = () =>
  typeof window !== 'undefined' &&
  window.matchMedia &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches;

// The approved palette (scholar-reference.html). Literals on purpose: he
// wears the same ink in both themes, like a printed figure would.
const INK = '#26211A';
const CREAM = '#F5EEDD';
const PAGE = '#F7F2E4';
// The book wears the house brass — Curio's own yellow, theme-aware.
const BOOK = 'var(--brass, #A9781F)';
const PENCIL = '#E8A33D';

// Per-mood faces. `pupils` are [x, y, r] pairs placed by transform so a
// mood change mid-mount makes the eyes *travel* instead of teleport;
// moods without pupils close the eyes with `lids` instead.
const FACES = {
  curious: {
    brows: 'M60 27 q12 -7 26 -3 M114 24 q14 -4 26 3',
    pupils: [
      [84, 73, 7.5],
      [116, 73, 7.5],
    ],
  },
  awed: {
    // Exaggerated on purpose: at perch size (≈60-90px) a subtle face reads
    // as curious. Brows thrown high, pupils huge, three startle rays.
    brows: 'M56 19 q13 -11 28 -6 M110 13 q15 -6 28 5',
    pupils: [
      [67, 49, 10.5],
      [121, 47, 10.5],
    ],
    ticks: 'M140 2 l6 11 M157 3 l1 12 M171 9 l-5 10',
  },
  amused: {
    brows: 'M60 29 q12 -8 26 -4 M114 25 q14 -4 26 4',
    lids: 'M59 62 q15 13 30 0 M111 62 q15 13 30 0',
  },
  eerie: {
    // One brow up, one clamped down; pupils shrunk to wary points, both
    // glancing the same way; the whisper grown into a visible cold wisp.
    brows: 'M58 17 q13 -9 27 -4 M116 30 q13 -1 24 5',
    pupils: [
      [59, 65, 4.5],
      [111, 65, 4.5],
    ],
    // Top-left, like drowsy's Zs — the right side is solid tuft ink, where
    // an ink-coloured wisp simply vanishes (the old tiny whisper's fate).
    whisper: 'M20 8 q8 6 0 14 q-8 8 0 14',
  },
  puzzled: {
    // The question mark floats where drowsy hangs his Zs — the one prop
    // that reads instantly at 50px, where split pupils alone don't.
    brows: 'M58 17 q13 -10 27 -5 M116 30 q13 -2 24 4',
    pupils: [
      [84, 47, 7],
      [136, 51, 7],
    ],
    qmark: 'M14 16 q0 -12 13 -12 q13 0 13 11 q0 8 -9 11 l-2 7 M27 40 l0 2',
    oneHand: true,
    pageGrip: [130, 88],
  },
  triumphant: {
    brows: 'M58 21 q13 -9 27 -5 M112 16 q14 -5 27 5',
    pupils: [
      [78, 48, 8],
      [124, 46, 8],
    ],
    oneHand: true,
    eureka: true,
  },
  drowsy: {
    brows: 'M62 33 q12 -6 24 -2 M116 31 q12 -2 24 4',
    lids: 'M59 66 q15 -9 30 0 M111 66 q15 -9 30 0',
    zs: 'M30 30 h11 l-11 11 h11 M20 12 h8 l-8 8 h8',
  },
};
const BLINK_LIDS = 'M61 62 q13 5 26 0 M113 62 q13 5 26 0';

// To replay a reaction (e.g. a new quiz answer), remount with a changed
// `key`. `still` suppresses the move's head gesture (a door revisited on
// back-nav shouldn't make him perform again) but keeps the calm sway,
// blinks, and page turns.
export default function Scholar({ mood, move, realm, event, size = 56, still = false }) {
  // Captured at mount: whether he performs is decided when he steps on
  // stage, not re-litigated by later re-renders mid-performance. A new
  // door remounts him (callers key by page), so this re-captures then.
  const [stillLocked] = useState(still);
  const resolved =
    (event && EVENT_FACE[event]) ||
    (MOODS.includes(mood) ? mood : REALM_MOOD[realm] || 'curious');
  const play =
    (event && EVENT_PLAY[event]) ||
    (MOVES.includes(move) ? move : MOOD_PLAY[resolved] || 'settle');
  const face = FACES[resolved];

  // The blink: a 160ms lid swap on a jittered timer, from any open-eyed
  // mood — same glasses, same brows, only the eyes shut. Closed-eyed moods
  // (amused, drowsy) hold their expression instead.
  const [blinking, setBlinking] = useState(false);
  const timers = useRef([]);
  useEffect(() => {
    if (!face.pupils || event || reducedMotion()) return undefined;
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
      }, 2200 + Math.random() * 2200);
      timers.current.push(t);
    };
    schedule();
    return () => {
      live = false;
      timers.current.forEach(clearTimeout);
      timers.current = [];
      setBlinking(false);
    };
  }, [resolved, event, face.pupils]);

  if (!mascotOn()) return null;

  const eyesShut = blinking || !face.pupils;
  const lids = blinking ? BLINK_LIDS : face.lids;
  const cls = 'scholar' + (reducedMotion() ? '' : stillLocked ? ' sch-still' : ` sch-${play}`);
  return (
    <svg
      className={cls}
      viewBox="0 0 200 192"
      width={size}
      height={size}
      aria-hidden="true"
      data-mood={resolved}
      data-move={play}
      data-event={event || undefined}
    >
      {/* ── body: stick legs, chunky outward sneakers, black torso ── */}
      <path d="M90 144 l-2 16 M110 144 l2 16" stroke={INK} strokeWidth="9" strokeLinecap="round" />
      <path d="M92 168 l0 -12 q0 -6 -10 -7 q-28 -4 -40 4 q-11 6 -10 15 z" fill={INK} />
      <rect x="29" y="166" width="63" height="10" rx="5" fill="#FFFFFF" stroke={INK} strokeWidth="2.5" />
      <path d="M72 153 l7 5 M62 155 l7 5" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M108 168 l0 -12 q0 -6 10 -7 q28 -4 40 4 q11 6 10 15 z" fill={INK} />
      <rect x="108" y="166" width="63" height="10" rx="5" fill="#FFFFFF" stroke={INK} strokeWidth="2.5" />
      <path d="M128 153 l-7 5 M138 155 l-7 5" stroke="#FFFFFF" strokeWidth="2.4" strokeLinecap="round" />
      <path d="M82 112 q18 10 36 0 l-3 36 q-15 5 -30 0 z" fill={INK} />

      {/* ── head: dome, wild tufts, pencil behind the ear, big lenses.
             Grouped so it sways gently on his neck (sch-head in CSS). ── */}
      <g className="sch-head">
      <circle cx="100" cy="64" r="54" fill={CREAM} stroke={INK} strokeWidth="4" />
      <path
        d="M50 42 q-14 -10 -22 2 q8 0 8 7 q-10 0 -8 10 q7 -3 9 3 q-9 5 -3 13 q6 -5 9 1 q-7 7 1 13 q5 -6 9 -1 l4 -8 q-8 -14 -7 -40 z"
        fill={INK}
      />
      <path
        d="M150 42 q14 -10 22 2 q-8 0 -8 7 q10 0 8 10 q-7 -3 -9 3 q9 5 3 13 q-6 -5 -9 1 q7 7 -1 13 q-5 -6 -9 -1 l-4 -8 q8 -14 7 -40 z"
        fill={INK}
      />
      <g transform="rotate(-42 152 36)">
        <rect x="146" y="30" width="30" height="8" rx="3" fill={PENCIL} stroke={INK} strokeWidth="2.5" />
        <path d="M176 30 l9 4 l-9 4 z" fill={CREAM} stroke={INK} strokeWidth="2" />
        <path d="M181.5 32.5 l3.5 1.5 l-3.5 1.5 z" fill={INK} />
      </g>
      <path d={face.brows} stroke={INK} strokeWidth="3.5" fill="none" strokeLinecap="round" />
      <circle cx="74" cy="60" r="26" fill="#FFFFFF" stroke={INK} strokeWidth="5" />
      <circle cx="126" cy="60" r="26" fill="#FFFFFF" stroke={INK} strokeWidth="5" />
      <path d="M98 56 q2 -3 4 0" stroke={INK} strokeWidth="4" fill="none" />

      {/* ── eyes: travelling pupils (scanning the page while curious),
             or lids when shut ── */}
      {!eyesShut && (
        <g className={resolved === 'curious' ? 'sch-read' : 'sch-dart'}>
          {face.pupils.map(([x, y, r], i) => (
            <circle
              key={i}
              cx="0"
              cy="0"
              r="1"
              fill={INK}
              style={{
                transform: `translate(${x}px, ${y}px) scale(${r})`,
                transition: 'transform .4s ease',
              }}
            />
          ))}
        </g>
      )}
      {eyesShut && (
        <path d={lids} stroke={INK} strokeWidth="5" fill="none" strokeLinecap="round" />
      )}

      {/* ── mood props drawn on the head layer ── */}
      {face.ticks && !blinking && (
        <path d={face.ticks} stroke={INK} strokeWidth="4" strokeLinecap="round" />
      )}
      {face.whisper && !blinking && (
        <path d={face.whisper} stroke={INK} strokeWidth="3.5" fill="none" strokeLinecap="round" opacity=".7" />
      )}
      {face.qmark && !blinking && (
        <path
          d={face.qmark}
          stroke={INK}
          strokeWidth="4"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
      {face.zs && (
        <path
          d={face.zs}
          stroke={INK}
          strokeWidth="3.5"
          fill="none"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      )}
      </g>

      {/* ── the big green book, held up into his face. The page fan gets
             its own group so it can riffle — a page flipped now and then
             (sch-pages in CSS). ── */}
      <g className="sch-pages">
        <path d="M100 100 Q70 76 46 83 L46 93 Q72 88 100 112 Z" fill={PAGE} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
        <path d="M100 100 Q130 76 154 83 L154 93 Q128 88 100 112 Z" fill={PAGE} stroke={INK} strokeWidth="3" strokeLinejoin="round" />
        <path d="M98 102 Q70 82 49 87 M102 102 Q130 82 151 87" stroke={INK} strokeWidth="1.6" fill="none" opacity=".45" />
      </g>
      <path d="M100 112 Q72 88 46 93 L46 132 Q74 127 100 146 Z" fill={BOOK} stroke={INK} strokeWidth="3.5" strokeLinejoin="round" />
      <path d="M100 112 Q128 88 154 93 L154 132 Q126 127 100 146 Z" fill={BOOK} stroke={INK} strokeWidth="3.5" strokeLinejoin="round" />
      <path d="M46 93 q-7 -5 -5 -11 q5 4 7 2 z" fill={BOOK} stroke={INK} strokeWidth="2.5" strokeLinejoin="round" />
      <path d="M154 93 q7 -5 5 -11 q-5 4 -7 2 z" fill={BOOK} stroke={INK} strokeWidth="2.5" strokeLinejoin="round" />
      <path d="M100 112 L100 146" stroke={INK} strokeWidth="3" />
      <circle cx="48" cy="107" r="9" fill={CREAM} stroke={INK} strokeWidth="3" />
      {/* The right hand ducks away whenever the page fan riffles — it's
          the one doing the turning (sch-turnhand syncs with sch-flip). */}
      {!face.oneHand && (
        <circle className="sch-turnhand" cx="152" cy="107" r="9" fill={CREAM} stroke={INK} strokeWidth="3" />
      )}

      {/* ── free-hand poses ── */}
      {face.pageGrip && (
        <circle cx={face.pageGrip[0]} cy={face.pageGrip[1]} r="9" fill={CREAM} stroke={INK} strokeWidth="3" />
      )}
      {face.eureka && (
        <>
          <path d="M130 118 q26 -4 28 -36" stroke={INK} strokeWidth="8" strokeLinecap="round" fill="none" />
          <circle cx="158" cy="82" r="9" fill={CREAM} stroke={INK} strokeWidth="3" />
          <rect x="156" y="65" width="5" height="12" rx="2.5" fill={CREAM} stroke={INK} strokeWidth="2.5" />
          <path d="M150 50 l4 10 M164 48 l0 11 M176 54 l-5 9" stroke={INK} strokeWidth="4" strokeLinecap="round" />
        </>
      )}
    </svg>
  );
}
