import { useEffect, useRef, useState } from 'react';
import * as api from '../api.js';
import Scholar from '../components/Scholar.jsx';

// ─────────────────────────────────────────────────────────────
// The daily quiz. Five multiple-choice questions: up to two recalled from
// pages you actually wandered, the rest fresh — one true answer hiding
// among three invented lies (the lies are where the model gets to be
// creative; a wrong option is *supposed* to be false). Tap to answer,
// Curio reacts, every miss becomes a door, and the end card deals a
// Wordle-style share strip.
//
// There is no "deal" button: the server pre-deals each day's deck overnight
// (deal-quizzes cron, on the user's own clock), so opening the quiz lands
// straight on question one. If the deck isn't there — first-ever quiz, cron
// not installed — it deals itself on open. A tab left open across midnight
// re-peeks on wake and swaps in the new day's deck.
// ─────────────────────────────────────────────────────────────

const LEVELS = [
  { n: 1, name: 'Gentle' },
  { n: 2, name: 'Warm' },
  { n: 3, name: 'Challenging' },
  { n: 4, name: 'Tough' },
  { n: 5, name: 'Fiendish' },
];

const LEVEL_KEY = 'curio:quizLevel';

function storedLevel() {
  try {
    const n = parseInt(localStorage.getItem(LEVEL_KEY), 10);
    return n >= 1 && n <= 5 ? n : 2;
  } catch {
    return 2;
  }
}

function realmName(id) {
  return id ? id.charAt(0).toUpperCase() + id.slice(1) : null;
}

function levelName(n) {
  const l = LEVELS.find((l) => l.n === n);
  return l ? l.name : 'Warm';
}

// Curio's table talk. Canned, plentiful enough that repeats stay rare, and
// picked at random per answer — personality without spending a generation.
const RIGHT_LINES = [
  'Knew it, didn\u2019t you.',
  'The lies never stood a chance.',
  'Sharp. Very sharp.',
  'Filed away and retrieved on demand.',
  'A clean hit.',
  'Exactly so.',
  'You\u2019ve read about this, clearly.',
  'No hesitation. Lovely.',
  'That one\u2019s yours now.',
  'The decoys bow out.',
];
const STREAK_LINES = [
  'Three straight \u2014 the deck is getting nervous.',
  'On a roll. The lies are sweating.',
  'Someone\u2019s been wandering with their eyes open.',
];
const WRONG_LINES = [
  'A fine guess \u2014 the truth is stranger.',
  'That one fools a lot of people.',
  'Close. The real story is better, though.',
  'The tempting one got you.',
  'Worth missing \u2014 now it sticks.',
  'The myth wins this round. Not the war.',
  'Noted. It won\u2019t fool you twice.',
  'That\u2019s the one everyone picks.',
  'A door just quietly opened.',
  'Even the confident get this wrong.',
];

function pick(lines) {
  return lines[Math.floor(Math.random() * lines.length)];
}

function Dots({ questions, idx }) {
  return (
    <div className="quiz-dots" aria-hidden="true">
      {questions.map((q, i) => (
        <span
          key={q.qnum}
          className={
            'quiz-dot' +
            (i === idx ? ' now' : '') +
            (q.answered ? (q.correct ? ' hit' : ' miss') : '')
          }
        />
      ))}
    </div>
  );
}

function Streak({ n }) {
  if (!n || n < 2) return null;
  return <span className="quiz-streak">{n}-day streak</span>;
}

function shareText(deck, streak) {
  const right = deck.questions.filter((q) => q.correct).length;
  const strip = deck.questions
    .map((q) => (q.answered ? (q.correct ? '\u{1F7E9}' : '\u{1F7E5}') : '\u2B1C'))
    .join('');
  let text = `Curio Daily \u00B7 ${right}/${deck.questions.length}\n${strip}`;
  if (streak >= 2) text += `\n${streak}-day streak`;
  return text;
}

export default function Quiz({ w }) {
  const { openPage, goToCrumb } = w;
  // null = still peeking; {questions: null} = not dealt yet; else the deck.
  const [peek, setPeek] = useState(null);
  const [deck, setDeck] = useState(null);
  const [level, setLevel] = useState(storedLevel);
  const [dealing, setDealing] = useState(false);
  const [error, setError] = useState(null);
  const [idx, setIdx] = useState(0);
  const [picked, setPicked] = useState(null); // option index tapped, this question
  const [reaction, setReaction] = useState('');
  const [runStreak, setRunStreak] = useState(0); // rights in a row, this sitting
  const [revealed, setRevealed] = useState(false); // legacy (pre-MC) decks only
  const [streak, setStreak] = useState(0);
  const [copied, setCopied] = useState(false);
  const liveRef = useRef(true);
  // What the listeners below see — state in a closure goes stale.
  const deckRef = useRef(null);
  const dealingRef = useRef(false);
  // Each load() takes a ticket; a newer load makes the older one stand down,
  // so the focus and visibility events double-firing on one wake is harmless.
  const peekSeq = useRef(0);

  useEffect(() => {
    liveRef.current = true;
    load(true);
    // A phone left on the quiz across midnight: on wake, re-peek. Same day →
    // nothing moves; new day → the pre-dealt deck swaps in.
    const wake = () => {
      if (document.visibilityState === 'visible') load(false);
    };
    document.addEventListener('visibilitychange', wake);
    window.addEventListener('focus', wake);
    return () => {
      liveRef.current = false;
      document.removeEventListener('visibilitychange', wake);
      window.removeEventListener('focus', wake);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function load(first) {
    const seq = ++peekSeq.current;
    // A phone waking from sleep often loses its first request — the radio
    // isn't up yet. Giving up silently there was how yesterday's end card
    // kept the screen all morning, so the re-peek now insists a little.
    for (let attempt = 0; ; attempt++) {
      try {
        const r = await api.getQuizToday();
        if (!liveRef.current || seq !== peekSeq.current) return;
        if (!first && deckRef.current && r.day === deckRef.current.day) return;
        setPeek(r);
        setStreak(r.streak || 0);
        if (r.questions) {
          takeDeck(r);
        } else {
          // Not pre-dealt (first-ever quiz, or the cron hasn't run): deal now,
          // unasked — the button was the thing people disliked.
          deckRef.current = null;
          setDeck(null);
          deal();
        }
        return;
      } catch (e) {
        if (!liveRef.current || seq !== peekSeq.current) return;
        if (first) {
          setError(e.message);
          return;
        }
        if (attempt >= 2) return;
        await new Promise((res) => setTimeout(res, 1500 * (attempt + 1)));
      }
    }
  }

  function takeDeck(d) {
    deckRef.current = d;
    setDeck(d);
    setStreak(d.streak || 0);
    // Resume where the day left off: the first unanswered question.
    const first = d.questions.findIndex((q) => !q.answered);
    setIdx(first === -1 ? d.questions.length : first);
    setPicked(null);
    setRevealed(false);
    setRunStreak(0);
    setReaction('');
  }

  function pickLevel(n) {
    setLevel(n);
    try {
      localStorage.setItem(LEVEL_KEY, String(n));
    } catch {
      /* a forgotten dial is cosmetic */
    }
    // Today's deck is already dealt; the dial shapes tomorrow's pre-deal.
    api.setQuizLevel(n).catch(() => {});
  }

  async function deal() {
    if (dealingRef.current) return;
    dealingRef.current = true;
    setDealing(true);
    setError(null);
    try {
      const d = await api.dealQuiz({ level });
      if (liveRef.current) takeDeck(d);
    } catch (e) {
      if (liveRef.current) setError(e.message);
    } finally {
      dealingRef.current = false;
      if (liveRef.current) setDealing(false);
    }
  }

  function record(q, correct) {
    // Optimistic: the server write is bookkeeping. A lost write costs a
    // streak tick, never the quiz.
    setDeck((d) => ({
      ...d,
      questions: d.questions.map((x) =>
        x.qnum === q.qnum ? { ...x, answered: true, correct } : x
      ),
    }));
    api
      .gradeQuiz({ day: deck.day, qnum: q.qnum, correct })
      .then((r) => liveRef.current && setStreak(r.streak || 0))
      .catch(() => {});
  }

  function choose(q, i) {
    if (picked !== null) return; // one tap per question
    const correct = i === q.answerIndex;
    setPicked(i);
    const run = correct ? runStreak + 1 : 0;
    setRunStreak(run);
    setReaction(
      correct ? (run >= 3 ? pick(STREAK_LINES) : pick(RIGHT_LINES)) : pick(WRONG_LINES)
    );
    record(q, correct);
  }

  function next() {
    setPicked(null);
    setRevealed(false);
    setIdx(idx + 1);
  }

  async function shareResult() {
    const text = shareText(deck, streak);
    // The door share's manners: the system share sheet where there is one,
    // the clipboard where there isn't, and a closed sheet is not an error.
    if (navigator.share) {
      try {
        await navigator.share({ text });
        return;
      } catch (e) {
        if (e && e.name === 'AbortError') return; // user closed the sheet
        // Share sheet unavailable after all — fall through to the clipboard.
      }
    }
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Older/locked-down browsers: the textarea two-step.
      const ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand('copy');
      } catch {
        /* nothing to copy with — the button simply won't confirm */
      }
      ta.remove();
    }
    setCopied(true);
    setTimeout(() => liveRef.current && setCopied(false), 2000);
  }

  // ── errors before any deck, and the first peek ─────────────
  if (error && !deck) {
    return (
      <div className="panel quiz">
        <div className="ey">Daily quiz</div>
        <p className="sub">{error}</p>
        <div className="btnrow">
          <button className="btn" onClick={deal} disabled={dealing}>
            {dealing ? 'Dealing…' : 'Try again'}
          </button>
          <button className="btn ghost" onClick={() => goToCrumb(-1)} disabled={dealing}>
            Back
          </button>
        </div>
      </div>
    );
  }
  if (!peek) {
    return (
      <div className="panel quiz">
        <div className="ey">Daily quiz</div>
        <p className="sub">One moment…</p>
      </div>
    );
  }

  // ── dealing on demand ──────────────────────────────────────
  // Normally the deck was pre-dealt overnight and this card never shows —
  // only a first-ever quiz (or a Pi without the cron line) builds one here.
  if (!deck) {
    return (
      <div className="panel quiz">
        <div className="ey">
          Daily quiz <Streak n={streak} />
        </div>
        <span className="mascot-perch">
          <Scholar size={62} mood="curious" />
        </span>
        <h2>Shuffling today’s deck…</h2>
        <p className="sub">
          Five questions, one truth apiece hiding among the lies — some recalled from your
          own wanders. Writing your questions takes a few seconds.
        </p>
        <div className="btnrow" style={{ marginTop: 14 }}>
          <button className="btn ghost" onClick={() => goToCrumb(-1)}>
            Not today
          </button>
        </div>
      </div>
    );
  }

  const qs = deck.questions;

  // ── the end card: score, share strip, the full rundown ─────
  if (idx >= qs.length) {
    const right = qs.filter((q) => q.correct).length;
    const anyMiss = qs.some((q) => q.answered && !q.correct);
    const verdict =
      right === qs.length
        ? ' — a clean sweep.'
        : right >= qs.length - 1
          ? ' — the lies barely laid a glove on you.'
          : right >= qs.length / 2
            ? ' — solid.'
            : ' — rich pickings below.';
    // His face follows the score: eureka for a near-sweep, a pleased grin
    // for a decent day, honest bafflement when the lies won.
    const endMood =
      right >= qs.length - 1 ? 'triumphant' : right >= qs.length / 2 ? 'amused' : 'puzzled';
    return (
      <div className="panel quiz">
        <div className="ey">
          Daily quiz <Streak n={streak} />
        </div>
        <span className="mascot-perch">
          <Scholar size={62} mood={endMood} />
        </span>
        <h2>
          {right} of {qs.length}
          {verdict}
        </h2>
        <div className="quiz-strip" aria-hidden="true">
          {qs.map((q) => (
            <span
              key={q.qnum}
              className={'quiz-cell ' + (q.answered ? (q.correct ? 'hit' : 'miss') : '')}
            />
          ))}
        </div>
        <div className="btnrow" style={{ marginTop: 10 }}>
          <button className="btn ghost" onClick={shareResult}>
            {copied ? 'Copied' : 'Share result'}
          </button>
        </div>
        <p className="sub" style={{ marginTop: 18 }}>
          {anyMiss
            ? 'The rundown — tap any of them to wander in:'
            : 'Nothing slipped past you today. Every door still opens:'}
        </p>
        {/* The full rundown: every question in strip order, the truth it
            held, the context, and the whole row is a door. */}
        <div className="quiz-rundown">
          {qs.map((q) => (
            <button
              key={q.qnum}
              className="quiz-item"
              onClick={() => openPage(q.topic, 'topic', true)}
            >
              <span className={'quiz-mark ' + (q.correct ? 'hit' : 'miss')} aria-hidden="true">
                {q.correct ? '✓' : '✕'}
              </span>
              <span className="quiz-item-body">
                <span className="quiz-item-topic">{q.topic}</span>
                <span className="quiz-item-q">{q.question}</span>
                <span className="quiz-item-a">
                  {q.options ? q.options[q.answerIndex] : q.answer}
                </span>
                {q.why && <span className="quiz-item-why">{q.why}</span>}
                {q.correct && q.bonus && <span className="quiz-item-why">{q.bonus}</span>}
                {q.source === 'review' && q.pageTitle && (
                  <span className="quiz-item-why">From your page “{q.pageTitle}”.</span>
                )}
              </span>
            </button>
          ))}
        </div>
        {/* The challenge dial lives here now: today's deck is already dealt
            (and played), so the dial can only mean tomorrow — which the
            server pre-deals overnight at whatever this says. */}
        <p className="sub" style={{ marginTop: 18 }}>
          Tomorrow’s challenge:
        </p>
        <div className="quiz-levels" role="radiogroup" aria-label="Tomorrow's challenge">
          {LEVELS.map((l) => (
            <button
              key={l.n}
              className={'rchip' + (level === l.n ? ' on' : '')}
              role="radio"
              aria-checked={level === l.n}
              onClick={() => pickLevel(l.n)}
            >
              {l.name}
            </button>
          ))}
        </div>
        <p className="fhelp">The dial sets how tempting tomorrow’s wrong answers are.</p>
        <div className="btnrow" style={{ marginTop: 16 }}>
          <button className="btn ghost" onClick={() => goToCrumb(-1)}>
            Back to the doors
          </button>
        </div>
      </div>
    );
  }

  // ── a question ─────────────────────────────────────────────
  const q = qs[idx];
  const eyebrow =
    q.source === 'review'
      ? 'From your wanders'
      : [realmName(q.realm), levelName(deck.level)].filter(Boolean).join(' · ');
  const last = idx === qs.length - 1;

  // Decks dealt before multiple choice shipped have no options; they keep
  // the old reveal-and-self-grade flow for their one remaining day.
  if (!q.options) {
    return (
      <div className="panel quiz">
        <div className="ey">
          Daily quiz <Streak n={streak} />
        </div>
        <Dots questions={qs} idx={idx} />
        <p className="quiz-kind">{eyebrow}</p>
        <h2 className="quiz-q">{q.question}</h2>
        {!revealed ? (
          <div className="btnrow" style={{ marginTop: 16 }}>
            <button className="btn" onClick={() => setRevealed(true)}>
              Show the answer
            </button>
          </div>
        ) : (
          <>
            <div className="quiz-reveal">
              <p className="quiz-a">{q.answer}</p>
              {q.why && <p className="quiz-why">{q.why}</p>}
            </div>
            <div className="btnrow" style={{ marginTop: 14 }}>
              <button
                className="btn"
                onClick={() => {
                  record(q, true);
                  next();
                }}
              >
                I had it
              </button>
              <button
                className="btn ghost"
                onClick={() => {
                  record(q, false);
                  next();
                }}
              >
                Didn't have it
              </button>
            </div>
          </>
        )}
      </div>
    );
  }

  return (
    <div className="panel quiz">
      <div className="ey">
        Daily quiz <Streak n={streak} />
      </div>
      <Dots questions={qs} idx={idx} />
      <p className="quiz-kind">{eyebrow}</p>
      <h2 className="quiz-q">{q.question}</h2>
      <div className="quiz-opts">
        {q.options.map((opt, i) => (
          <button
            key={i}
            className={
              'quiz-opt' +
              (picked !== null && i === q.answerIndex ? ' good' : '') +
              (picked === i && i !== q.answerIndex ? ' bad' : '') +
              (picked !== null ? ' settled' : '')
            }
            disabled={picked !== null}
            onClick={() => choose(q, i)}
          >
            {opt}
          </button>
        ))}
      </div>
      {picked !== null && (
        <>
          {/* Right or wrong, the true answer gets its short story here —
              a miss used to defer it to the rundown, but the moment you
              learn something is the moment you just got it wrong. */}
          <div className="quiz-reveal">
            {/* He reacts with you — keyed per answer so each tap replays
                the act; the event frames are never the LLM's to pick. */}
            <span className="mascot-perch">
              <Scholar
                key={`${idx}-${picked}`}
                size={50}
                event={
                  picked === q.answerIndex ? (runStreak >= 3 ? 'streak' : 'right') : 'wrong'
                }
              />
            </span>
            <p className="quiz-react">{reaction}</p>
            {q.why && <p className="quiz-why">{q.why}</p>}
            {q.bonus && <p className="quiz-bonus">{q.bonus}</p>}
            {q.source === 'review' && q.pageTitle && (
              <p className="quiz-why">From your page “{q.pageTitle}”.</p>
            )}
          </div>
          <div className="btnrow" style={{ marginTop: 14 }}>
            <button className="btn" onClick={next}>
              {last ? 'See the verdict' : 'Next'}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
