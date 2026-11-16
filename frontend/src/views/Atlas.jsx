import { useEffect, useMemo, useState } from 'react';
import * as api from '../api.js';
import Door from '../components/Door.jsx';
import Loading from '../components/Loading.jsx';
import WindingTrail from '../components/WindingTrail.jsx';

// The atlas: every page ever read, drawn as dots on a fixed world of eight
// territories. The layout never changes — familiarity is the point — and
// unvisited territories sit under fog rather than vanishing, because the
// gaps in a reader's curiosity are as inviting as the trails. Everything
// here is a door: a dot reopens its stored page (no generation, no quota),
// and any territory deals fresh doors drawn from its own domains.
//
// Hand-rolled SVG like WindingTrail: no chart library, no physics. Each
// island is a seeded wobbly ellipse, so the coastlines look drawn rather
// than stamped but never move between visits.

// Fixed world layout, in the 360×640 viewBox. Keyed by realm id; the order
// and ids come from the server, the geography lives here.
const ISLES = {
  universe: { cx: 95, cy: 85, rx: 82, ry: 62 },
  nature: { cx: 262, cy: 110, rx: 80, ry: 70 },
  technology: { cx: 90, cy: 235, rx: 78, ry: 64 },
  mind: { cx: 265, cy: 265, rx: 78, ry: 62 },
  history: { cx: 100, cy: 390, rx: 84, ry: 68 },
  society: { cx: 268, cy: 415, rx: 72, ry: 58 },
  arts: { cx: 92, cy: 540, rx: 76, ry: 60 },
  lifestyle: { cx: 262, cy: 560, rx: 80, ry: 64 },
};
const VIEW_W = 360;
const VIEW_H = 640;
const MAX_DOTS = 12; // most dots drawn per island on the world view

// Small deterministic PRNG — coastlines and dot scatter must be the same on
// every visit, or the map redraws itself under the reader's feet.
function mulberry(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// A wobbly closed loop around an ellipse: points with jittered radii, joined
// through their midpoints so the coast curves instead of cornering.
function islePath(cx, cy, rx, ry, seed) {
  const rnd = mulberry(seed);
  const n = 9;
  const pts = [];
  for (let i = 0; i < n; i++) {
    const a = (i / n) * Math.PI * 2;
    const wob = 0.82 + rnd() * 0.3;
    pts.push([cx + Math.cos(a) * rx * wob, cy + Math.sin(a) * ry * wob]);
  }
  const mid = (p, q) => `${(p[0] + q[0]) / 2} ${(p[1] + q[1]) / 2}`;
  let d = `M ${mid(pts[n - 1], pts[0])}`;
  for (let i = 0; i < n; i++) {
    d += ` Q ${pts[i][0]} ${pts[i][1]} ${mid(pts[i], pts[(i + 1) % n])}`;
  }
  return d + ' Z';
}

// Scatter a realm's pages inside its island, seeded per page so each dot
// keeps its spot for good. The island's name and its "N doors" count are
// text the dots must not sit on: redraw from the same seeded stream until
// the point clears both bands (names span the island, so the name band is
// full-width), and failing that, tuck the dot just below the name.
function scatterDots(isle, pages, nameTop, nameBot) {
  const countTop = isle.cy + isle.ry - 26;
  return pages.slice(0, MAX_DOTS).map((p) => {
    const rnd = mulberry(p.id * 2654435761);
    let x = isle.cx;
    let y = nameBot + 8;
    for (let tries = 0; tries < 8; tries++) {
      const a = rnd() * Math.PI * 2;
      const r = 0.25 + Math.sqrt(rnd()) * 0.45;
      const px = isle.cx + Math.cos(a) * isle.rx * r;
      const py = isle.cy + Math.sin(a) * isle.ry * r + 8;
      if ((py < nameTop || py > nameBot) && py < countTop) {
        x = px;
        y = py;
        break;
      }
      x = px; // keep the last x even when falling back to the tucked y
    }
    return { page: p, x, y };
  });
}

// How settled a territory looks. The land itself fills in as its count
// grows: an outpost is barely inked, a heartland is solid ground.
function tierOf(count) {
  if (count >= 15) return 'tier3';
  if (count >= 5) return 'tier2';
  return count > 0 ? 'tier1' : '';
}

// The point where an island's (idealised) coast meets the line toward a
// point — where a bridge should land. `inset` pulls it slightly onto land so
// the rope visibly ties to the island rather than floating at the coast.
function coastPoint(isle, towardX, towardY, inset = 0.86) {
  const dx = towardX - isle.cx;
  const dy = towardY - isle.cy;
  const t = 1 / Math.sqrt((dx / isle.rx) ** 2 + (dy / isle.ry) ** 2 || 1);
  return [isle.cx + dx * t * inset, isle.cy + dy * t * inset];
}

// A bridge between two islands: a gentle dashed arc, bowed perpendicular to
// the crossing so neighbouring routes don't lie on top of each other.
function bridgePath(a, b) {
  const [x1, y1] = coastPoint(a, b.cx, b.cy);
  const [x2, y2] = coastPoint(b, a.cx, a.cy);
  const mx = (x1 + x2) / 2;
  const my = (y1 + y2) / 2;
  const len = Math.hypot(x2 - x1, y2 - y1) || 1;
  const bow = Math.min(18, len * 0.18);
  return `M ${x1} ${y1} Q ${mx + (-(y2 - y1) / len) * bow} ${my + ((x2 - x1) / len) * bow} ${x2} ${y2}`;
}

// "Science & the Cosmos" won't fit on one line of an island; break at the &.
function nameLines(name) {
  const at = name.indexOf(' & ');
  return at === -1 ? [name] : [name.slice(0, at + 2), name.slice(at + 3)];
}

function Isle({ entry, onTap }) {
  const isle = ISLES[entry.realm];
  const visited = entry.count > 0;
  const path = useMemo(
    () => islePath(isle.cx, isle.cy, isle.rx, isle.ry, entry.realm.length * 7349 + 11),
    [entry.realm, isle]
  );
  const lines = nameLines(entry.name);
  const labelY = isle.cy - (lines.length > 1 ? 16 : 8);
  const nameTop = labelY - 14;
  const nameBot = labelY + (lines.length - 1) * 15 + 6;
  const dots = useMemo(
    () => (visited ? scatterDots(isle, entry.pages, nameTop, nameBot) : []),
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

export default function Atlas({ w }) {
  const { openSaved, openPage } = w;
  const [atlas, setAtlas] = useState(null);
  const [error, setError] = useState(null);
  const [territory, setTerritory] = useState(null); // a realm entry, or null for the world

  useEffect(() => {
    let live = true;
    api
      .getAtlas()
      .then((r) => live && setAtlas(r))
      .catch((e) => live && setError(e));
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

  return (
    <div className="atlas">
      <div className="ey">Your atlas</div>
      <h2>
        The shape of your <i>curiosity</i>.
      </h2>
      <p className="lede">
        Every door you’ve opened, settled into its territory.{' '}
        {visited > 0
          ? `You’ve set foot in ${visited} of ${atlas.realms.length} — the fog is an invitation.`
          : 'It’s all fog for now — open a few doors and watch the land appear.'}
      </p>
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
    </div>
  );
}
