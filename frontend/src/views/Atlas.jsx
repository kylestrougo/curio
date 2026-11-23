import { useEffect, useMemo, useState } from 'react';
import * as api from '../api.js';
import { loadAtlas, peekAtlas } from '../atlasCache.js';
import Door, { KIND_WORD } from '../components/Door.jsx';
import Loading from '../components/Loading.jsx';
import WindingTrail from '../components/WindingTrail.jsx';
import Roam from './Roam.jsx';
import {
  ISLES,
  VIEW_W,
  VIEW_H,
  islePath,
  isleSeed,
  scatterDots,
  tierOf,
  bridgePath,
  nameLines,
} from './atlasWorld.js';

// The atlas: every page ever read, drawn as dots on a fixed world of eight
// territories. The layout never changes — familiarity is the point — and
// unvisited territories sit under fog rather than vanishing, because the
// gaps in a reader's curiosity are as inviting as the trails. Everything
// here is a door: a dot reopens its stored page (no generation, no quota),
// and any territory deals fresh doors drawn from its own domains.
//
// Two ways to look at the same world (geometry in atlasWorld.js):
// - Panorama: everything on one screen, this file.
// - Roam: the same world at territory scale, panned by finger (Roam.jsx).
//
// Hand-rolled SVG like WindingTrail: no chart library, no physics. Each
// island is a seeded wobbly ellipse, so the coastlines look drawn rather
// than stamped but never move between visits.

const MAX_DOTS = 12; // most dots drawn per island on the panorama

function Isle({ entry, onTap }) {
  const isle = ISLES[entry.realm];
  const visited = entry.count > 0;
  const path = useMemo(
    () => islePath(isle.cx, isle.cy, isle.rx, isle.ry, isleSeed(entry.realm)),
    [entry.realm, isle]
  );
  const lines = nameLines(entry.name);
  const labelY = isle.cy - (lines.length > 1 ? 16 : 8);
  const nameTop = labelY - 14;
  const nameBot = labelY + (lines.length - 1) * 15 + 6;
  const dots = useMemo(
    () => (visited ? scatterDots(isle, entry.pages, nameTop, nameBot, MAX_DOTS) : []),
    [visited, isle, entry.pages, nameTop, nameBot]
  );
  // Mini-trails: when a dot's page was opened from another dot on this same
  // island, a faint thread joins them — the island remembers its journeys.
  const threads = useMemo(() => {
    const at = new Map(dots.map((d) => [d.page.id, d]));
    return dots
      .filter((d) => d.page.parentId != null && at.has(d.page.parentId))
      .map((d) => {
        const p = at.get(d.page.parentId);
        return { key: d.page.id, d: `M ${p.x} ${p.y} Q ${(p.x + d.x) / 2 + 4} ${(p.y + d.y) / 2 - 4} ${d.x} ${d.y}` };
      });
  }, [dots]);
  return (
    <g
      className={'isle' + (visited ? ' visited ' + tierOf(entry.count) : ' fog')}
      onClick={() => onTap(entry)}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => e.key === 'Enter' && onTap(entry)}
    >
      <title>
        {entry.name}
        {visited ? ` — ${entry.count} door${entry.count === 1 ? '' : 's'} opened` : ' — unexplored'}
      </title>
      <path className="isle-land" d={path} />
      {lines.map((ln, i) => (
        <text key={i} className="isle-name" x={isle.cx} y={labelY + i * 15}>
          {ln}
        </text>
      ))}
      {visited ? (
        <text className="isle-count" x={isle.cx} y={isle.cy + isle.ry - 14}>
          {entry.count} door{entry.count === 1 ? '' : 's'}
        </text>
      ) : (
        <text className="isle-count unexplored" x={isle.cx} y={isle.cy + isle.ry - 14}>
          unexplored
        </text>
      )}
      {threads.map((t) => (
        <path key={t.key} className="isle-trail" d={t.d} />
      ))}
      {dots.map((d) => (
        <circle key={d.page.id} className={'isle-dot ' + (d.page.kind || 'topic')} cx={d.x} cy={d.y} r="3.2" />
      ))}
    </g>
  );
}

// "computing and networks" -> "Computing and networks" for the region chips.
function capFirst(s) {
  return s ? s[0].toUpperCase() + s.slice(1) : s;
}

// The chip id standing in for "dots not yet filed into a region".
const UNFILED = '__unfiled__';

// One territory, filled: its pages as a meandering dotted field (WindingTrail
// with no edges — every stop stands alone), and doors dealt from its domains.
// The region chips are the granular layer: only regions this user has pages
// in appear; a selected chip filters the trail and narrows the door deal.
function Territory({ entry, onBack, onOpenPage, onOpenDoor }) {
  const [doors, setDoors] = useState([]);
  const [dealing, setDealing] = useState(false);
  const [dealError, setDealError] = useState(null);
  const [region, setRegion] = useState(null); // region id, UNFILED, or null = all

  async function dealDoors() {
    setDealing(true);
    setDealError(null);
    try {
      const exclude = [
        ...entry.pages.slice(0, 20).map((p) => p.title),
        ...doors.map((d) => d.label),
      ];
      const r = await api.generateSeeds({
        count: 4,
        exclude,
        realm: entry.realm,
        region: region && region !== UNFILED ? region : null,
        tries: 3,
      });
      setDoors(r.seeds || []);
    } catch (e) {
      setDealError(e.quota ? e.message : 'No doors came through. Try again in a moment.');
    } finally {
      setDealing(false);
    }
  }

  const regions = entry.regions || [];
  const unfiled = entry.pages.filter((p) => !p.region).length;
  const shown =
    region === UNFILED
      ? entry.pages.filter((p) => !p.region)
      : region
        ? entry.pages.filter((p) => p.region === region)
        : entry.pages;

  // Real parent links: WindingTrail orders by them and draws the dashed fork
  // curves, so journeys through this territory read as trails. A parent that
  // lives on another island — or outside the selected region — simply isn't
  // among these nodes, and the trail's orphan handling treats that page as a
  // fresh start (quietly, here).
  const nodes = shown.map((p) => ({
    nodeId: p.id,
    parentId: p.parentId ?? null,
    kind: p.kind,
    title: p.title,
  }));

  return (
    <div className="territory">
      <div className="terr-back">
        <button className="linkbtn" onClick={onBack}>
          ← Back to the atlas
        </button>
      </div>
      <h2 className="terr-name">{entry.name}</h2>
      <p className="sub">
        {entry.count > 0
          ? `${entry.count} door${entry.count === 1 ? '' : 's'} opened here. Tap one to walk back through it.`
          : 'Nothing opened here yet — this territory is all fog.'}
      </p>

      {(regions.length > 0 || unfiled > 0) && regions.length + (unfiled > 0 ? 1 : 0) > 1 && (
        <div className="region-chips">
          <button
            className={'rchip' + (region === null ? ' on' : '')}
            onClick={() => setRegion(null)}
          >
            All
          </button>
          {regions.map((r) => (
            <button
              key={r.id}
              className={'rchip' + (region === r.id ? ' on' : '')}
              onClick={() => setRegion(region === r.id ? null : r.id)}
            >
              {capFirst(r.name)} ×{r.count}
            </button>
          ))}
          {unfiled > 0 && (
            <button
              className={'rchip' + (region === UNFILED ? ' on' : '')}
              onClick={() => setRegion(region === UNFILED ? null : UNFILED)}
              title="Pages the nightly filing hasn't placed in a region yet"
            >
              Unfiled ×{unfiled}
            </button>
          )}
        </div>
      )}

      <div className="terr-deal">
        <button className="btn" onClick={dealDoors} disabled={dealing}>
          {dealing
            ? 'Finding doors…'
            : region && region !== UNFILED
              ? `✦ Open doors in ${capFirst(region)}`
              : entry.count > 0
                ? '✦ Open new doors here'
                : '✦ Open doors here'}
        </button>
        {dealError && <p className="sub" style={{ marginTop: 8 }}>{dealError}</p>}
      </div>
      {dealing && <Loading>Looking around {entry.name}…</Loading>}
      {!dealing && doors.length > 0 && (
        <div className="doors" style={{ marginBottom: 18 }} key={doors.map((d) => d.label).join('|')}>
          {doors.map((d) => (
            <Door key={d.label} label={d.label} type={d.type} onClick={() => onOpenDoor(d)} />
          ))}
        </div>
      )}

      {shown.length > 0 && (
        <WindingTrail quiet nodes={nodes} onTap={(n) => {
          const page = entry.pages.find((p) => p.id === n.nodeId);
          if (page) onOpenPage(page);
        }} />
      )}
    </div>
  );
}

// The toggle's widget icons: a wide view for Panorama, a compass for Roam.
function PanoramaIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
      <path d="M3 18 9 8l4 6 3-4 5 8z" />
      <circle cx="7.5" cy="5.5" r="1.8" />
    </svg>
  );
}

function CompassIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round">
      <circle cx="12" cy="12" r="9" />
      <path d="m15.5 8.5-2.2 5-4.8 2 2.2-5z" />
    </svg>
  );
}

export default function Atlas({ w }) {
  const { openSaved, openPage } = w;
  // Open on the cached map when there is one, and refresh it quietly behind —
  // the wait for the Pi happens at most once per app load, not per visit.
  const [atlas, setAtlas] = useState(peekAtlas());
  const [error, setError] = useState(null);
  const [territory, setTerritory] = useState(null); // a realm entry, or null for the world
  // Panorama is the default, every visit. Roam is a per-visit choice —
  // deliberately not remembered, so the atlas always opens on the overview.
  const [mode, setMode] = useState('panorama'); // 'panorama' | 'roam'
  const [q, setQ] = useState(''); // panorama keyword search over stored doors

  useEffect(() => {
    let live = true;
    loadAtlas()
      .then((r) => live && setAtlas(r))
      // With a map already on screen, a failed refresh stays silent; the
      // stale map is better company than an error over nothing.
      .catch((e) => live && !peekAtlas() && setError(e));
    return () => {
      live = false;
    };
  }, []);

  if (error) {
    return (
      <div className="panel">
        <h2>Your atlas</h2>
        <p className="sub">
          {error.status === 401
            ? 'Sign in and every door you open starts filling in a map.'
            : 'The atlas didn’t load. Try again in a moment.'}
        </p>
      </div>
    );
  }
  if (!atlas) return <Loading>Unrolling the map…</Loading>;

  if (territory) {
    return (
      <Territory
        entry={territory}
        onBack={() => setTerritory(null)}
        onOpenPage={(p) => openSaved(p)}
        onOpenDoor={(d) => openPage(d.label, d.type || 'topic', true)}
      />
    );
  }

  const toggle = (
    <div className="atlas-toggle" role="tablist" aria-label="Atlas view">
      <button
        role="tab"
        aria-selected={mode === 'panorama'}
        className={mode === 'panorama' ? 'on' : ''}
        onClick={() => setMode('panorama')}
      >
        <PanoramaIcon />
        Panorama
      </button>
      <button
        role="tab"
        aria-selected={mode === 'roam'}
        className={mode === 'roam' ? 'on' : ''}
        onClick={() => setMode('roam')}
      >
        <CompassIcon />
        Roam
      </button>
    </div>
  );

  // Roam wants all the room: the world runs from right under the header's
  // buttons to the bottom of the screen, and the view toggle floats on it.
  if (mode === 'roam') {
    return (
      <div className="atlas atlas-roam">
        <div className="roam-top">{toggle}</div>
        <Roam
          atlas={atlas}
          onOpenPage={(p) => openSaved(p)}
          onOpenTerritory={setTerritory}
        />
      </div>
    );
  }

  const visited = atlas.realms.filter((r) => r.count > 0).length;

  // The stats strip and the bridges are both pure arithmetic on the one
  // response — nothing extra is fetched for them.
  const isleOf = Object.fromEntries(atlas.realms.map((r) => [r.realm, ISLES[r.realm]]));
  const nameOf = Object.fromEntries(atlas.realms.map((r) => [r.realm, r.name]));
  const allPages = atlas.realms.flatMap((r) => r.pages);
  const totalDoors = atlas.realms.reduce((n, r) => n + r.count, 0);
  const biggest = atlas.realms.reduce((a, r) => (r.count > (a ? a.count : 0) ? r : a), null);
  const favourite = allPages.reduce((a, p) => (p.visits > (a ? a.visits : 1) ? p : a), null);
  const oldest = allPages.reduce((a, p) => (!a || p.createdAt < a ? p.createdAt : a), null);
  const since = oldest
    ? new Date(oldest.replace(' ', 'T') + 'Z').toLocaleDateString(undefined, {
        month: 'long',
        year: 'numeric',
      })
    : null;
  const bridges = atlas.bridges || [];

  // Keyword search over every stored door on the map — a pure filter on the
  // payload already in hand, no network. Title matches outrank blurb-only
  // matches; ties go to the most-walked page.
  const query = q.trim().toLowerCase();
  const searching = query.length >= 2;
  let hits = [];
  if (searching) {
    const terms = query.split(/\s+/);
    const all = atlas.realms.flatMap((r) => r.pages.map((p) => ({ ...p, realmName: r.name })));
    const inTitle = (p) => terms.every((t) => p.title.toLowerCase().includes(t));
    hits = all
      .filter((p) => terms.every((t) => (p.title + ' ' + (p.blurb || '')).toLowerCase().includes(t)))
      .sort((a, b) => inTitle(b) - inTitle(a) || b.visits - a.visits || (a.createdAt < b.createdAt ? 1 : -1))
      .slice(0, 30);
  }

  return (
    <div className="atlas">
      <div className="atlas-head">
        <div className="ey">Your atlas</div>
        {toggle}
      </div>
      <h2>
        The shape of your <i>curiosity</i>.
      </h2>
      <p className="lede">
        Every door you’ve opened, settled into its territory.{' '}
        {visited > 0
          ? `You’ve set foot in ${visited} of ${atlas.realms.length} — the fog is an invitation.`
          : 'It’s all fog for now — open a few doors and watch the land appear.'}
      </p>
      {totalDoors > 0 && (
        <div className="atlas-search">
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search your doors…"
            aria-label="Search your opened doors"
          />
          {q && (
            <button className="srch-clear" onClick={() => setQ('')} aria-label="Clear search">
              ✕
            </button>
          )}
        </div>
      )}
      {searching && (
        <div className="srch-results">
          {hits.length === 0 && (
            <p className="sub">No doors match — try another word.</p>
          )}
          {hits.map((p) => (
            <button key={p.id} className="srch-hit" onClick={() => openSaved(p)}>
              <span className="kind">{KIND_WORD[p.kind] || 'Path'}</span>
              <span className="srch-title">{p.title}</span>
              <span className="srch-realm">{p.realmName}</span>
            </button>
          ))}
        </div>
      )}
      {!searching && (
      <>
      <svg
        className="atlas-map"
        viewBox={`0 0 ${VIEW_W} ${VIEW_H}`}
        role="img"
        aria-label="A map of eight territories of knowledge"
      >
        {bridges.map((b) => {
          const ia = isleOf[b.a];
          const ib = isleOf[b.b];
          if (!ia || !ib) return null;
          return (
            <path
              key={b.a + '|' + b.b}
              className="bridge"
              d={bridgePath(ia, ib)}
              style={{ strokeWidth: Math.min(1 + b.crossings * 0.5, 3.5) }}
            >
              <title>
                {nameOf[b.a]} ↔ {nameOf[b.b]} — {b.crossings} crossing{b.crossings === 1 ? '' : 's'}
              </title>
            </path>
          );
        })}
        {atlas.realms.map((entry) => (
          <Isle key={entry.realm} entry={entry} onTap={setTerritory} />
        ))}
      </svg>
      {totalDoors > 0 && (
        <div className="atlas-stats">
          <div className="astat">
            <span className="astat-v">{totalDoors}</span>
            <span className="astat-l">door{totalDoors === 1 ? '' : 's'} opened</span>
          </div>
          {biggest && (
            <div className="astat">
              <span className="astat-v">{biggest.name}</span>
              <span className="astat-l">your heartland</span>
            </div>
          )}
          {favourite && (
            <div className="astat">
              <span className="astat-v">{favourite.title}</span>
              <span className="astat-l">walked through ×{favourite.visits}</span>
            </div>
          )}
          {since && (
            <div className="astat">
              <span className="astat-v">{since}</span>
              <span className="astat-l">wandering since</span>
            </div>
          )}
        </div>
      )}
      {atlas.untagged > 0 && (
        <p className="sub" style={{ marginTop: 10 }}>
          {atlas.untagged} page{atlas.untagged === 1 ? '' : 's'} from earlier wanders
          {atlas.untagged === 1 ? ' is' : ' are'} still finding
          {atlas.untagged === 1 ? ' its' : ' their'} place — they settle in overnight.
        </p>
      )}
      </>
      )}
    </div>
  );
}
