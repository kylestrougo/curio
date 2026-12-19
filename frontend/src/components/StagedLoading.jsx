import { useEffect, useMemo, useState } from 'react';
import Loading from './Loading.jsx';
import WaitCard from './WaitCard.jsx';
import Scholar from './Scholar.jsx';

// The wait for a page. The tapped door is known before any network happens,
// so it shows as a provisional title instead of a bare spinner. Captions stay
// neutral on purpose — no talk of models or infrastructure while someone is
// just trying to read. The server sends only attempt numbers; the words that
// stand in for them are chosen here.
//
// The caption trickles: a new line every 2 seconds, openers first, then the
// mid-wait lines for as long as the door takes.
const CAPTION_MS = 2000;
const OPENERS = [
  'Unlocking this door…',
  'Finding the right key…',
  'Opening this one up…',
  'Turning the key now…',
  'Getting your page ready…',
  'Putting the words together…',
];
const MID_WAIT = [
  'This door sticks a little…',
  'Almost through the door…',
  'Still working on it…',
  'Just a few more seconds…',
  'Nearly ready…',
  'Taking a little longer than usual…',
];

function shuffled(list) {
  const a = [...list];
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// A retry line interrupts the trickle for this long, then the trickle
// resumes. Without the handback, one early retry would freeze the caption
// for the rest of the wait.
const FLASH_MS = 2500;

// Honest wait news, in the house voice. Retries cut in over the trickle, but
// stay few in kind — a long chain must never read as a countdown of failures.
function statusLine(status) {
  if (!status) return null;
  if (status.fallback) return 'Worth the wait, promise…';
  if (status.attempt >= 3) return "The lock's being stubborn — one sec…";
  return 'Trying another key…';
}

export default function StagedLoading({ door, status, trailPages }) {
  const reqSeq = door && door.reqSeq;
  const [tick, setTick] = useState(0);

  // One shuffled runthrough per door: openers first, then the mid-wait lines.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const lines = useMemo(() => [...shuffled(OPENERS), ...shuffled(MID_WAIT)], [reqSeq]);

  useEffect(() => {
    setTick(0);
    const t = setInterval(() => setTick((n) => n + 1), CAPTION_MS);
    return () => clearInterval(t);
    // reqSeq, not label: surprise doors have no label, and two surprises in a
    // row still deserve a fresh trickle.
  }, [reqSeq]);

  // Each retry status flashes its line once, then hands back to the trickle.
  const [flash, setFlash] = useState(null);
  useEffect(() => {
    const line = statusLine(status);
    if (!line) {
      setFlash(null);
      return;
    }
    setFlash(line);
    const t = setTimeout(() => setFlash(null), FLASH_MS);
    return () => clearTimeout(t);
  }, [status]);

  const title = door && door.surprise ? 'Somewhere unexpected…' : door && door.label;
  // Past the runthrough, keep circling the mid-wait lines so a slow door
  // never freezes mid-sentence.
  const idx =
    tick < lines.length
      ? tick
      : OPENERS.length + ((tick - OPENERS.length) % MID_WAIT.length);
  const caption = flash || lines[idx];

  return (
    <div className="page-skeleton">
      {/* The same title-row and Scholar seat the landed page uses, so
          his size and spot never change across the door's phases. He
          waits with you — curious, blinking, nothing more. */}
      <div className="title-row">
        {title && <h2 className="ghost-title">{title}</h2>}
        <span className="title-scholar">
          <Scholar size={84} mood="curious" still />
        </span>
      </div>
      <div className="ghost-line" />
      <div className="ghost-line short" />
      <Loading style={{ marginTop: 18 }}>
        <span className="cap" key={caption}>
          {caption}
        </span>
      </Loading>
      <WaitCard key={reqSeq} pages={trailPages} />
    </div>
  );
}
