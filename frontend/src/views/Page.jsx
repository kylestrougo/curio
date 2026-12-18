import { useEffect, useLayoutEffect, useRef, useState } from 'react';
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

// The Wikipedia footnote: fetched after the page lands, shown only when an
// article genuinely matches. Silence is the failure mode — no card, no error.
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

function ChevronIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
      <path d="M6 9.5 12 15.5 18 9.5" />
    </svg>
  );
}

// Collapsed to one quiet line by default; the extract unfolds on tap. The
// link out to the article is deliberately not rendered for now (the payload
// still carries `url` so it can come back).
function WikiCard({ wiki }) {
  const [open, setOpen] = useState(false);
  const lineRef = useRef(null);

  // The row must stay on one line without truncation, whatever the title's
  // length: shrink the font until the text fits (CSS can't size to content).
  // Re-measured when the web fonts finish loading (the swap changes the
  // text's width — measuring only at mount is how titles got clipped) and
  // whenever the row's width changes. If even 8px can't hold it, wrapping
  // beats clipping.
  useLayoutEffect(() => {
    const el = lineRef.current;
    if (!el) return undefined;
    const fit = () => {
      el.style.fontSize = '';
      el.style.whiteSpace = '';
      if (el.scrollWidth <= el.clientWidth) return;
      const base = parseFloat(getComputedStyle(el).fontSize);
      const size = (base * el.clientWidth) / el.scrollWidth - 0.3;
      if (size >= 8) {
        el.style.fontSize = size.toFixed(2) + 'px';
      } else {
        el.style.fontSize = '11px';
        el.style.whiteSpace = 'normal';
      }
    };
    fit();
    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(fit).catch(() => {});
    }
    let ro;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(fit);
      ro.observe(el.parentElement || el);
    }
    return () => {
      if (ro) ro.disconnect();
    };
  }, [wiki.title]);

  return (
    <div className={'wiki-card' + (open ? ' open' : '')}>
      <button className="wiki-toggle" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="wiki-line" ref={lineRef}>
          Similar article from Wikipedia: <strong>{wiki.title}</strong>
        </span>
        <span className="wiki-chev">
          <ChevronIcon />
        </span>
      </button>
      {open && (
        <div className="wiki-drop">
          {wiki.thumb && <img className="wiki-thumb" src={wiki.thumb} alt="" loading="lazy" />}
          <p className="wiki-extract">{wiki.extract}</p>
        </div>
      )}
    </div>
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
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
      <path d="M20.5 12a8.5 8.5 0 1 1-2.6-6.1" />
      <path d="M20.5 2.5v4h-4" />
    </svg>
  );
}

function ScalesIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <path d="M12 4v16M8 20h8M5 7h14" />
      <path d="M5 7l-2.6 5.5a2.9 2.9 0 0 0 5.2 0z" />
      <path d="M19 7l-2.6 5.5a2.9 2.9 0 0 0 5.2 0z" />
    </svg>
  );
}

function PersonIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="12" cy="7.5" r="3.5" />
      <path d="M5 20.5a7 7 0 0 1 14 0" />
    </svg>
  );
}

function ZoomOutIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
      <circle cx="11" cy="11" r="6.5" />
      <path d="M8.5 11h5M16 16l4.5 4.5" />
    </svg>
  );
}

// The lenses: the same page, turned. Ids are the API contract; this wording
// is the product's.
const LENSES = [
  {
    id: 'argument',
    label: 'The argument',
    hint: 'who disagrees, and why',
    icon: <ScalesIcon />,
    busy: 'Finding the dispute…',
  },
  {
    id: 'person',
    label: 'The person',
    hint: 'whose story this is',
    icon: <PersonIcon />,
    busy: 'Finding the person…',
  },
  {
    id: 'zoom',
    label: 'Zoom out',
    hint: 'the bigger picture',
    icon: <ZoomOutIcon />,
    busy: 'Zooming out…',
  },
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
  } = w;

  const wiki = useWikiFootnote(current && !loading ? current.title : '');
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

  // The quiet way deeper: a link that ends the prose, not a button below it.
  // Hidden while a deeper paragraph is streaming in — it reappears at the end
  // of the new last paragraph when the stream settles.
  const more = (current && current.more) || [];
  const moreTail =
    streamingMore !== null ? null : (
      <button className="more-inline" disabled={moreLoading} onClick={() => tellMore()}>
        {moreLoading && activeLens === 'more' ? 'going deeper…' : 'Tell me more'}
      </button>
    );

  return (
    <div className="page">
      {loading ? (
        streamingBlurb ? (
          // The blurb is arriving — show it under the provisional title.
          // Buttons appear when the full page lands.
          <div className="page-skeleton">
            {/* He reads along as the words funnel in — still (no entrance;
                the performance waits for the landed page's directed mood),
                breathing, blinking over the growing text. */}
            <span className="mascot-perch">
              <Scholar size={48} mood="curious" still />
            </span>
            {pendingDoor && (
              <h2 className="ghost-title">
                {pendingDoor.surprise ? 'Somewhere unexpected…' : pendingDoor.label}
              </h2>
            )}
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
            <Kebab
              buttonClass={'listen' + (read.speaking || shareState === 'copied' ? ' on' : '')}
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
          </div>
          {/* The plate slot floats at the prose's right shoulder — out of
              the title's way entirely (the dots button keeps its corner) —
              and is reserved whenever a plate could arrive, so an image
              populating never shifts the text: it develops into ground
              that was always there. The Scholar stands at its corner,
              performing the mood the page call directed. */}
          {signedIn && !isDemo() && platesOn ? (
            <span className="plate-slot">
              {plate && plate.title === current.title && (
                <Plate key={plate.key} plateKey={plate.key} />
              )}
              <span className="plate-scholar">
                <Scholar
                  key={scholarKey}
                  mood={current.mood}
                  move={current.move}
                  realm={current.realm}
                  size={42}
                  still={scholarRef.current.still}
                />
              </span>
            </span>
          ) : (
            // Plates off: the Scholar keeps a smaller perch of his own so
            // turning the images off costs nothing else.
            <span className="mascot-perch">
              <Scholar
                key={scholarKey}
                mood={current.mood}
                move={current.move}
                realm={current.realm}
                size={48}
                still={scholarRef.current.still}
              />
            </span>
          )}
          <LinkedBlurb
            text={current.blurb}
            terms={current.terms}
            onOpen={(t) => openPage(t, 'topic')}
            tail={more.length === 0 ? moreTail : null}
          />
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
                tail={i === more.length - 1 ? moreTail : null}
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
          <div className="lens-group">
            <div className="lens-head">
              <TurnIcon />
              <span className="lens-title">Another angle</span>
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
                  <span className="lens-top">
                    {l.icon}
                    <span className="lens-word">
                      {moreLoading && activeLens === l.id ? l.busy : l.label}
                    </span>
                  </span>
                  <span className="lens-hint">{l.hint}</span>
                </button>
              ))}
            </div>
            <div className="lens-ask">
              <AskBox
                value={followQ}
                onChange={setFollowQ}
                onSubmit={askFollowUp}
                placeholder="…or ask your own question"
                action="Ask"
                disabled={qaLoading}
              />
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
          {wiki && <WikiCard key={wiki.title} wiki={wiki} />}
          {/* The same shuffle the home hand has, scoped to this page: one
              generation swaps these doors for fresh ones grown from the same
              subject. The wildcard "fresh start" door below never shuffles. */}
          <div className="doors-row">
            <div className="next-label" style={{ margin: 0 }}>
              Where to next?
            </div>
            <button
              className="shuffle"
              disabled={doorsLoading}
              onClick={shufflePageDoors}
              title="Deal different doors for this page"
            >
              <ShuffleIcon />
              {doorsLoading ? 'Dealing…' : 'Shuffle'}
            </button>
          </div>
          {doorsError && (
            <div className="foot" style={{ textAlign: 'left', margin: '0 0 10px' }}>
              {doorsError}
            </div>
          )}
          <div className="doors">
            {/* Keyed by label so a shuffled-in hand fades in door by door
                while the fresh-start card below holds still. */}
            {(current.buttons || []).map((b) => (
              <Door key={b.label} label={b.label} type={b.type} onClick={() => openPage(b.label, b.type)} />
            ))}
            {/* The quick way out, dealt as the hand's last card: drop this
                thread entirely and go home to a brand-new set of doors.
                Unlike "Close the wander" below, no recap — a fresh start.
                Set apart from the doors above it: a back-out, right-aligned
                with its arrow pointing the way. */}
            <Door wild kindLabel="Fresh start" label="← Start a fresh wander" onClick={startFresh} />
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
        </>
      ) : null}
    </div>
  );
}
