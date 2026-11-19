import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { isleSeed, tierOf, nameLines, mulberry } from './atlasWorld.js';

// Roam: the atlas at walking pace, panned by finger at a fixed zoom. Three
// compass columns of islands — Universe/Technology/History in the west,
// Nature and Arts around the central crossroads, Mind/Society/Lifestyle in
// the east — and inside every island its pages grow outward from the centre
// like a balloon inflating: the first door ever opened sits at the heart,
// each later one takes the nearest free spot on a ring further out, and the
// island (and the world) swells to hold them. Stops sit on a generous grid
// with their labels pointing away from the centre, so nothing can overlap
// however big a heartland grows.
//
// Performance is a two-rule affair: the world is one layer whose position is
// a single composited translate3d written straight to the element inside
// requestAnimationFrame (React never hears a pointermove), and all geometry
// is computed once per atlas payload, never during a drag.

// The balloon's grid: one labelled stop per cell. Wide cells because labels
// flow sideways; the fill metric halves dx so the balloon still reads
// roundly two-to-one rather than as a thin strip.
const CELL_W = 215;
const CELL_H = 58;
const MIN_RX = 185;
const MIN_RY = 150;
const COL_GAP = 110; // water between stacked islands
const CROSS_GAP = 300; // the open crossroads between Nature and Arts
const TOP_Y = 80;
const COLUMNS = [
  ['universe', 'technology', 'history'],
  ['nature', 'arts'],
  ['mind', 'society', 'lifestyle'],
];
const TAP_SLOP = 8; // px of movement that still counts as a tap
const TAP_MS = 350;
const PAN_KEY = 'curio-roam-pan';

// Roam is outer space: each realm is a star cluster wrapped in its own tint
// of gas fog. The tints stay faint — fog, not paint.
const NEBULA = {
  universe: '#7B8FE0',
  nature: '#58A878',
  technology: '#5FB3BE',
  mind: '#A879E0',
  history: '#C98F5A',
  society: '#DE7E9A',
  arts: '#E0B45E',
  lifestyle: '#63BC95',
};
const NEBULA_FOG = '#8893AD'; // unvisited realms: neutral haze

function loadPan() {
  try {
    const raw = sessionStorage.getItem(PAN_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw);
    return Number.isFinite(p.x) && Number.isFinite(p.y) ? p : null;
  } catch {
    return null;
  }
}

function savePan(cam) {
  try {
    sessionStorage.setItem(PAN_KEY, JSON.stringify({ x: cam.x, y: cam.y }));
  } catch {
    /* fine — next visit starts at the crossroads */
  }
}

// The realm chips sit at fixed screen spots mirroring the compass layout —
// they never move, so the hand learns where they are. U+FE0E pins each
// arrow to its text form; without it, phones render some of these as emoji.
// Lifestyle's chip tucks under the minimap in the south-east corner.
// The north row hangs at 60, not 10: the Panorama/Roam toggle floats on
// the map's top edge now, and the chips duck under its band.
const T = '︎';
const REALM_CHIPS = [
  { realm: 'universe', arrow: `↖${T}`, pre: true, style: { left: 10, top: 60 } },
  { realm: 'nature', arrow: `↑${T}`, pre: true, style: { left: '50%', top: 60, transform: 'translateX(-50%)' } },
  { realm: 'mind', arrow: `↗${T}`, pre: false, style: { right: 10, top: 60 } },
  { realm: 'technology', arrow: `←${T}`, pre: true, style: { left: 10, top: '50%', transform: 'translateY(-50%)' } },
  { realm: 'society', arrow: `→${T}`, pre: false, style: { right: 10, top: '50%', transform: 'translateY(-50%)' } },
  { realm: 'history', arrow: `↙${T}`, pre: true, style: { left: 10, bottom: 10 } },
  { realm: 'arts', arrow: `↓${T}`, pre: false, style: { left: '50%', bottom: 10, transform: 'translateX(-50%)' } },
  { realm: 'lifestyle', arrow: `↘${T}`, pre: false, style: { right: 10, bottom: 10 } },
];

// The first n cells of the balloon, nearest the centre first — the order the
// island fills as its collection grows. Deterministic, so a stop keeps its
// cell for good; new doors only ever take cells further out.
function balloonCells(n) {
  const cells = [];
  for (let j = -5; j <= 5; j++) {
    for (let i = -6; i <= 6; i++) {
      // Hex stagger: odd rows sit half a cell over, so stops never line up
      // in ruled vertical columns. Same-row spacing is unchanged, and
      // diagonal neighbours are still a full row apart — the no-overlap
      // guarantee holds.
      const dx = (j + (i % 2 ? 0.5 : 0)) * CELL_W;
      const dy = i * CELL_H;
      cells.push({ dx, dy, m: (dx / 2) ** 2 + dy ** 2 });
    }
  }
  cells.sort((a, b) => a.m - b.m || a.dy - b.dy || a.dx - b.dx);
  return cells.slice(0, n);
}

// The world's full geometry, computed once per atlas payload: each island's
// place and size (grown to its balloon), every stop's cell, and the threads
// between stops — in-realm in brass, cross-realm hops in moss. Same payload,
// same world.
function buildWorld(atlas) {
  const sized = {};
  for (const entry of atlas.realms) {
    const lines = nameLines(entry.name);
    const cells = balloonCells(entry.pages.length);
    let maxDx = 0;
    let maxDy = 0;
    for (const c of cells) {
      maxDx = Math.max(maxDx, Math.abs(c.dx));
      maxDy = Math.max(maxDy, Math.abs(c.dy));
    }
    const ry = Math.max(MIN_RY, maxDy + (lines.length > 1 ? 138 : 110));
    // Wide enough that every label (≈190px outward from its dot) stays
    // inside the cluster with room to spare, even where the ellipse narrows
    // toward top and bottom. The 235 reserve (label + cushion) is what keeps
    // titles from poking out of the realm's fog.
    let rx = MIN_RX;
    for (const c of cells) {
      const squeeze = Math.sqrt(1 - ((Math.abs(c.dy) + 26) / ry) ** 2) || 1;
      rx = Math.max(rx, (Math.abs(c.dx) + 235) / squeeze);
    }
    sized[entry.realm] = { entry, lines, cells, rx, ry };
  }

  // Columns are as wide as their widest balloon; the world stretches to fit.
  const colW = COLUMNS.map(
    (col) => 2 * Math.max(...col.map((r) => (sized[r] ? sized[r].rx : MIN_RX))) + 100
  );
  const colX = [];
  let xc = 30;
  for (const w of colW) {
    colX.push(xc + w / 2);
    xc += w;
  }
  const W = xc + 30;

  const isles = [];
  const dotAt = new Map(); // page id -> {x, y, realm, page}
  const colBottoms = [];
  let natureBottom = 0;
  let artsTop = 0;

  COLUMNS.forEach((column, ci) => {
    const cx = colX[ci];
    let cursor = TOP_Y;
    for (const realm of column) {
      const s = sized[realm];
      if (!s) continue;
      if (realm === 'arts') {
        cursor += CROSS_GAP; // leave the crossroads open
        artsTop = cursor;
      }
      const { entry, lines, cells, rx, ry } = s;
      const cy = cursor + ry;
      const isle = { cx, cy, rx, ry };
      const visited = entry.count > 0;

      // The balloon fills oldest-first (the API serves newest-first), with a
      // seeded nudge per page so the grid reads as scattered, not ruled.
      const ordered = [...entry.pages].reverse();
      const dots = ordered.map((p, i) => {
        const rnd = mulberry(p.id * 2654435761);
        const d = {
          x: cx + cells[i].dx + (rnd() - 0.5) * 22,
          y: cy + cells[i].dy + (rnd() - 0.5) * 14,
          realm,
          page: p,
        };
        dotAt.set(p.id, d);
        return d;
      });

      // The cluster's gas: a big soft puff on the heart and a few smaller
      // ones drifting off it, plus a sprinkle of faint stars — all seeded,
      // so the nebula holds its shape across visits.
      const nrnd = mulberry(isleSeed(realm) * 31 + 7);
      const puffs = [{ x: cx, y: cy, rx, ry }];
      for (let i = 0; i < 3; i++) {
        const a = nrnd() * Math.PI * 2;
        puffs.push({
          x: cx + Math.cos(a) * rx * (0.22 + nrnd() * 0.3),
          y: cy + Math.sin(a) * ry * (0.22 + nrnd() * 0.3),
          rx: rx * (0.4 + nrnd() * 0.3),
          ry: ry * (0.4 + nrnd() * 0.3),
        });
      }
      const sparks = [];
      const nSparks = visited ? 26 : 12;
      for (let i = 0; i < nSparks; i++) {
        const a = nrnd() * Math.PI * 2;
        const r = Math.sqrt(nrnd());
        sparks.push({
          x: cx + Math.cos(a) * rx * 0.92 * r,
          y: cy + Math.sin(a) * ry * 0.92 * r,
          r: 0.6 + nrnd() * 0.9,
          o: 0.15 + nrnd() * 0.5,
        });
      }

      isles.push({
        entry,
        isle,
        lines,
        // Only fog islands draw their name on the land: a settled island is
        // named by the watermark, and the big title just fought the stops.
        nameY: cy - (lines.length > 1 ? 30 : 14),
        countY: cy + ry - 30,
        dots,
        puffs,
        sparks,
      });

      cursor += 2 * ry + COL_GAP;
      if (realm === 'nature') natureBottom = cursor - COL_GAP;
    }
    colBottoms.push(cursor - COL_GAP);
  });

  const h = Math.max(1200, ...colBottoms) + 60;
  // The crossroads: the open water the first visit lands on.
  const crossY = artsTop ? (natureBottom + artsTop) / 2 : h / 2;

  // Threads: child → the dot its page was opened from, wherever it lives. A
  // parent beyond the API's per-realm cap simply isn't here, and its thread
  // quietly isn't either.
  const threads = [];
  for (const d of dotAt.values()) {
    const pid = d.page.parentId;
    if (pid == null) continue;
    const p = dotAt.get(pid);
    if (!p) continue;
    const mx = (p.x + d.x) / 2;
    const my = (p.y + d.y) / 2;
    const len = Math.hypot(d.x - p.x, d.y - p.y) || 1;
    const bow = Math.min(44, len * 0.16);
    threads.push({
      key: d.page.id,
      cross: p.realm !== d.realm,
      d: `M ${p.x} ${p.y} Q ${mx + (-(d.y - p.y) / len) * bow} ${my + ((d.x - p.x) / len) * bow} ${d.x} ${d.y}`,
    });
  }

  // The deep field: faint stars scattered over the whole of space, between
  // and behind the clusters. Seeded once; density follows the world's area.
  const srnd = mulberry(97531);
  const stars = [];
  const nStars = Math.min(420, Math.round((W * h) / 24000));
  for (let i = 0; i < nStars; i++) {
    stars.push({ x: srnd() * W, y: srnd() * h, r: 0.4 + srnd() * 0.9, o: 0.1 + srnd() * 0.38 });
  }

  return {
    isles,
    dots: [...dotAt.values()],
    threads,
    stars,
    w: W,
    h,
    start: { x: colX[1], y: crossY },
    isleOf: Object.fromEntries(isles.map((i) => [i.entry.realm, i.isle])),
  };
}

export default function Roam({ atlas, onOpenPage, onOpenTerritory }) {
  const viewportRef = useRef(null);
  const worldRef = useRef(null);
  const whereRef = useRef(null);
  const miniRectRef = useRef(null);
  const [size, setSize] = useState({ w: 0, h: 0 });

  const world = useMemo(() => buildWorld(atlas), [atlas]);
  const nameOf = useMemo(
    () => Object.fromEntries(atlas.realms.map((r) => [r.realm, r.name])),
    [atlas]
  );

  // Everything the pointer handlers need without re-rendering: the camera
  // (top-left of the viewport in world coords), the live drag, inertia and
  // glide animation state.
  const st = useRef({
    cam: { x: 0, y: 0 },
    size: { w: 0, h: 0 },
    world: { w: 0, h: 0 },
    where: '',
    drag: null,
    vel: { x: 0, y: 0, t: 0 },
    raf: 0,
    anim: null, // glide: {fromX, fromY, toX, toY, t0}
    inertia: false,
  });
  st.current.world = { w: world.w, h: world.h };

  function clampCam(cam) {
    const { w, h } = st.current.size;
    const ww = st.current.world.w;
    const wh = st.current.world.h;
    // A viewport wider or taller than the world pins that axis centred.
    const cx = w >= ww ? (ww - w) / 2 : Math.min(Math.max(cam.x, 0), ww - w);
    const cy = h >= wh ? (wh - h) / 2 : Math.min(Math.max(cam.y, 0), wh - h);
    return { x: cx, y: cy };
  }

  function applyCam() {
    const { cam, size: sz } = st.current;
    if (worldRef.current) {
      worldRef.current.style.transform = `translate3d(${-cam.x}px, ${-cam.y}px, 0)`;
    }
    if (miniRectRef.current) {
      miniRectRef.current.setAttribute('x', cam.x);
      miniRectRef.current.setAttribute('y', cam.y);
    }
    // The watermark: whichever realm owns the middle of the view right now.
    // Written straight to the DOM — it rides along with the pan itself.
    if (whereRef.current && sz.w) {
      const vx = cam.x + sz.w / 2;
      const vy = cam.y + sz.h / 2;
      let best = '';
      let bm = Infinity;
      for (const { entry, isle } of world.isles) {
        const m = ((isle.cx - vx) / isle.rx) ** 2 + ((isle.cy - vy) / isle.ry) ** 2;
        if (m < bm) {
          bm = m;
          best = entry.name;
        }
      }
      if (best !== st.current.where) {
        st.current.where = best;
        whereRef.current.textContent = best;
      }
    }
  }

  function settle() {
    savePan(st.current.cam);
  }

  function glideTo(wx, wy) {
    const s = st.current;
    s.inertia = false;
    const to = clampCam({ x: wx - s.size.w / 2, y: wy - s.size.h / 2 });
    s.anim = { fromX: s.cam.x, fromY: s.cam.y, toX: to.x, toY: to.y, t0: performance.now() };
    cancelAnimationFrame(s.raf);
    const step = (now) => {
      const a = s.anim;
      if (!a) return;
      const t = Math.min(1, (now - a.t0) / 450);
      const e = t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2; // easeInOutQuad
      s.cam = { x: a.fromX + (a.toX - a.fromX) * e, y: a.fromY + (a.toY - a.fromY) * e };
      applyCam();
      if (t < 1) {
        s.raf = requestAnimationFrame(step);
      } else {
        s.anim = null;
        settle();
      }
    };
    s.raf = requestAnimationFrame(step);
  }

  // A tap, resolved in world coordinates: a stop's whole row — dot plus the
  // label flowing outward from it — walks straight back through its door; a
  // tap on an island's name opens the territory; open water is just water.
  function handleTap(clientX, clientY) {
    const rect = viewportRef.current.getBoundingClientRect();
    const wx = clientX - rect.left + st.current.cam.x;
    const wy = clientY - rect.top + st.current.cam.y;
    let best = null;
    let bestD = Infinity;
    for (const d of world.dots) {
      const lft = d.x < world.isleOf[d.realm].cx;
      const dx = wx - d.x;
      const dy = Math.abs(wy - d.y);
      const inX = lft ? dx > -195 && dx < 25 : dx > -25 && dx < 195;
      if (inX && dy < 27) {
        const score = Math.abs(dx) + dy * 4;
        if (score < bestD) {
          best = d;
          bestD = score;
        }
      }
    }
    if (best) {
      onOpenPage(best.page);
      return;
    }
    // The "N doors" count at an island's foot (or a fog island's name) is
    // the way into the territory view from here.
    for (const { entry, isle, nameY, lines, countY } of world.isles) {
      if (Math.abs(wy - countY) < 22 && Math.abs(wx - isle.cx) < isle.rx * 0.5) {
        onOpenTerritory(entry);
        return;
      }
      if (entry.count === 0) {
        const top = nameY - 30;
        const bot = nameY + (lines.length - 1) * 28 + 10;
        if (wy > top && wy < bot && Math.abs(wx - isle.cx) < isle.rx * 0.85) {
          onOpenTerritory(entry);
          return;
        }
      }
    }
  }

  function onPointerDown(e) {
    const s = st.current;
    s.inertia = false;
    s.anim = null;
    cancelAnimationFrame(s.raf);
    s.drag = {
      px: e.clientX,
      py: e.clientY,
      camX: s.cam.x,
      camY: s.cam.y,
      t0: performance.now(),
      moved: false,
    };
    s.vel = { x: 0, y: 0, t: performance.now(), px: e.clientX, py: e.clientY };
    viewportRef.current.setPointerCapture(e.pointerId);
  }

  function onPointerMove(e) {
    const s = st.current;
    if (!s.drag) return;
    const dx = e.clientX - s.drag.px;
    const dy = e.clientY - s.drag.py;
    if (!s.drag.moved && Math.hypot(dx, dy) > TAP_SLOP) {
      s.drag.moved = true;
    }
    if (!s.drag.moved) return;
    const now = performance.now();
    const dt = now - s.vel.t;
    if (dt > 0) {
      s.vel = {
        x: (e.clientX - s.vel.px) / dt,
        y: (e.clientY - s.vel.py) / dt,
        t: now,
        px: e.clientX,
        py: e.clientY,
      };
    }
    s.cam = clampCam({ x: s.drag.camX - dx, y: s.drag.camY - dy });
    cancelAnimationFrame(s.raf);
    s.raf = requestAnimationFrame(applyCam);
  }

  function onPointerUp(e) {
    const s = st.current;
    if (!s.drag) return;
    const { moved, t0 } = s.drag;
    s.drag = null;
    if (!moved) {
      if (performance.now() - t0 < TAP_MS) handleTap(e.clientX, e.clientY);
      return;
    }
    // A flick keeps going a little: decay the release velocity until it
    // fades, then settle once.
    let vx = -s.vel.x;
    let vy = -s.vel.y;
    if (Math.hypot(vx, vy) < 0.08) {
      settle();
      return;
    }
    s.inertia = true;
    let last = performance.now();
    const coast = (now) => {
      if (!s.inertia) return;
      const dt = now - last;
      last = now;
      s.cam = clampCam({ x: s.cam.x + vx * dt, y: s.cam.y + vy * dt });
      applyCam();
      const k = 0.94 ** (dt / 16);
      vx *= k;
      vy *= k;
      if (Math.hypot(vx, vy) > 0.02) {
        s.raf = requestAnimationFrame(coast);
      } else {
        s.inertia = false;
        settle();
      }
    };
    s.raf = requestAnimationFrame(coast);
  }

  // Size the viewport to every pixel below its own top edge — the CSS has
  // already bled it to the window's full width — and aim the first camera:
  // where the reader left off this session, else the crossroads.
  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (!el) return undefined;
    const measure = () => {
      const top = el.getBoundingClientRect().top;
      const h = Math.max(340, window.innerHeight - Math.max(top, 0));
      const w = el.clientWidth;
      st.current.size = { w, h };
      setSize({ w, h });
      st.current.cam = clampCam(st.current.cam);
      applyCam();
    };
    // Roam owns the screen: any leftover scroll from another view would
    // crop the map and shift the fixed chips, so start from the top.
    const root = el.closest('.curio-root');
    if (root) root.scrollTo(0, 0);
    const top = el.getBoundingClientRect().top;
    const h0 = Math.max(340, window.innerHeight - Math.max(top, 0));
    st.current.size = { w: el.clientWidth, h: h0 };
    st.current.cam = loadPan() || {
      x: world.start.x - el.clientWidth / 2,
      y: world.start.y - h0 / 2,
    };
    measure();
    window.addEventListener('resize', measure);
    return () => window.removeEventListener('resize', measure);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const s = st.current;
    return () => {
      s.inertia = false;
      s.anim = null;
      cancelAnimationFrame(s.raf);
    };
  }, []);

  // The minimap: the world in a palm-sized corner, islands as plain
  // ellipses (no coastline detail at this size), sized to the world's
  // aspect so taps map straight onto it.
  const miniW = 92;
  const miniH = Math.max(36, Math.min(140, Math.round((miniW * world.h) / world.w)));

  return (
    <>
      <div
        className="roam-viewport"
        ref={viewportRef}
        style={{ height: size.h || 420 }}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
      >
        <div
          className="roam-world"
          ref={worldRef}
          style={{ width: world.w, height: world.h }}
          role="img"
          aria-label="A roaming map of eight star clusters of knowledge"
        >
          <svg
            className="roam-svg"
            width={world.w}
            height={world.h}
            viewBox={`0 0 ${world.w} ${world.h}`}
            aria-hidden="true"
          >
            <defs>
              {world.isles.map(({ entry }) => {
                const tint = NEBULA[entry.realm] || NEBULA_FOG;
                const c = entry.count > 0 ? tint : NEBULA_FOG;
                return (
                  <radialGradient key={entry.realm} id={`neb-${entry.realm}`}>
                    <stop offset="0%" stopColor={c} stopOpacity=".36" />
                    <stop offset="55%" stopColor={c} stopOpacity=".15" />
                    <stop offset="100%" stopColor={c} stopOpacity="0" />
                  </radialGradient>
                );
              })}
            </defs>
            {/* the deep field: space itself, dusted with far-off stars */}
            <g className="roam-stars">
              {world.stars.map((s, i) => (
                <circle key={i} cx={s.x} cy={s.y} r={s.r} opacity={s.o} />
              ))}
            </g>
            {world.isles.map(({ entry, isle, lines, nameY, countY, puffs, sparks }) => {
              const visited = entry.count > 0;
              return (
                <g
                  key={entry.realm}
                  data-realm={entry.realm}
                  className={'isle' + (visited ? ' visited ' + tierOf(entry.count) : ' fog')}
                >
                  {/* the realm's gas fog, then its own denser star sprinkle */}
                  {puffs.map((p, i) => (
                    <ellipse
                      key={i}
                      className="neb"
                      cx={p.x}
                      cy={p.y}
                      rx={p.rx}
                      ry={p.ry}
                      fill={`url(#neb-${entry.realm})`}
                    />
                  ))}
                  <g className="isle-sparks">
                    {sparks.map((s, i) => (
                      <circle key={i} cx={s.x} cy={s.y} r={s.r} opacity={s.o} />
                    ))}
                  </g>
                  {!visited &&
                    lines.map((ln, i) => (
                      <text key={i} className="isle-name" x={isle.cx} y={nameY + i * 28}>
                        {ln}
                      </text>
                    ))}
                  <text
                    className={'isle-count' + (visited ? '' : ' unexplored')}
                    x={isle.cx}
                    y={countY}
                  >
                    {visited ? `${entry.count} door${entry.count === 1 ? '' : 's'}` : 'unexplored'}
                  </text>
                </g>
              );
            })}
            {world.threads.map((t) => (
              <path key={t.key} className={'roam-thread' + (t.cross ? ' cross' : '')} d={t.d} />
            ))}
          </svg>
          {/* Every door, named: dot-and-label stops on the balloon's grid,
              labels pointing away from the island's heart so they can never
              meet. Taps are resolved by the viewport (pointer-events:none
              here), so a graze mid-pan opens nothing. */}
          {world.dots.map((d) => {
            const lft = d.x < world.isleOf[d.realm].cx;
            return (
              <div
                key={d.page.id}
                data-realm={d.realm}
                className={'wnode roam-node' + (lft ? ' lft' : '')}
                style={lft ? { right: world.w - d.x, top: d.y } : { left: d.x, top: d.y }}
              >
                <span className={'tdot ' + (d.page.kind || 'topic')} />
                <span className="wlbl">{d.page.title}</span>
              </div>
            );
          })}
        </div>

        {/* always-on bearings: whichever realm owns the centre of the view */}
        <div className="roam-where" ref={whereRef} aria-live="polite" />

        {REALM_CHIPS.map((c) => {
          const isle = world.isleOf[c.realm];
          if (!isle) return null;
          return (
            <button
              key={c.realm}
              className="roam-hint"
              style={c.style}
              onPointerDown={(e) => e.stopPropagation()}
              onClick={() => glideTo(isle.cx, isle.cy)}
            >
              {c.pre ? `${c.arrow} ${nameOf[c.realm] || c.realm}` : `${nameOf[c.realm] || c.realm} ${c.arrow}`}
            </button>
          );
        })}

        <svg
          className="roam-minimap"
          width={miniW}
          height={miniH}
          style={{ bottom: 10 + 26 + 8 }}
          viewBox={`0 0 ${world.w} ${world.h}`}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            glideTo(
              ((e.clientX - r.left) / r.width) * world.w,
              ((e.clientY - r.top) / r.height) * world.h
            );
          }}
        >
          {world.isles.map(({ entry, isle }) => (
            <ellipse
              key={entry.realm}
              className={'roam-mini-isle' + (entry.count > 0 ? ' visited' : '')}
              vectorEffect="non-scaling-stroke"
              cx={isle.cx}
              cy={isle.cy}
              rx={isle.rx}
              ry={isle.ry}
            />
          ))}
          <rect
            ref={miniRectRef}
            className="roam-mini-view"
            vectorEffect="non-scaling-stroke"
            x="0"
            y="0"
            width={size.w || 1}
            height={size.h || 1}
          />
        </svg>
      </div>
    </>
  );
}
