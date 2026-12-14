// The public demo's front door: what Curio is in two breaths, then the tour.
// Only the demo build renders this — the in-app tour skips straight in.

const REPO_URL = 'https://github.com/kylestrougo/curio';

export default function Landing({ onTour, onWander }) {
  return (
    // curio-root carries the theme tokens (and the lamplight overrides);
    // without it every var(--…) here is invalid and the page renders bare.
    <div className="curio-root landing">
      <div className="landing-inner">
        <div className="landing-brand">
          <span className="mark" />
          <span className="brand-name">Curio</span>
        </div>
        <p className="landing-what">a self-hosted curiosity engine</p>
        <h1>
          No feed. No algorithm deciding for you. A hand of doors, <i>generated live</i> — tap one,
          follow the thread.
        </h1>
        <ul className="landing-points">
          <li>Every page written on demand by a language model — nothing pre-written</li>
          <li>Your trail drawn as a map, your history as an atlas of territories</li>
          <li>Runs end-to-end on a Raspberry Pi 3 — Flask, SQLite, React</li>
        </ul>
        <div className="landing-row">
          <button className="btn landing-go" onClick={onTour}>
            Take the tour
          </button>
          <button className="btn ghost" onClick={onWander}>
            Just let me wander
          </button>
        </div>
        <p className="landing-foot">
          This demo runs on sample content, right in your browser —{' '}
          <a href={REPO_URL} target="_blank" rel="noreferrer">
            source on GitHub
          </a>
          .
        </p>
      </div>
    </div>
  );
}
