import React, { useEffect, useRef } from 'react';
import Kebab from './Kebab.jsx';

// Little widget icons for the header buttons — same hand-rolled 24-box style
// as the page-action icons, inked by the button's own text colour.
function TrailIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M5 20c7 0 1.5-7.5 8.5-7.5S18 5 19 4" strokeDasharray="3.2 3" />
      <circle cx="5" cy="20" r="1.6" fill="currentColor" stroke="none" />
      <circle cx="19" cy="4" r="1.6" fill="currentColor" stroke="none" />
    </svg>
  );
}

function DoorIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
      <path d="M6 21V5a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v16" />
      <path d="M3.5 21h17" strokeLinecap="round" />
      <circle cx="14.5" cy="13" r="1" fill="currentColor" stroke="none" />
    </svg>
  );
}

function BookmarkIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
      <path d="M6 3h12a1 1 0 0 1 1 1v16l-7-4-7 4V4a1 1 0 0 1 1-1z" />
    </svg>
  );
}

function MapIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
      <path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z" />
      <path d="M9 4v14M15 6v14" />
    </svg>
  );
}

function PersonIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <circle cx="12" cy="7.5" r="3.5" />
      <path d="M5 20.5a7 7 0 0 1 14 0" />
    </svg>
  );
}

export default function Header({ w, user, onSignOut }) {
  const { view, trail, visitedRef, goToCrumb, setView } = w;
  const signedIn = !!(user && user.id != null);

  // A long trail overflows to the right; keep the newest crumb — where the
  // reader actually stands — in view. The older stops are a swipe away.
  const trailRef = useRef(null);
  useEffect(() => {
    const el = trailRef.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [trail.length, view]);

  return (
    <div className="top">
      <div className="brandrow">
        {/* The nameplate is a second way home — same move as the Doors tile,
            just without the card dress. A span, not an h1: headings can't
            live inside a button. */}
        <button className="brand" onClick={() => goToCrumb(-1)} aria-label="Home" title="Back to the doors">
          <span className="mark" />
          <span className="brand-name">Curio</span>
        </button>
        <div className="brand-actions">
          {/* Each label is one span: the tile is a flex column, and a bare
              text node + <b> would stack as two rows instead of one word. */}
          <button className="saved-btn" onClick={() => goToCrumb(-1)}>
            <DoorIcon />
            <span>Doors</span>
          </button>
          <button className="saved-btn" onClick={() => setView('map')}>
            <TrailIcon />
            <span>
              Trail{visitedRef.current.length ? <> · <b>{visitedRef.current.length}</b></> : ''}
            </span>
          </button>
          {/* Signed out there is no account menu, so Saved keeps its tile. */}
          {!signedIn && (
            <button className="saved-btn" onClick={() => setView('saved')}>
              <BookmarkIcon />
              <span>Saved</span>
            </button>
          )}
          {signedIn && (
            <button className="saved-btn" onClick={() => setView('atlas')}>
              <MapIcon />
              <span>Atlas</span>
            </button>
          )}
          {signedIn ? (
            <Kebab
              buttonClass="avatar-btn"
              buttonTitle={user.email}
              buttonContent={(user.email || '?').charAt(0).toUpperCase()}
              header={user.email}
              items={[
                user.role === 'admin' && {
                  key: 'admin',
                  label: 'Admin',
                  onClick: () => setView('admin'),
                },
                { key: 'saved', label: 'Saved', onClick: () => setView('saved') },
                { key: 'settings', label: 'Settings', onClick: () => setView('settings') },
                { key: 'sep', sep: true },
                { key: 'signout', label: 'Sign out', onClick: onSignOut },
              ]}
            />
          ) : (
            <button className="saved-btn" onClick={() => setView('auth')}>
              <PersonIcon />
              <span>Sign in</span>
            </button>
          )}
        </div>
      </div>

      {view === 'page' && (
        <div className="trail" ref={trailRef}>
          <button className="crumb" onClick={() => goToCrumb(-1)}>
            Home
          </button>
          {trail.map((p, i) => (
            <React.Fragment key={i}>
              <span className="sep">›</span>
              <button
                className={'crumb' + (i === trail.length - 1 ? ' here' : '')}
                onClick={() => goToCrumb(i)}
              >
                {p.title}
              </button>
            </React.Fragment>
          ))}
        </div>
      )}
    </div>
  );
}
