import { useEffect, useRef, useState } from 'react';
import Door from '../components/Door.jsx';
import AskBox from '../components/AskBox.jsx';
import LinkedBlurb, { MarkedProse } from '../components/LinkedBlurb.jsx';
import Loading from '../components/Loading.jsx';
import StagedLoading from '../components/StagedLoading.jsx';
import { useReadAloud, SpeakerIcon } from '../components/ReadAloud.jsx';
import Kebab from '../components/Kebab.jsx';
import { getWiki, requestPlate, plateUrl, platesEnabled } from '../api.js';
import Scholar from '../components/Scholar.jsx';
import { LENS_LABELS } from '../hooks/useWander.js';
import { isDemo } from '../demo/demoMode.js';

// ─────────────────────────────────────────────────────────────
// The door view. Its own chrome: a top bar (back · Trail/Atlas pills ·
// the dots menu) instead of the app header, and a fixed ask bar along the
// bottom instead of the tab bar. Between them: title row with the Scholar,
// the prose, thin action pills (Tell me more · Wiki), the Wikipedia panel
// unfolding in place, the lenses, pinned Q&A, and Where to next with the
// first suggestion highlighted as the natural next step.
// ─────────────────────────────────────────────────────────────

// The Wikipedia footnote: fetched after the page lands, shown only when an
// article genuinely matches. Silence is the failure mode — no pill, no error.
function useWikiFootnote(title) {
  const [wiki, setWiki] = useState(null);
  useEffect(() => {
    setWiki(null);
    if (!title) return undefined;
    let stale = false;
    getWiki(title)
      .then((res) => {
        if (!stale && res && res.found) setWiki(res);
      })
      .catch(() => {});
    return () => {
      stale = true;
    };
  }, [title]);
  return wiki;
}

// The door's plate: an engraving fetched lazily by the server from a free
// image API and cached there forever. Session memory of what's settled —
// 'no' for failed/deferred titles, the key for ready ones — so back-nav
// renders instantly and a hopeless title isn't re-asked every visit.
// 'retry' is deliberately not remembered: the next visit gets another go.
const platesSettled = new Map();

// Doors the Scholar has already performed his entrance on, so back-nav gets
// the breathing idle rather than the whole act again. Session-scoped.
const scholarSeen = new Set();

function usePlate(title, enabled) {
  const [plate, setPlate] = useState(null);
  useEffect(() => {
    setPlate(null);
    if (!title || !enabled || isDemo()) return undefined;
    const known = platesSettled.get(title);
    if (known) {
      if (known !== 'no') setPlate({ title, key: known });
      return undefined;
    }
    let stale = false;
    let timer = null;
    const ask = (triesLeft) => {
      requestPlate(title)
        .then((res) => {
          if (!res) return;
          if (res.status === 'ok' && res.key) {
            platesSettled.set(title, res.key);
            if (!stale) setPlate({ title, key: res.key });
          } else if (res.status === 'failed' || res.status === 'later') {
            platesSettled.set(title, 'no');
          } else if (res.status === 'retry' && triesLeft > 0 && !stale) {
            // Still on the press (one fetch at a time, a slow free tier):
            // ask again quietly while the reader is on the page, so waiting
            // actually pays off.
            timer = setTimeout(() => ask(triesLeft - 1), 18000);
          }
        })
        .catch(() => {});
    };
    ask(3);
    return () => {
      stale = true;
      if (timer) clearTimeout(timer);
    };
  }, [title, enabled]);
  return plate;
}

// Its own component so each new plate carries its own developed flag — a
// remount (keyed on the plate key) re-plays the ink reveal, a re-render of
// the page around it doesn't.
function Plate({ plateKey }) {
  const [developed, setDeveloped] = useState(false);
  return (
    <figure className={'plate' + (developed ? ' developed' : '')} aria-hidden="true">
      <img src={plateUrl(plateKey)} alt="" onLoad={() => setDeveloped(true)} />
    </figure>
  );
}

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

function BackIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M15 5l-7 7 7 7" />
    </svg>
  );
}

function ChevronIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M6 9.5 12 15.5 18 9.5" />
    </svg>
  );
}

function BookIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M4 5a2 2 0 0 1 2-2h14v16H6a2 2 0 0 0-2 2zM4 21a2 2 0 0 0 2 2h14v-4" />
    </svg>
  );
}

function OutIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M7 17 17 7M9 7h8v8" />
    </svg>
  );
}

function TrailIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M5 20c7 0 1.5-7.5 8.5-7.5S18 5 19 4" strokeDasharray="3.2 3" />
      <circle cx="5" cy="20" r="1.6" fill="currentColor" stroke="none" />
      <circle cx="19" cy="4" r="1.6" fill="currentColor" stroke="none" />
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

function ShareIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M12 3v13M8 6.5 12 3l4 3.5M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7" />
    </svg>
  );
}

function DotsIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" stroke="none">
      <circle cx="5" cy="12" r="1.7" />
      <circle cx="12" cy="12" r="1.7" />
      <circle cx="19" cy="12" r="1.7" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M4.5 12.5 10 18 19.5 7" />
    </svg>
  );
}

function TurnIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1" />
      <path d="M20.5 2.5v4h-4" />
    </svg>
  );
}

// The lenses: the same page, turned. Ids are the API contract; this wording
// is the product's.
const LENSES = [
  { id: 'argument', label: 'The argument', hint: 'who disagrees, and why', busy: 'Finding the dispute…' },
  { id: 'person', label: 'The person', hint: 'whose story this is', busy: 'Finding the person…' },
  { id: 'zoom', label: 'Zoom out', hint: 'the bigger picture', busy: 'Zooming out…' },
];

function BookmarkIcon({ filled }) {
  return (
    <svg viewBox="0 0 24 24" fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="2">
      <path d="M6 3h12a1 1 0 0 1 1 1v16l-7-4-7 4V4a1 1 0 0 1 1-1z" />
    </svg>
  );
}

export default function Page({ w }) {
  const {
    current,
    trail,
    loading,
    error,
    isSaved,
    toggleSave,
    tellMore,
    moreLoading,
    activeLens,
    qaLoading,
    followQ,
    setFollowQ,
    askFollowUp,
    openPage,
    closeWander,
    visitedRef,
    pendingDoor,
    streamingBlurb,
    streamStatus,
    streamingMore,
    streamingQa,
    sharePage,
    shareState,
    signedIn,
    startFresh,
    doorsLoading,
    doorsError,
    shufflePageDoors,
    setView,
    goToCrumb,
  } = w;

  const wiki = useWikiFootnote(current && !loading ? current.title : '');
  const [wikiOpen, setWikiOpen] = useState(false);
  // A new door folds the panel back up.
  const pageTitle = current ? current.title : '';
  useEffect(() => setWikiOpen(false), [pageTitle]);

  // The admin switch: off means no slot, no requests, nothing else changed.
  const platesOn = platesEnabled();
  const plate = usePlate(current && !loading ? current.title : '', signedIn && platesOn);

  // Whether the Scholar has already performed on this door — decided once
  // per door (ref-guarded against re-renders) so revisits get stillness.
  const scholarKey = current ? current.nodeId ?? current.title : null;
  const scholarRef = useRef({ key: undefined, still: false });
  if (scholarRef.current.key !== scholarKey) {
    scholarRef.current = { key: scholarKey, still: scholarSeen.has(scholarKey) };
    if (scholarKey != null) scholarSeen.add(scholarKey);
  }

  const read = useReadAloud({
    title: current ? current.title : '',
    texts: current ? [current.blurb, ...(current.more || [])] : [],
  });

  const more = (current && current.more) || [];
  const buttons = (current && current.buttons) || [];
  const trailCount = visitedRef.current.length;

  // The top bar rides every state of the view — while a page streams in,
  // the way back is already there.
  const topbar = (
    <div className="pagebar">
      <button
        className="pbtn"
        aria-label="Back"
        title="Back"
        onClick={() => goToCrumb(trail.length - 2)}
      >
        <BackIcon />
      </button>
      <nav aria-label="Sections">
        <button className="ppill" onClick={() => setView('map')}>
          <TrailIcon />
          Trail{trailCount ? <> · <b>{trailCount}</b></> : ''}
        </button>
        <button className="ppill" onClick={() => (signedIn ? setView('atlas') : setView('auth'))}>
          <MapIcon />
          Atlas
        </button>
      </nav>
      {current && !loading ? (
        <Kebab
          buttonClass="pbtn"
          buttonTitle="Page actions"
          buttonContent={shareState === 'copied' ? <CheckIcon /> : <DotsIcon />}
          items={[
            {
              key: 'save',
              icon: <BookmarkIcon filled={isSaved} />,
              label: isSaved ? 'Remove from saved' : 'Save this page',
              onClick: toggleSave,
            },
            read.supported && {
              key: 'listen',
              icon: <SpeakerIcon />,
              label: read.speaking ? 'Stop reading' : 'Read aloud',
              onClick: read.toggle,
            },
            // A demo share would mint a link to nowhere; the item hides
            // rather than failing politely.
            signedIn &&
            !isDemo() && {
              key: 'share',
              icon: <ShareIcon />,
              label: shareState === 'busy' ? 'Sharing…' : 'Share a link',
              disabled: shareState !== 'idle',
              onClick: sharePage,
            },
          ]}
        />
      ) : (
        <span className="pbtn" style={{ visibility: 'hidden' }} aria-hidden="true" />
      )}
    </div>
  );

  return (
    <div className="page">
      {topbar}
      {loading ? (
        streamingBlurb ? (
          // The blurb is arriving — show it under the provisional title.
          // Buttons appear when the full page lands.
          <div className="page-skeleton">
            {/* The same title-row the landed page uses, Scholar in the
                same seat at the same size — so when the real page arrives
                nothing jumps, nothing shoves. He reads along, still (no
                entrance; the performance waits for the directed mood). */}
            <div className="title-row">
              {pendingDoor && (
                <h2 className="ghost-title">
                  {pendingDoor.surprise ? 'Somewhere unexpected…' : pendingDoor.label}
                </h2>
              )}
              <span className="title-scholar">
                <Scholar size={88} mood="curious" still />
              </span>
            </div>
            <p className="blurb streaming">{streamingBlurb}</p>
          </div>
        ) : (
          <StagedLoading door={pendingDoor} status={streamStatus} trailPages={visitedRef.current} />
        )
      ) : error ? (
        <div className="errline">
          {error.quota ? (
            error.message
          ) : (
            <>
              That door didn't open.
              <button onClick={() => openPage(error.label, error.type, error.resetTo, error.surprise)}>
                Try again
              </button>
            </>
          )}
        </div>
      ) : current ? (
        <>
          <div className="title-row">
            <h2>{current.title}</h2>
            {/* The Scholar's own seat: right of the title, above the
                prose, performing the mood the page call directed. */}
            <span className="title-scholar">
              <Scholar
                key={scholarKey}
                mood={current.mood}
                move={current.move}
                realm={current.realm}
                size={88}
                still={scholarRef.current.still}
              />
            </span>
          </div>
          {/* The plate floats at the prose's right shoulder; the slot is
              reserved whenever a plate could arrive, so an image
              populating never shifts the text — it develops into ground
              that was always there. */}
          {signedIn && !isDemo() && platesOn && (
            <span className="plate-slot">
              {plate && plate.title === current.title && (
                <Plate key={plate.key} plateKey={plate.key} />
              )}
            </span>
          )}
          <LinkedBlurb text={current.blurb} terms={current.terms} onOpen={(t) => openPage(t, 'topic')} />
          {more.map((m, i) => {
            // A lens paragraph is stored with its angle's name as a first
            // line ("The person:\n…"); drawn here as a small label over the
            // prose rather than as part of it.
            const led = /^([^\n[\]]{2,40}):\n/.exec(m);
            return (
              <MarkedProse
                className="blurb deeper"
                key={i}
                lead={led ? led[1] : null}
                text={led ? m.slice(led[0].length) : m}
                onOpen={(t) => openPage(t, 'topic')}
              />
            );
          })}
          {streamingMore !== null && (
            <MarkedProse
              className="blurb deeper streaming"
              lead={LENS_LABELS[activeLens] || null}
              text={streamingMore || '…'}
              onOpen={(t) => openPage(t, 'topic')}
            />
          )}

          {/* The action row: going deeper and the grounding check, as thin
              pills. The Wiki pill only exists when an article matched. */}
          <div className="pillrow">
            <button
              className="tpill gold more-inline"
              disabled={moreLoading || streamingMore !== null}
              onClick={() => tellMore()}
            >
              {moreLoading && activeLens === 'more' ? 'going deeper…' : 'Tell me more'}
              <span className="chev">
                <ChevronIcon />
              </span>
            </button>
            {wiki && (
              <button
                className={'tpill wiki-toggle' + (wikiOpen ? ' open' : '')}
                aria-expanded={wikiOpen}
                onClick={() => setWikiOpen((o) => !o)}
              >
                <span className="bicon">
                  <BookIcon />
                </span>
                Wiki
                <span className="chev">
                  <ChevronIcon />
                </span>
              </button>
            )}
          </div>
          {/* The Wikipedia panel unfolds in place; content below slides
              down. The fold animates its height (reduced motion: it just
              opens), and the collapsed panel goes invisible so nothing in
              it can take focus. */}
          {wiki && (
            <div className={'wiki-fold' + (wikiOpen ? ' open' : '')}>
              <div className="wiki-fold-in">
                <section className="wiki-card">
                  <div className="wiki-drop">
                    <div className="wiki-ey">From Wikipedia</div>
                    <h3 className="wiki-title">{wiki.title}</h3>
                    <p className="wiki-extract">{wiki.extract}</p>
                    {wiki.url && (
                      <a className="wiki-link" href={wiki.url} target="_blank" rel="noopener noreferrer">
                        Read the full article
                        <OutIcon />
                      </a>
                    )}
                  </div>
                </section>
              </div>
            </div>
          )}

          <div className="lens-group">
            <div className="lens-head">
              <TurnIcon />
              <span className="lens-title">See it another way</span>
            </div>
            <div className="lens-row">
              {LENSES.map((l) => (
                <button
                  key={l.id}
                  className="lens"
                  data-lens={l.id}
                  disabled={moreLoading}
                  title={l.hint}
                  onClick={() => tellMore(l.id)}
                >
                  <span className="lens-word">
                    {moreLoading && activeLens === l.id ? l.busy : l.label}
                  </span>
                </button>
              ))}
            </div>
          </div>

          {((current.qa || []).length > 0 || qaLoading) && (
            <div className="qa-list">
              {(current.qa || []).map((x, i) => (
                <div className="qa" key={i}>
                  <p className="q">{x.q}</p>
                  <MarkedProse className="a" text={x.a} onOpen={(t) => openPage(t, 'topic')} />
                </div>
              ))}
              {streamingQa && (
                <div className="qa">
                  <p className="q">{streamingQa.q}</p>
                  {streamingQa.a ? (
                    <MarkedProse
                      className="a streaming"
                      text={streamingQa.a}
                      onOpen={(t) => openPage(t, 'topic')}
                    />
                  ) : (
                    <Loading style={{ padding: '10px 2px' }}>Thinking it over…</Loading>
                  )}
                </div>
              )}
            </div>
          )}

          {/* Where to next: the first suggestion highlighted as the natural
              next step, the rest as compact tiles. The same shuffle the home
              hand has, scoped to this page. */}
          <div className="next-head">
            <h3>Where to next?</h3>
            <button
              className="pbtn"
              disabled={doorsLoading}
              onClick={shufflePageDoors}
              aria-label="Shuffle next doors"
              title="Deal different doors for this page"
            >
              <ShuffleIcon />
            </button>
          </div>
          {doorsError && (
            <div className="foot" style={{ textAlign: 'left', margin: '0 0 10px' }}>
              {doorsError}
            </div>
          )}
          <div className="doors next-grid">
            {/* Keyed by label so a shuffled-in hand fades in door by door
                while the fresh-start card below holds still. */}
            {buttons.map((b, i) => (
              <Door
                key={b.label}
                label={b.label}
                type={b.type}
                variant={i === 0 ? 'next-hero wide' : i >= 3 ? 'compact wide' : 'compact'}
                tint={i === 0 ? 't-gold' : undefined}
                eyebrow={i === 0 ? 'The natural next step' : undefined}
                onClick={() => openPage(b.label, b.type)}
              />
            ))}
            {/* The quick way out, dealt as the hand's last card: drop this
                thread entirely and go home to a brand-new set of doors. */}
            <Door
              wild
              variant="compact wide"
              topic="Fresh start"
              label="← Start a fresh wander"
              onClick={startFresh}
            />
          </div>
          {visitedRef.current.length >= 3 ? (
            <div className="close-row">
              <button className="close-wander" onClick={closeWander}>
                ✦ Close the wander
              </button>
              <div className="foot" style={{ marginTop: 10 }}>
                Generated live
              </div>
            </div>
          ) : (
            <div className="foot">Generated live</div>
          )}

          {/* The ask bar: fixed along the bottom, always in reach. */}
          <div className="askbar">
            <div className="askbar-inner">
              <AskBox
                round
                value={followQ}
                onChange={setFollowQ}
                onSubmit={askFollowUp}
                placeholder="Ask your own question"
                action="Ask"
                disabled={qaLoading}
              />
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
