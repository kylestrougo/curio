import React, { useEffect, useRef } from 'react';
import Kebab from './Kebab.jsx';

export default function Header({ w, user, onSignOut }) {
  const { view, trail, saved, visitedRef, goToCrumb, setView } = w;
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
        <div
          className="brand"
          onClick={() => goToCrumb(-1)}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => e.key === 'Enter' && goToCrumb(-1)}
        >
          <span className="mark" />
          <h1>Curio</h1>
        </div>
        <div className="brand-actions">
          <button className="saved-btn" onClick={() => setView('map')}>
            Trail{visitedRef.current.length ? <> · <b>{visitedRef.current.length}</b></> : ''}
          </button>
          <button className="saved-btn" onClick={() => setView('saved')}>
            Saved{saved.length ? <> · <b>{saved.length}</b></> : ''}
          </button>
          {signedIn && (
            <button className="saved-btn" onClick={() => setView('atlas')}>
              Atlas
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
                { key: 'settings', label: 'Settings', onClick: () => setView('settings') },
                { key: 'sep', sep: true },
                { key: 'signout', label: 'Sign out', onClick: onSignOut },
              ]}
            />
          ) : (
            <button className="saved-btn" onClick={() => setView('auth')}>
              Sign in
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
