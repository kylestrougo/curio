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
  history: { cx: 95, cy: 85, rx: 82, ry: 62 },
  cosmos: { cx: 262, cy: 110, rx: 80, ry: 70 },
  life: { cx: 90, cy: 235, rx: 78, ry: 64 },
  places: { cx: 265, cy: 265, rx: 78, ry: 62 },
  ideas: { cx: 100, cy: 390, rx: 84, ry: 68 },
  arts: { cx: 268, cy: 415, rx: 72, ry: 58 },
  everyday: { cx: 92, cy: 540, rx: 76, ry: 60 },
  machines: { cx: 262, cy: 560, rx: 80, ry: 64 },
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
// keeps its spot for good.
function scatterDots(isle, pages) {
  return pages.slice(0, MAX_DOTS).map((p) => {
    const rnd = mulberry(p.id * 2654435761);
    const a = rnd() * Math.PI * 2;
    const r = 0.25 + Math.sqrt(rnd()) * 0.45;
    return {
      page: p,
      x: isle.cx + Math.cos(a) * isle.rx * r,
      y: isle.cy + Math.sin(a) * isle.ry * r + 8, // nudged under the name
    };
  });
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
  const dots = useMemo(() => (visited ? scatterDots(isle, entry.pages) : []), [visited, isle, entry.pages]);
  const lines = nameLines(entry.name);
  const labelY = isle.cy - (lines.length > 1 ? 16 : 8);
  return (
    <g
      className={'isle' + (visited ? ' visited' : ' fog')}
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
      {dots.map((d) => (
        <circle key={d.page.id} className={'isle-dot ' + (d.page.kind || 'topic')} cx={d.x} cy={d.y} r="3.2" />
      ))}
    </g>
  );
}

// One territory, filled: its pages as a meandering dotted field (WindingTrail
// with no edges — every stop stands alone), and doors dealt from its domains.
function Territory({ entry, onBack, onOpenPage, onOpenDoor }) {
  const [doors, setDoors] = useState([]);
  const [dealing, setDealing] = useState(false);
  const [dealError, setDealError] = useState(null);

  async function dealDoors() {
    setDealing(true);
    setDealError(null);
    try {
      const exclude = [
        ...entry.pages.slice(0, 20).map((p) => p.title),
        ...doors.map((d) => d.label),
      ];
      const r = await api.generateSeeds({ count: 4, exclude, realm: entry.realm });
      setDoors(r.seeds || []);
    } catch (e) {
      setDealError(e.quota ? e.message : 'No doors came through. Try again in a moment.');
    } finally {
      setDealing(false);
    }
  }

  const nodes = entry.pages.map((p) => ({ nodeId: p.id, parentId: null, kind: p.kind, title: p.title }));

  return (
    <div className="territory">
      <button className="linkbtn" onClick={onBack}>
        ← Back to the atlas
      </button>
      <h2 className="terr-name">{entry.name}</h2>
      <p className="sub">
        {entry.count > 0
          ? `${entry.count} door${entry.count === 1 ? '' : 's'} opened here. Tap one to walk back through it.`
          : 'Nothing opened here yet — this territory is all fog.'}
      </p>

      <div className="terr-deal">
        <button className="btn" onClick={dealDoors} disabled={dealing}>
          {dealing ? 'Finding doors…' : entry.count > 0 ? '✦ Open new doors here' : '✦ Open doors here'}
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

      {entry.pages.length > 0 && (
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
        {atlas.realms.map((entry) => (
          <Isle key={entry.realm} entry={entry} onTap={setTerritory} />
        ))}
      </svg>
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
