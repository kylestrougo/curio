import { useEffect, useRef, useState } from 'react';
import { TOUR_STEPS } from './tourSteps.js';
import { replayTour, setTourRequested } from './demoMode.js';

// ─────────────────────────────────────────────────────────────
// The tour engine: a spotlight, a callout card, and a script that drives
// the real app between scenes. Hand-rolled (~no dependency) so the overlay
// wears Curio's own theme variables.
//
// Resilience over choreography: a scene whose target never shows up is
// skipped, not fatal — the tour degrades, it never hangs.
// ─────────────────────────────────────────────────────────────

const REPO_URL = 'https://github.com/kylestrougo/curio';
const PAD = 6; // spotlight breathing room around the target
const CARD_W = 340;

function $all(sel) {
  return [...document.querySelectorAll(sel)];
}

function find(sel, text, pick) {
  let els = $all(sel);
  if (text) {
    const t = text.toLowerCase();
    els = els.filter((el) => (el.textContent || '').toLowerCase().includes(t));
  }
  if (!els.length) return null;
  return pick === 'last' ? els[els.length - 1] : els[0];
}

function waitFor(sel, { text, pick, timeout = 8000 } = {}) {
  return new Promise((resolve, reject) => {
    const t0 = Date.now();
    const tick = () => {
      const el = find(sel, text, pick);
      if (el) return resolve(el);
      if (Date.now() - t0 > timeout) return reject(new Error(`tour: ${sel} never appeared`));
      setTimeout(tick, 120);
    };
    tick();
  });
}

function waitUntil(fn, timeout = 8000) {
  return new Promise((resolve, reject) => {
    const t0 = Date.now();
    const tick = () => {
      if (fn()) return resolve();
      if (Date.now() - t0 > timeout) return reject(new Error('tour: condition never held'));
      setTimeout(tick, 120);
    };
    tick();
  });
}

const pause = (ms) => new Promise((r) => setTimeout(r, ms));

async function click(sel, text) {
  const el = await waitFor(sel, { text });
  el.click();
  return el;
}

// Controlled React inputs ignore el.value writes; go through the native
// setter and let the synthetic event system pick up the change.
async function setInput(sel, value) {
  const el = await waitFor(sel);
  const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement : window.HTMLInputElement;
  Object.getOwnPropertyDescriptor(proto.prototype, 'value').set.call(el, value);
  el.dispatchEvent(new Event('input', { bubbles: true }));
  return el;
}

// **bold** → <b>, nothing else — the callouts are short on purpose.
function Prose({ text }) {
  const parts = text.split('**');
  return <>{parts.map((p, i) => (i % 2 ? <b key={i}>{p}</b> : p))}</>;
}

export default function Tour({ w, onDone }) {
  const wRef = useRef(w);
  wRef.current = w;

  const [idx, setIdx] = useState(0);
  const [phase, setPhase] = useState('busy'); // busy (scene change) | show
  const [rect, setRect] = useState(null);
  const targetRef = useRef(null);
  const runSeq = useRef(0); // stale async runs must not steer the tour

  const step = TOUR_STEPS[idx];

  function finish() {
    runSeq.current++;
    setTourRequested(false);
    onDone();
  }

  // Run a scene: drive the app, then land the spotlight.
  useEffect(() => {
    let live = true;
    const seq = ++runSeq.current;
    const ctx = { w: () => wRef.current, click, setInput, waitFor, waitUntil, pause };
    (async () => {
      setPhase('busy');
      setRect(null);
      targetRef.current = null;
      try {
        if (step.before) await step.before(ctx);
      } catch {
        /* a broken action still gets its callout — or the skip below */
      }
      if (!live || seq !== runSeq.current) return;
      if (!step.target) {
        setPhase('show');
        return;
      }
      try {
        const el = await waitFor(step.target.sel, { ...step.target, timeout: step.target.timeout || 8000 });
        if (!live || seq !== runSeq.current) return;
        el.scrollIntoView({ block: 'center', behavior: 'smooth' });
        await pause(350);
        if (!live || seq !== runSeq.current) return;
        targetRef.current = el;
        setRect(el.getBoundingClientRect());
        setPhase('show');
      } catch {
        // Target never appeared — skip the scene rather than strand the tour.
        if (!live || seq !== runSeq.current) return;
        if (idx + 1 < TOUR_STEPS.length) setIdx(idx + 1);
        else finish();
      }
    })();
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idx]);

  // Keep the spotlight glued to its target through scrolls and resizes.
  useEffect(() => {
    if (phase !== 'show' || !targetRef.current) return;
    const sync = () => {
      const el = targetRef.current;
      if (!el || !el.isConnected) return;
      const r = el.getBoundingClientRect();
      setRect((old) =>
        old && Math.abs(old.top - r.top) < 1 && Math.abs(old.left - r.left) < 1 && Math.abs(old.height - r.height) < 1
          ? old
          : r
      );
    };
    const iv = setInterval(sync, 150);
    window.addEventListener('resize', sync);
    document.addEventListener('scroll', sync, true);
    return () => {
      clearInterval(iv);
      window.removeEventListener('resize', sync);
      document.removeEventListener('scroll', sync, true);
    };
  }, [phase, idx]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') finish();
      if (e.key === 'Enter' || e.key === 'ArrowRight') next();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idx, phase]);

  function next() {
    if (phase !== 'show') return;
    if (idx + 1 < TOUR_STEPS.length) {
      // Go busy in the same commit as the index change — phase otherwise
      // lags a frame behind, and the still-mounted card flashes the next
      // scene's words over the old spotlight.
      setPhase('busy');
      setRect(null);
      setIdx(idx + 1);
    } else {
      finish();
    }
  }

  const last = idx === TOUR_STEPS.length - 1;
  const vw = window.innerWidth;
  const vh = window.innerHeight;

  // Callout placement: under the spotlight when there's room, above it when
  // not, pinned over the target's top edge when the target is taller than
  // either margin (the home grid), centered when there's no target at all.
  let cardStyle;
  if (!rect) {
    cardStyle = { left: '50%', top: '50%', transform: 'translate(-50%, -50%)' };
  } else {
    const width = Math.min(CARD_W, vw - 24);
    const left = Math.max(12, Math.min(rect.left + rect.width / 2 - width / 2, vw - width - 12));
    if (vh - rect.bottom > 230) cardStyle = { left, top: rect.bottom + PAD + 14, width };
    else if (rect.top > 230) cardStyle = { left, bottom: vh - rect.top + PAD + 14, width };
    else cardStyle = { left, top: 12, width };
  }

  return (
    <div className="tour">
      {/* One blocker: readers watch the tour drive; the card is the only thing to touch. */}
      <div className="tour-blocker" />
      {phase === 'show' && rect && (
        <div
          className="tour-spot"
          style={{
            left: rect.left - PAD,
            top: rect.top - PAD,
            width: rect.width + PAD * 2,
            height: rect.height + PAD * 2,
          }}
        />
      )}
      {phase === 'show' && !rect && <div className="tour-dim" />}
      {phase === 'busy' ? (
        <div className="tour-busy">
          <span className="tour-busy-dot" />
          <span className="tour-busy-dot" />
          <span className="tour-busy-dot" />
        </div>
      ) : (
        <div className="tour-card" style={cardStyle}>
          <p className="tour-eyebrow">{step.eyebrow}</p>
          <p className="tour-text">
            <Prose text={step.text} />
          </p>
          {last ? (
            <div className="tour-row">
              <button className="btn tour-next" onClick={finish}>
                Explore freely
              </button>
              <button className="btn ghost" onClick={replayTour}>
                Replay tour
              </button>
              <a className="tour-skip" href={REPO_URL} target="_blank" rel="noreferrer">
                Source on GitHub
              </a>
            </div>
          ) : (
            <div className="tour-row">
              <button className="btn tour-next" onClick={next}>
                Next
              </button>
              <button className="tour-skip" onClick={finish}>
                Skip tour
              </button>
            </div>
          )}
          <div className="tour-dots">
            {TOUR_STEPS.map((s, i) => (
              <span key={s.id} className={'tour-dot' + (i === idx ? ' on' : i < idx ? ' done' : '')} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
