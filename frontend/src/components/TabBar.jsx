// The bottom tab bar: Doors · Trail · Atlas, fixed to the viewport on every
// screen but the door view (which has its own top bar and ask bar). The
// icons are the same hand-rolled 24-boxes the old header tiles wore.

function DoorIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true">
      <path d="M6 21V5a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v16" />
      <path d="M3.5 21h17" strokeLinecap="round" />
      <circle cx="14.5" cy="13" r="1" fill="currentColor" stroke="none" />
    </svg>
  );
}

// Exported: the Doors-home trail card wears the same icon in its eyebrow.
export function TrailIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
      <path d="M5 20c7 0 1.5-7.5 8.5-7.5S18 5 19 4" strokeDasharray="3.2 3" />
      <circle cx="5" cy="20" r="1.6" fill="currentColor" stroke="none" />
      <circle cx="19" cy="4" r="1.6" fill="currentColor" stroke="none" />
    </svg>
  );
}

function MapIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z" />
      <path d="M9 4v14M15 6v14" />
    </svg>
  );
}

export default function TabBar({ w, signedIn }) {
  const { view, setView, goToCrumb, visitedRef } = w;
  const n = visitedRef.current.length;
  return (
    <nav className="tabbar" aria-label="Main">
      <div className="tabbar-inner">
        <button className={'tab' + (view === 'home' ? ' on' : '')} onClick={() => goToCrumb(-1)}>
          <DoorIcon />
          <span>Doors</span>
        </button>
        <button className={'tab' + (view === 'map' ? ' on' : '')} onClick={() => setView('map')}>
          <TrailIcon />
          <span>{n ? <>Trail · <b>{n}</b></> : 'Trail'}</span>
        </button>
        {/* Signed out, the atlas has nothing to draw — the tab walks to the
            sign-in door instead of a shrug. */}
        <button
          className={'tab' + (view === 'atlas' ? ' on' : '')}
          onClick={() => (signedIn ? setView('atlas') : setView('auth'))}
        >
          <MapIcon />
          <span>Atlas</span>
        </button>
      </div>
    </nav>
  );
}
