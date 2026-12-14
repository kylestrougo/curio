import Door from '../components/Door.jsx';
import AskBox from '../components/AskBox.jsx';
import { isDemo } from '../demo/demoMode.js';

function ShuffleIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M16 3h5v5" />
      <path d="M4 20 21 3" />
      <path d="M21 16v5h-5" />
      <path d="m15 15 6 6" />
      <path d="M4 4l5 5" />
    </svg>
  );
}

// The return hook. Shown once, quietly: where you left off. Just the one
// underlined title — a door card here would repeat it. No counters, no
// days-since, nothing to break.
function ResumeNote({ hint, onReopen, onDismiss }) {
  const wander = hint.wander;
  return (
    <div className="resume">
      <p className="rlabel">Still open</p>
      You left off at{' '}
      <button className="rtitle" onClick={() => onReopen(wander.id)}>
        {wander.lastTitle}
      </button>
      <p style={{ margin: '10px 0 0' }}>
        <button className="linkbtn" onClick={onDismiss}>
          Not now
        </button>
      </p>
    </div>
  );
}

export default function Home({ w }) {
  const {
    seeds,
    topicalSeeds,
    ask,
    setAsk,
    submitAsk,
    shuffleDoors,
    shuffleTopicalDoors,
    openPage,
    resumeHint,
    resumeWander,
    dismissResume,
    signedIn,
    setView,
  } = w;

  // The folded hand: 6 doors, the surprise wildcard holding the last cell.
  // When interests arrived, 2 of the other 5 are topical, spliced in at
  // spread-out slots. Without interests (signed out, none saved, or the call
  // failed) 5 general doors stand with the wildcard.
  const topical = topicalSeeds.slice(0, 2);
  const hand = (() => {
    const out = seeds.slice(0, 5 - topical.length);
    const slots = [1, 3];
    topical.forEach((s, i) => out.splice(Math.min(slots[i], out.length), 0, s));
    return out;
  })();

  return (
    <div className="home">
      <div className="ey">Today's doors</div>
      <h2>
        Follow a thread of <i>curiosity</i>.
      </h2>
      {resumeHint && resumeHint.wander && resumeHint.wander.lastTitle && (
        <ResumeNote hint={resumeHint} onReopen={resumeWander} onDismiss={dismissResume} />
      )}

      <div className="doors-row">
        <div className="doors-label" style={{ margin: 0 }}>
          Pick a starting point
        </div>
        <button
          className="shuffle"
          onClick={() => {
            shuffleDoors();
            if (topicalSeeds.length) shuffleTopicalDoors();
          }}
          title="Show me different doors"
        >
          <ShuffleIcon />
          Shuffle
        </button>
      </div>
      {/* One grid of 6. When interests exist, 2 of its doors come from them,
          folded in at fixed slots (g T g T g) rather than appended — the hand
          reads as one deal, not two rows glued together. The general hand is
          always dealt in full, so the grid never shrinks while the topical
          call (a generation) is still in flight. The surprise wildcard is the
          sixth door, closing the deal.
          Keyed per door, not per hand: when a single door hits its lifespan
          and rotates out, only its replacement fades in — the rest hold
          still. A shuffle changes every label, so it still fades the lot. */}
      <div className="doors" data-tour="doors">
        {hand.map((s) => (
          <Door
            key={s.label}
            label={s.label}
            type={s.type}
            // The tour's pin on the first interest-grown door in the hand.
            tour={topical[0] && s.label === topical[0].label ? 'door-topical' : undefined}
            onClick={() => openPage(s.label, s.type, true)}
          />
        ))}
        <Door
          wild
          kindLabel="Wildcard"
          label="✦ Surprise me — somewhere I haven't been"
          onClick={() => openPage(null, 'topic', true, true)}
        />
      </div>

      <AskBox
        value={ask}
        onChange={setAsk}
        onSubmit={submitAsk}
        placeholder="…or start somewhere of your own"
        action="Explore"
        style={{ marginTop: 22 }}
        tour="askbox"
      />

      {/* The daily quiz: signed-in only (the review half reads your trail),
          and absent from demo mode, whose fixture backend has no deck. */}
      {signedIn && !isDemo() && (
        <button className="quiz-card" onClick={() => setView('quiz')}>
          <span className="ey" style={{ margin: 0 }}>
            Daily quiz
          </span>
          <span className="quiz-card-text">
            Eight questions — half recalled from your own trail, half fresh. Self-graded,
            no stakes, every miss becomes a door.
          </span>
        </button>
      )}

      <div className="foot">Follow your curiosity — one door at a time</div>
    </div>
  );
}
