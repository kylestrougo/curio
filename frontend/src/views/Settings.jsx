import { useEffect, useRef, useState } from 'react';
import * as api from '../api.js';
import Loading from '../components/Loading.jsx';
import {
  getThemeChoice,
  setThemeChoice,
  FONT_SIZES,
  getFontSizeChoice,
  setFontSizeChoice,
} from '../theme.js';
import { isDemo, startDemo } from '../demo/demoMode.js';
import Scholar, { mascotOn, setMascotOn } from '../components/Scholar.jsx';

// The guided tour, from inside the real app: flips into demo mode (sample
// content, separate storage, nothing touching this account) and reloads.
// Hidden while already in the demo — a demo inside the demo helps nobody.
function DemoTour() {
  if (isDemo()) return null;
  return (
    <div className="field">
      <span className="flabel">The tour</span>
      <div className="btnrow" style={{ marginTop: 6 }}>
        <button type="button" className="btn ghost" onClick={() => startDemo()}>
          Watch the demo tour
        </button>
      </div>
      <p className="fhelp">
        A guided walkthrough on sample content — your wanders and settings stay untouched.
      </p>
    </div>
  );
}

// The stored ids predate the plain names (dark is the old Lamplight), so
// they stay as they are — a renamed id would forget every device's choice.
const THEMES = [
  ['light', 'Light'],
  ['lamplight', 'Dark'],
  ['auto', 'Auto'],
];

// Appearance is per-device (localStorage, applied instantly) — unlike the
// email prefs below, nothing here talks to the server.
function Appearance() {
  const [theme, setTheme] = useState(getThemeChoice());
  function choose(t) {
    setTheme(t);
    setThemeChoice(t);
  }
  return (
    <div className="field">
      <span className="flabel" id="curio-theme-label">
        Appearance
      </span>
      <div className="theme-row" role="radiogroup" aria-labelledby="curio-theme-label">
        {THEMES.map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={'rchip' + (theme === id ? ' on' : '')}
            role="radio"
            aria-checked={theme === id}
            onClick={() => choose(id)}
          >
            {label}
          </button>
        ))}
      </div>
      <p className="fhelp">Auto follows your device.</p>
    </div>
  );
}

// Same per-device rail as the theme: the chips change the type instantly, so
// the setting is its own preview — the words grow as you tap.
function TextSize() {
  const [size, setSize] = useState(getFontSizeChoice());
  function choose(s) {
    setSize(s);
    setFontSizeChoice(s);
  }
  return (
    <div className="field">
      <span className="flabel" id="curio-fontsize-label">
        Text size
      </span>
      <div className="theme-row" role="radiogroup" aria-labelledby="curio-fontsize-label">
        {FONT_SIZES.map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={'rchip' + (size === id ? ' on' : '')}
            role="radio"
            aria-checked={size === id}
            onClick={() => choose(id)}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}

// The Scholar's off switch — per-device like the theme. The chip row is its
// own preview: he appears beside it while he's on.
function Mascot() {
  const [on, setOn] = useState(mascotOn());
  function choose(v) {
    setOn(v);
    setMascotOn(v);
  }
  return (
    <div className="field">
      <span className="flabel" id="curio-mascot-label">
        The scholar
      </span>
      <div className="theme-row" role="radiogroup" aria-labelledby="curio-mascot-label">
        {[
          [true, 'On'],
          [false, 'Off'],
        ].map(([v, label]) => (
          <button
            key={label}
            type="button"
            className={'rchip' + (on === v ? ' on' : '')}
            role="radio"
            aria-checked={on === v}
            onClick={() => choose(v)}
          >
            {label}
          </button>
        ))}
        {on && (
          <span className="mascot-perch" style={{ float: 'none', margin: '0 0 0 6px' }}>
            <Scholar size={40} mood="curious" still />
          </span>
        )}
      </div>
      <p className="fhelp">The little fellow who reads along with you.</p>
    </div>
  );
}

const DEFAULTS = {
  enabled: true,
  topics: [],
  wildcard: true,
  sendHour: 20,
  frequency: 'daily',
};

function hourLabel(h) {
  const suffix = h < 12 ? 'am' : 'pm';
  const twelve = h % 12 === 0 ? 12 : h % 12;
  return `${String(h).padStart(2, '0')}:00 — ${twelve}${suffix}`;
}

// The browser's IANA timezone, so "send around 11pm" means the user's 11pm.
// Sent silently with every save; the server validates and falls back to its
// configured default when this comes back empty.
function browserTimezone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  } catch {
    return '';
  }
}

// Server-side clamps, mirrored so the editor never promises what a save
// would silently trim (email_.py caps topics at 15 entries of 80 chars).
const MAX_TOPICS = 15;
const MAX_TOPIC_CHARS = 80;

// The PUT body for a given prefs state — also the shape we diff to decide
// whether anything is actually unsaved.
function bodyFor(prefs, topics) {
  return {
    enabled: !!prefs.enabled,
    topics,
    wildcard: !!prefs.wildcard,
    sendHour: Number(prefs.sendHour),
    frequency: prefs.frequency,
    timezone: browserTimezone(),
  };
}

const AUTOSAVE_DELAY = 1000;

// One plain sentence on whether the server's opened-door history reached
// this browser — the filter that keeps already-read doors off home. Shown
// under the build stamp so a screenshot of Settings answers both "which
// app?" and "is the memory fed?". Null (still fetching, demo, signed out)
// shows nothing.
function historyLine(walkedSync) {
  if (!walkedSync) return null;
  return (
    <p className="note">
      {walkedSync.ok
        ? `Door history synced — ${walkedSync.count} opened ${
            walkedSync.count === 1 ? 'door' : 'doors'
          } on file.`
        : 'Door history unreachable — opened doors may repeat. Was the backend restarted after the last update?'}
    </p>
  );
}

export default function Settings({ onDone, onPrefsSaved, walkedSync }) {
  const [prefs, setPrefs] = useState(null);
  const [draft, setDraft] = useState(''); // the tag being typed
  const [status, setStatus] = useState(null); // {kind:'bad'|'good', text}

  // Autosave plumbing. savedRef holds the last server-acknowledged body;
  // anything that differs from it is unsaved and gets flushed after a quiet
  // second. seqRef makes the latest save win — a slow, stale response must
  // never overwrite state from a newer edit.
  const savedRef = useRef(null);
  const timerRef = useRef(null);
  const seqRef = useRef(0);

  useEffect(() => {
    let live = true;
    api
      .getEmailPrefs()
      .then((r) => {
        if (!live) return;
        const p = { ...DEFAULTS, ...(r.prefs || r) };
        p.topics = Array.isArray(p.topics) ? p.topics : [];
        savedRef.current = bodyFor(p, p.topics);
        setPrefs(p);
      })
      .catch((e) => {
        if (!live) return;
        setPrefs({ ...DEFAULTS });
        setStatus({ kind: 'bad', text: e.message || "Couldn't read your preferences." });
      });
    return () => {
      live = false;
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  async function doSave(current) {
    const body = bodyFor(current, [...current.topics]);
    const sentJson = JSON.stringify(body);
    const seq = ++seqRef.current;
    const topicsBefore = JSON.stringify(savedRef.current ? savedRef.current.topics : null);
    setStatus({ kind: 'good', text: 'Saving…' });
    try {
      const r = await api.putEmailPrefs(body);
      if (seq !== seqRef.current) return; // a newer save is in charge now
      // The server echoes what it stored (it clamps the hour and the frequency).
      const stored = r && 'enabled' in r ? r : body;
      savedRef.current = bodyFor(stored, Array.isArray(stored.topics) ? stored.topics : body.topics);
      // Apply the echo only if the user hasn't edited since this save left —
      // otherwise keep their newer state, which the dirty-check will re-save.
      setPrefs((p) =>
        JSON.stringify(bodyFor(p, p.topics)) === sentJson ? { ...p, ...stored } : p
      );
      setStatus({ kind: 'good', text: 'Saved.' });
      // Regenerating the home row costs a real generation — only worth it
      // when the interests themselves changed, not for hour/wildcard tweaks.
      if (onPrefsSaved && JSON.stringify(savedRef.current.topics) !== topicsBefore) {
        onPrefsSaved();
      }
    } catch (e) {
      if (seq !== seqRef.current) return;
      // Prefs stay dirty; the next edit (or leaving the page) retries.
      setStatus({ kind: 'bad', text: e.message || "That didn't save." });
    }
  }

  // Any settings change settles into a save after a quiet moment. Typing in
  // the tag input edits `draft`, not `prefs`, so keystrokes never land here —
  // only committed tags and toggles do.
  useEffect(() => {
    if (!prefs || savedRef.current == null) return;
    const dirty =
      JSON.stringify(bodyFor(prefs, prefs.topics)) !== JSON.stringify(savedRef.current);
    if (!dirty) return;
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => doSave(prefs), AUTOSAVE_DELAY);
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, [prefs]);

  function set(key, value) {
    setPrefs((p) => ({ ...p, [key]: value }));
  }

  function addTopic() {
    const t = draft.trim().slice(0, MAX_TOPIC_CHARS);
    if (!t || !prefs) return;
    if (prefs.topics.length >= MAX_TOPICS) return;
    // Case-insensitive dedupe: "Old Maps" and "old maps" are one interest.
    if (prefs.topics.some((x) => x.toLowerCase() === t.toLowerCase())) {
      setDraft('');
      return;
    }
    set('topics', [...prefs.topics, t]);
    setDraft('');
  }

  function removeTopic(topic) {
    set('topics', prefs.topics.filter((t) => t !== topic));
  }

  // Leaving the page: a typed-but-unadded tag still counts — losing it on
  // the way out is the kind of thing that teaches people to distrust forms.
  // Fold it in and flush any unsaved state right now; the request outlives
  // the unmount.
  function leave() {
    if (prefs) {
      const pending = draft.trim();
      const topics = [...prefs.topics];
      if (
        pending &&
        topics.length < MAX_TOPICS &&
        !topics.some((x) => x.toLowerCase() === pending.toLowerCase())
      ) {
        topics.push(pending.slice(0, MAX_TOPIC_CHARS));
      }
      const final = { ...prefs, topics };
      if (
        savedRef.current == null ||
        JSON.stringify(bodyFor(final, topics)) !== JSON.stringify(savedRef.current)
      ) {
        if (timerRef.current) clearTimeout(timerRef.current);
        doSave(final);
      }
    }
    onDone();
  }

  if (!prefs) {
    return (
      <div className="panel">
        <h2>Settings</h2>
        <Appearance />
        <TextSize />
        <h3>Doors in your inbox</h3>
        <Loading>Fetching your preferences…</Loading>
        <p className="note">Build {__BUILD_STAMP__}</p>
        {historyLine(walkedSync)}
      </div>
    );
  }

  return (
    <div className="panel">
      <h2>Settings</h2>
      <Appearance />
      <TextSize />
      <Mascot />
      <DemoTour />
      <h3>Doors in your inbox</h3>
      <p className="sub">
        A few doors in your inbox each evening. Save interests below to steer them.
      </p>

      {status && <p className={'formnote ' + (status.kind === 'good' ? 'good' : 'bad')}>{status.text}</p>}

      <label className="check">
        <input
          type="checkbox"
          checked={!!prefs.enabled}
          onChange={(e) => set('enabled', e.target.checked)}
        />
        <span className="ctext">Send me doors</span>
      </label>

      <div className="field" data-tour="interests">
        <label className="flabel" htmlFor="curio-topic-input">
          Things you're curious about
        </label>
        {prefs.topics.length > 0 && (
          <div className="tag-row">
            {prefs.topics.map((t) => (
              <span className="tag" key={t}>
                {t}
                <button
                  type="button"
                  className="tag-x"
                  onClick={() => removeTopic(t)}
                  aria-label={`Remove ${t}`}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
        <div className="tag-add">
          <input
            id="curio-topic-input"
            className="finput"
            type="text"
            value={draft}
            maxLength={MAX_TOPIC_CHARS}
            disabled={prefs.topics.length >= MAX_TOPICS}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                addTopic();
              }
            }}
            placeholder={
              prefs.topics.length >= MAX_TOPICS
                ? 'That is plenty — remove one to add another.'
                : prefs.topics.length
                  ? 'Add another…'
                  : 'e.g. deep sea biology'
            }
          />
          <button
            type="button"
            className="btn ghost tag-add-btn"
            onClick={addTopic}
            disabled={!draft.trim() || prefs.topics.length >= MAX_TOPICS}
          >
            Add
          </button>
        </div>
        <p className="fhelp">Leave it empty and Curio ranges widely on its own.</p>
      </div>

      <label className="check">
        <input
          type="checkbox"
          checked={!!prefs.wildcard}
          onChange={(e) => set('wildcard', e.target.checked)}
        />
        <span className="ctext">Include one wildcard door</span>
      </label>

      <div className="frow">
        <div className="field">
          <label className="flabel" htmlFor="curio-hour">
            Send around
          </label>
          <select
            id="curio-hour"
            className="finput"
            value={String(prefs.sendHour)}
            onChange={(e) => set('sendHour', Number(e.target.value))}
          >
            {Array.from({ length: 24 }, (_, h) => (
              <option key={h} value={String(h)}>
                {hourLabel(h)}
              </option>
            ))}
          </select>
          {browserTimezone() && <p className="fhelp">In your local time ({browserTimezone()}).</p>}
        </div>
        <div className="field">
          <label className="flabel" htmlFor="curio-freq">
            How often
          </label>
          <select
            id="curio-freq"
            className="finput"
            value={prefs.frequency}
            onChange={(e) => set('frequency', e.target.value)}
          >
            <option value="daily">Every day</option>
            <option value="weekdays">Weekdays</option>
            <option value="weekly">Once a week</option>
          </select>
        </div>
      </div>

      <div className="btnrow">
        <button className="btn ghost" onClick={leave}>
          Back to the doors
        </button>
      </div>
      <p className="fhelp">Changes save themselves — there's nothing to submit.</p>

      <p className="note">One-click unsubscribe in every email. No tracking of any kind.</p>
      {/* Which app is this phone actually running? The one question every
          "is the fix live yet?" conversation needs answered at a glance. */}
      <p className="note">Build {__BUILD_STAMP__}</p>
      {historyLine(walkedSync)}
    </div>
  );
}
