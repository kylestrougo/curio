import { useEffect, useRef, useState } from 'react';
import * as api from '../api.js';

// ─────────────────────────────────────────────────────────────
// The daily quiz. Eight self-graded questions: up to four recalled from
// pages you actually wandered, the rest fresh common-knowledge questions
// pitched by the challenge dial. Think → reveal → grade yourself — there
// is no answer box, so a shaky generated answer key can never score you
// wrong; it can only read wrong. Every miss becomes a door at the end.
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
    return n >= 1 && n <= 5 ? n : 3;
  } catch {
    return 3;
  }
}

function realmName(id) {
  return id ? id.charAt(0).toUpperCase() + id.slice(1) : null;
}

function levelName(n) {
  const l = LEVELS.find((l) => l.n === n);
  return l ? l.name : 'Challenging';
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

export default function Quiz({ w }) {
  const { openPage, goToCrumb } = w;
  // null = still peeking; {questions: null} = not dealt yet; else the deck.
  const [peek, setPeek] = useState(null);
  const [deck, setDeck] = useState(null);
  const [level, setLevel] = useState(storedLevel);
  const [dealing, setDealing] = useState(false);
  const [error, setError] = useState(null);
  const [idx, setIdx] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [streak, setStreak] = useState(0);
  const liveRef = useRef(true);

  useEffect(() => {
    liveRef.current = true;
    api
      .getQuizToday()
      .then((r) => {
        if (!liveRef.current) return;
        setPeek(r);
        setStreak(r.streak || 0);
        if (r.questions) takeDeck(r);
      })
      .catch((e) => liveRef.current && setError(e.message));
    return () => {
      liveRef.current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function takeDeck(d) {
    setDeck(d);
    setStreak(d.streak || 0);
    // Resume where the day left off: the first unanswered question.
    const first = d.questions.findIndex((q) => !q.answered);
    setIdx(first === -1 ? d.questions.length : first);
    setRevealed(false);
  }

  function pickLevel(n) {
    setLevel(n);
    try {
      localStorage.setItem(LEVEL_KEY, String(n));
    } catch {
      /* a forgotten dial is cosmetic */
    }
  }

  async function deal() {
    setDealing(true);
    setError(null);
    try {
      const d = await api.dealQuiz({ level });
      if (liveRef.current) takeDeck(d);
    } catch (e) {
      if (liveRef.current) setError(e.message);
    } finally {
      if (liveRef.current) setDealing(false);
    }
  }

  function grade(correct) {
    const q = deck.questions[idx];
    // Optimistic: the grade is the user's own word; the server write is
    // bookkeeping. A lost write costs a streak tick, never the quiz.
    setDeck((d) => {
      const questions = d.questions.map((x) =>
        x.qnum === q.qnum ? { ...x, answered: true, correct } : x
      );
      return { ...d, questions };
    });
    setRevealed(false);
    setIdx(idx + 1);
    api
      .gradeQuiz({ day: deck.day, qnum: q.qnum, correct })
      .then((r) => liveRef.current && setStreak(r.streak || 0))
      .catch(() => {});
  }

  // ── not signed in / still peeking ──────────────────────────
  if (error && !deck) {
    return (
      <div className="panel quiz">
        <div className="ey">Daily quiz</div>
        <p className="sub">{error}</p>
        <div className="btnrow">
          <button className="btn ghost" onClick={() => goToCrumb(-1)}>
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

  // ── the intro: dial + deal ─────────────────────────────────
  if (!deck) {
    return (
      <div className="panel quiz">
        <div className="ey">
          Daily quiz <Streak n={streak} />
        </div>
        <h2>Eight questions. You be the judge.</h2>
        <p className="sub">
          Up to four recalled from your own wanders, the rest fresh — familiar subjects,
          unfamiliar angles. Read the answer, then say honestly whether you had it.
        </p>
        <div className="quiz-levels" role="radiogroup" aria-label="Challenge">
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
        <p className="fhelp">The dial turns the angle of the fresh questions, not the obscurity.</p>
        <div className="btnrow" style={{ marginTop: 14 }}>
          <button className="btn" onClick={deal} disabled={dealing}>
            {dealing ? 'Dealing…' : "Deal today's quiz"}
          </button>
          <button className="btn ghost" onClick={() => goToCrumb(-1)} disabled={dealing}>
            Not today
          </button>
        </div>
        {dealing && <p className="fhelp">Writing your questions — a few seconds.</p>}
        {error && <p className="formnote bad">{error}</p>}
      </div>
    );
  }

  const qs = deck.questions;

  // ── the end card: score, streak, and every miss is a door ──
  if (idx >= qs.length) {
    const right = qs.filter((q) => q.correct).length;
    const missed = qs.filter((q) => q.answered && !q.correct);
    return (
      <div className="panel quiz">
        <div className="ey">
          Daily quiz <Streak n={streak} />
        </div>
        <h2>
          {right} of {qs.length}
          {right === qs.length ? ' — a clean sweep.' : right >= qs.length / 2 ? ' — solid.' : ' — rich pickings below.'}
        </h2>
        {missed.length > 0 && (
          <>
            <p className="sub">The ones that got away make the best doors:</p>
            <div className="quiz-missed">
              {missed.map((q) => (
                <button
                  key={q.qnum}
                  className="quiz-door"
                  onClick={() => openPage(q.topic, 'topic', true)}
                >
                  {q.topic}
                </button>
              ))}
            </div>
          </>
        )}
        {missed.length === 0 && (
          <p className="sub">Nothing slipped past you today. Tomorrow deals harder.</p>
        )}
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
            {q.source === 'review' && q.pageTitle && (
              <p className="quiz-why">From your page “{q.pageTitle}”.</p>
            )}
          </div>
          <div className="btnrow" style={{ marginTop: 14 }}>
            <button className="btn" onClick={() => grade(true)}>
              I had it
            </button>
            <button className="btn ghost" onClick={() => grade(false)}>
              Didn't have it
            </button>
          </div>
        </>
      )}
    </div>
  );
}
