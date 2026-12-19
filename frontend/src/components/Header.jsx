import Kebab from './Kebab.jsx';

// The app header: the nameplate on the left, round buttons on the right —
// Shuffle (home only) and the account circle. Navigation lives in the
// bottom tab bar now (TabBar.jsx); the door view draws its own top bar.

function ShuffleIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M16 3h5v5" />
      <path d="M4 20 21 3" />
      <path d="M21 16v5h-5" />
      <path d="m15 15 6 6" />
      <path d="M4 4l5 5" />
    </svg>
  );
}

function PersonIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="7.5" r="3.5" />
      <path d="M5 20.5a7 7 0 0 1 14 0" />
    </svg>
  );
}

export default function Header({ w, user, onSignOut }) {
  const { view, goToCrumb, setView, shuffleDoors, shuffleTopicalDoors, topicalSeeds } = w;
  const signedIn = !!(user && user.id != null);

  return (
    <div className="top">
      <div className="brandrow">
        {/* The nameplate is a way home. A span, not an h1: headings can't
            live inside a button. */}
        <button className="brand" onClick={() => goToCrumb(-1)} aria-label="Home" title="Back to the doors">
          <span className="mark" />
          <span className="brand-name">Curio</span>
        </button>
        <div className="brand-actions">
          {view === 'home' && (
            <button
              className="hbtn"
              aria-label="Shuffle doors"
              title="Show me different doors"
              onClick={() => {
                shuffleDoors();
                if (topicalSeeds.length) shuffleTopicalDoors();
              }}
            >
              <ShuffleIcon />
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
            <button className="hbtn" aria-label="Sign in" title="Sign in" onClick={() => setView('auth')}>
              <PersonIcon />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
