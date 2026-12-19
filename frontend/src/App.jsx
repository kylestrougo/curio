import { useEffect, useState } from 'react';
import './styles/curio.css';
import * as api from './api.js';
import { clearAtlas, prefetchAtlas } from './atlasCache.js';
import { applyTheme, watchSystemTheme } from './theme.js';
import { useWander } from './hooks/useWander.js';
import Header from './components/Header.jsx';
import TabBar from './components/TabBar.jsx';
import Home from './views/Home.jsx';
import Page from './views/Page.jsx';
import Saved from './views/Saved.jsx';
import TrailMap from './views/TrailMap.jsx';
import Atlas from './views/Atlas.jsx';
import Recap from './views/Recap.jsx';
import Quiz from './views/Quiz.jsx';
import Auth from './views/Auth.jsx';
import Settings from './views/Settings.jsx';
import Admin from './views/Admin.jsx';
import {
  isDemo,
  isDemoBuild,
  hasEntered,
  markEntered,
  setTourRequested,
  tourRequested,
} from './demo/demoMode.js';
import Landing from './demo/Landing.jsx';
import DemoBanner from './demo/DemoBanner.jsx';
import Tour from './demo/Tour.jsx';

// ─────────────────────────────────────────────────────────────
// Curio — a curiosity engine.
// Tap a door → land on a page → tap where curiosity pulls → repeat.
// Every page is generated live by the backend, seeded with your path so far.
// ─────────────────────────────────────────────────────────────

export default function App() {
  // undefined = we haven't heard back from /api/auth/me yet; null = signed out.
  const [user, setUser] = useState(undefined);
  const w = useWander(user);
  const { view, setView, goToCrumb } = w;

  // The demo chrome. The public build opens on the landing page; the in-app
  // tour (Settings → "Watch the demo tour") skips straight into the app with
  // an exit banner instead. Either way the tour overlay runs when asked to.
  const [entered, setEntered] = useState(() => !isDemoBuild || hasEntered());
  const [touring, setTouring] = useState(
    () => isDemo() && tourRequested() && (hasEntered() || !isDemoBuild)
  );

  useEffect(() => {
    let live = true;
    api
      .me()
      .then((r) => live && setUser(r.user || null))
      .catch(() => live && setUser(null)); // no backend? wander anonymously.
    return () => {
      live = false;
    };
  }, []);

  // index.html set the theme before first paint; from here on, follow the
  // device's own dusk and dawn while the choice is 'auto'.
  useEffect(() => {
    applyTheme();
    return watchSystemTheme();
  }, []);

  // Warm the atlas once a signed-in reader is known, after the home screen
  // has had the Pi to itself for a moment — so the first tap on Atlas finds
  // the map already unrolled instead of starting the whole fetch then.
  const userId = user && user.id != null ? user.id : null;
  useEffect(() => {
    if (userId == null) return;
    const t = setTimeout(prefetchAtlas, 1500);
    return () => clearTimeout(t);
  }, [userId]);

  async function signOut() {
    try {
      await api.logout();
    } catch {
      /* the session is going away on this side regardless */
    }
    clearAtlas(); // the cached map belongs to the account that just left
    setUser(null);
    goToCrumb(-1);
  }

  // Someone who is not an admin has no business on the admin panel, even if
  // they get the view set somehow.
  const resolved = view === 'admin' && !(user && user.role === 'admin') ? 'home' : view;

  // The public demo's front door — everything behind it stays unmounted
  // until the visitor steps through, so the tour starts from a clean deal.
  if (!entered) {
    return (
      <Landing
        onTour={() => {
          markEntered();
          setTourRequested(true);
          setEntered(true);
          setTouring(true);
        }}
        onWander={() => {
          markEntered();
          setTourRequested(false);
          setEntered(true);
        }}
      />
    );
  }

  // Every screen wears the same chrome: the app header above, the tab bar
  // below. The door view adds its fixed ask bar just above the tabs.
  return (
    <div className="curio-root" ref={w.scrollRef} style={{ overflowY: 'auto', height: '100%' }}>
      {isDemo() && !isDemoBuild && <DemoBanner />}
      {touring && <Tour w={w} onDone={() => setTouring(false)} />}
      <div className="wrap">
        <Header w={w} user={user} onSignOut={signOut} />

        {resolved === 'home' && <Home w={w} />}
        {resolved === 'page' && <Page w={w} />}
        {resolved === 'saved' && <Saved w={w} />}
        {resolved === 'map' && <TrailMap w={w} />}
        {resolved === 'atlas' && <Atlas w={w} />}
        {resolved === 'recap' && <Recap w={w} />}
        {resolved === 'quiz' && <Quiz w={w} />}
        {resolved === 'auth' && (
          <Auth
            onAuthed={(u) => {
              clearAtlas(); // never show a map warmed for a previous account
              setUser(u);
              goToCrumb(-1);
            }}
            onCancel={() => goToCrumb(-1)}
          />
        )}
        {resolved === 'settings' &&
          (user ? (
            <Settings
              onDone={() => goToCrumb(-1)}
              onPrefsSaved={w.refreshTopicalSeeds}
              walkedSync={w.walkedSync}
            />
          ) : (
            <div className="panel">
              <h2>Doors in your inbox</h2>
              <p className="sub">Sign in first and this is yours to set.</p>
              <div className="btnrow">
                <button className="btn" onClick={() => setView('auth')}>
                  Sign in
                </button>
              </div>
            </div>
          ))}
        {resolved === 'admin' && <Admin onDone={() => goToCrumb(-1)} />}
      </div>
      <TabBar w={w} signedIn={!!(user && user.id != null)} />
    </div>
  );
}
