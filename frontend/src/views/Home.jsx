import Door from '../components/Door.jsx';
import AskBox from '../components/AskBox.jsx';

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
  } = w;

  // The folded hand: 8 doors, 3 of them from the user's interests when any
  // arrived, spliced in at spread-out slots. Without interests (signed out,
  // none saved, or the call failed) the 8 general doors stand alone.
  const topical = topicalSeeds.slice(0, 3);
  const hand = (() => {
    if (!topical.length) return seeds;
    const out = seeds.slice(0, 8 - topical.length);
    const slots = [2, 5, 7];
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
      {/* One grid of 8. When interests exist, 3 of its doors come from them,
          folded in at fixed slots (g g T g g T g T) rather than appended —
          the hand reads as one deal, not two rows glued together. The general
          hand is always dealt at 8, so the grid is full even while the
          topical call (a generation) is still in flight. */}
      <div className="doors" key={hand.map((s) => s.label).join('|')}>
        {hand.map((s) => (
          <Door key={s.label} label={s.label} type={s.type} onClick={() => openPage(s.label, s.type, true)} />
        ))}
      </div>
      <Door
        wild
        kindLabel="Wildcard"
        label="✦ Surprise me — somewhere I haven't been"
        style={{ marginTop: 10 }}
        onClick={() => openPage(null, 'topic', true, true)}
      />

      <AskBox
        value={ask}
        onChange={setAsk}
        onSubmit={submitAsk}
        placeholder="…or start somewhere of your own"
        action="Explore"
        style={{ marginTop: 22 }}
      />
      <div className="foot">Follow your curiosity — one door at a time</div>
    </div>
  );
}
