import { useMemo, useState } from 'react';
import Door from '../components/Door.jsx';
import AskBox from '../components/AskBox.jsx';
import { TrailIcon } from '../components/TabBar.jsx';
import { isDemo } from '../demo/demoMode.js';

// ─────────────────────────────────────────────────────────────
// Doors home. Top to bottom: the Door of the day hero, the trail card,
// the daily-quiz card, filter chips, the mosaic, then two shelves dealt
// from the local pool. The dealt hand is the same 5 + wildcard as ever —
// the hero is its first card, the mosaic the rest.
// ─────────────────────────────────────────────────────────────

// "computing and networks" → "Computing and networks" for the topic word.
function topicWord(s) {
  const d = s && s.domain;
  return d ? d[0].toUpperCase() + d.slice(1) : undefined;
}

function ForwardIcon() {
  return (
    <svg
      className="tc-go"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M5 12h13.5" />
      <path d="M12.5 5.5 19 12l-6.5 6.5" />
    </svg>
  );
}

// The trail card: one tap back into the open wander. An eyebrow, the door
// you left off at, and a decorative dotted trail — pale dots for the stops
// behind you (the last 4 at most), the solid gold one where you stand, and
// a dashed circle for the door not yet opened. No counts anywhere.
function TrailCard({ wander, onResume }) {
  const stops = Math.min(4, Math.max(1, wander.pageCount || 1));
  const past = [];
  for (let i = 0; i < stops - 1; i++) {
    past.push(<span key={`d${i}`} className="td-past" />);
    past.push(<span key={`c${i}`} className="td-conn" />);
  }
  return (
    <button
      className="trailcard"
      aria-label={`Continue your trail: ${wander.lastTitle}`}
      onClick={() => onResume(wander.id)}
    >
      <span className="tc-left">
        <span className="tc-ey">
          <TrailIcon />
          Continue your trail
        </span>
        <span className="tc-title">{wander.lastTitle}</span>
        <span className="tc-dots" aria-hidden="true">
          {past}
          <span className="td-now" />
          <span className="td-conn dash" />
          <span className="td-next" />
        </span>
      </span>
      <ForwardIcon />
    </button>
  );
}

// The chip row filters by door kind — the one field every door carries.
const CHIPS = [
  { id: 'all', word: 'All' },
  { id: 'fact', word: 'Facts' },
  { id: 'question', word: 'Questions' },
  { id: 'topic', word: 'Rabbit holes' },
];

export default function Home({ w }) {
  const {
    seeds,
    topicalSeeds,
    ask,
    setAsk,
    submitAsk,
    openPage,
    resumeHint,
    resumeWander,
    signedIn,
    setView,
    dealShelf,
    walkedRev,
  } = w;

  const [kind, setKind] = useState('all');

  // The folded hand: 6 doors, the surprise wildcard holding the last cell.
  // When interests arrived, 2 of the other 5 are topical, spliced in at
  // spread-out slots — the hero stays general, the topicals land in the
  // mosaic. Without interests, 5 general doors stand with the wildcard.
  const topical = topicalSeeds.slice(0, 2);
  const hand = (() => {
    const out = seeds.slice(0, 5 - topical.length);
    const slots = [1, 3];
    topical.forEach((s, i) => out.splice(Math.min(slots[i], out.length), 0, s));
    return out;
  })();

  const hero = hand[0];
  const mosaic = hand.slice(1);

  // The shelves deal from the local pool (free — a page only generates when
  // its door opens) through the wander's dealShelf, so doors already walked
  // through stay off them the same way they stay out of the hand. Keyed off
  // the hand (Shuffle re-deals the shelves along with it) and off walkedRev
  // (the server's walked memory can arrive after first paint).
  const handLabels = hand.map((s) => s.label);
  const shelves = useMemo(
    () => ({
      minute: dealShelf(6, handLabels, 'fact'),
      rabbit: dealShelf(6, handLabels, 'topic'),
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [handLabels.join('\n'), walkedRev]
  );

  // A chip narrows the whole board to one kind: matching hand doors first,
  // then pool doors of that kind, as a simple two-column grid.
  const filtered = useMemo(() => {
    if (kind === 'all') return null;
    const fromHand = hand.filter((s) => (s.type || 'topic') === kind);
    const fromPool = dealShelf(8 - fromHand.length, handLabels, kind);
    return [...fromHand, ...fromPool];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, handLabels.join('\n'), walkedRev]);

  return (
    <div className="home">
      {hero && (
        <Door
          variant="hero"
          tint="t-gold"
          eyebrow="Door of the day"
          cta="Open the door"
          label={hero.label}
          topic={topicWord(hero)}
          onClick={() => openPage(hero.label, hero.type, true)}
        />
      )}

      {resumeHint && resumeHint.wander && resumeHint.wander.lastTitle && (
        <TrailCard wander={resumeHint.wander} onResume={resumeWander} />
      )}

      {/* The daily quiz: signed-in only (the review half reads your trail),
          and absent from demo mode, whose fixture backend has no deck. */}
      {signedIn && !isDemo() && (
        <button className="quiz-card" onClick={() => setView('quiz')}>
          <span className="qc-body">
            <span className="ey">Daily quiz</span>
            <span className="quiz-card-text">Test what stuck from your doors</span>
          </span>
          <span className="quiz-play">Play</span>
        </button>
      )}

      <div className="fchips" role="tablist" aria-label="Filter doors">
        {CHIPS.map((c) => (
          <button
            key={c.id}
            role="tab"
            aria-selected={kind === c.id}
            className={'fchip' + (kind === c.id ? ' on' : '')}
            onClick={() => setKind(c.id)}
          >
            {c.word}
          </button>
        ))}
      </div>

      {filtered ? (
        <div className="mosaic" data-tour="doors">
          {filtered.map((s) => (
            <Door
              key={s.label}
              label={s.label}
              type={s.type}
              topic={topicWord(s)}
              onClick={() => openPage(s.label, s.type, true)}
            />
          ))}
        </div>
      ) : (
        <>
          {/* The mosaic: one tall card spanning two rows, two small tiles,
              then the hand's last door and the wildcard full-width.
              Keyed per door, not per hand: when a single door hits its
              lifespan and rotates out, only its replacement fades in. */}
          <div className="mosaic" data-tour="doors">
            {mosaic.map((s, i) => (
              <Door
                key={s.label}
                label={s.label}
                type={s.type}
                topic={topicWord(s)}
                variant={i === 0 ? 'tall' : i < 3 ? 'small' : 'compact wide'}
                // The tour's pin on the first interest-grown door in the hand.
                tour={topical[0] && s.label === topical[0].label ? 'door-topical' : undefined}
                onClick={() => openPage(s.label, s.type, true)}
              />
            ))}
            <Door
              wild
              variant="compact wide"
              topic="Wildcard"
              label="✦ Surprise me — somewhere I haven't been"
              onClick={() => openPage(null, 'topic', true, true)}
            />
          </div>

          <section className="shelf">
            <h3>Got a minute?</h3>
            <div className="shelf-row">
              {shelves.minute.map((s) => (
                <Door
                  key={s.label}
                  variant="shelf-s"
                  label={s.label}
                  type={s.type}
                  topic={topicWord(s)}
                  onClick={() => openPage(s.label, s.type, true)}
                />
              ))}
            </div>
          </section>

          <section className="shelf">
            <h3>Go down a rabbit hole</h3>
            <div className="shelf-row">
              {shelves.rabbit.map((s) => (
                <Door
                  key={s.label}
                  variant="shelf-l"
                  label={s.label}
                  type={s.type}
                  topic={topicWord(s)}
                  onClick={() => openPage(s.label, s.type, true)}
                />
              ))}
            </div>
          </section>
        </>
      )}

      <AskBox
        value={ask}
        onChange={setAsk}
        onSubmit={submitAsk}
        placeholder="…or start somewhere of your own"
        action="Explore"
        tour="askbox"
      />

      <div className="foot">Follow your curiosity — one door at a time</div>
    </div>
  );
}
