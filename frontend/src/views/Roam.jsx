import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { flatten, waveU, curve } from '../components/WindingTrail.jsx';
import { islePath, isleSeed, tierOf, nameLines } from './atlasWorld.js';

// Roam: the atlas at walking pace, panned by finger at a fixed zoom. Three
// compass columns of islands — Universe/Technology/History in the west,
// Nature and Arts around the central crossroads, Mind/Society/Lifestyle in
// the east — and inside every island its pages laid out exactly the way the
// territory view lays them out: a winding trail of labelled stops, one per
// row, so nothing ever overlaps. An island simply grows taller as its trail
// grows; the world stretches to hold it, and the finger does the rest.
//
// Performance is a two-rule affair: the world is one layer whose position is
// a single composited translate3d written straight to the element inside
// requestAnimationFrame (React never hears a pointermove), and all geometry
// is computed once per atlas payload, never during a drag.

const WORLD_W = 1260;
const COL_X = [215, 630, 1045]; // west, centre, east column centres
const COLUMNS = [
  ['universe', 'technology', 'history'],
  ['nature', 'arts'],
  ['mind', 'society', 'lifestyle'],
];
const STEP = 46; // vertical distance between stops, like the territory trail
const MEANDER = 150; // full width of the trail's sway inside an island
const RX = 185; // island half-width; height grows with the trail instead
const MIN_RY = 150;
const COL_GAP = 90; // water between stacked islands
const CROSS_GAP = 300; // the open crossroads between Nature and Arts
const TOP_Y = 80;
const TAP_SLOP = 8; // px of movement that still counts as a tap
const TAP_MS = 350;
const PAN_KEY = 'curio-roam-pan';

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
// Lifestyle's chip lives under the map (its corner belongs to the minimap).
const T = '︎';
const REALM_CHIPS = [
  { realm: 'universe', arrow: `↖${T}`, pre: true, style: { left: 10, top: 10 } },
  { realm: 'nature', arrow: `↑${T}`, pre: true, style: { left: '50%', top: 10, transform: 'translateX(-50%)' } },
  { realm: 'mind', arrow: `↗${T}`, pre: false, style: { right: 10, top: 10 } },
  { realm: 'technology', arrow: `←${T}`, pre: true, style: { left: 10, top: '50%', transform: 'translateY(-50%)' } },
  { realm: 'society', arrow: `→${T}`, pre: false, style: { right: 10, top: '50%', transform: 'translateY(-50%)' } },
  { realm: 'history', arrow: `↙${T}`, pre: true, style: { left: 10, bottom: 10 } },
  { realm: 'arts', arrow: `↓${T}`, pre: false, style: { left: '50%', bottom: 10, transform: 'translateX(-50%)' } },
];
const LIFESTYLE_ARROW = `↘${T}`;

// The world's full geometry, computed once per atlas payload: each island's
// place and size, every stop's spot on its island's trail, and the edges —
// the territory view's own dashed trail curves inside an island, plus the
// cross-realm hops between islands. Deterministic: same payload, same world.
function buildWorld(atlas) {
  const entryOf = Object.fromEntries(atlas.realms.map((r) => [r.realm, r]));
  const isles = [];
  const dotAt = new Map(); // page id -> {x, y, realm, page}
  const colBottoms = [];
  let natureBottom = 0;
  let artsTop = 0;

  COLUMNS.forEach((column, ci) => {
    const cx = COL_X[ci];
    let cursor = TOP_Y;
    for (const realm of column) {
      const entry = entryOf[realm];
      if (!entry) continue;
      if (realm === 'arts') {
        cursor += CROSS_GAP; // leave the crossroads open
        artsTop = cursor;
      }
      const lines = nameLines(entry.name);
      const nameZone = lines.length > 1 ? 118 : 92;
      // The trail, ordered the way the territory orders it: children right
      // under their parents, so a wander reads as a contiguous stretch.
      const flat =
        entry.count > 0
          ? flatten(
              entry.pages.map((p) => ({ nodeId: p.id, parentId: p.parentId ?? null, page: p }))
            )
          : [];
      const contentH = flat.length ? nameZone + flat.length * STEP + 64 : 0;
      const ry = Math.max(MIN_RY, contentH / 2 + 8);
      const isleTop = cursor;
      const cy = isleTop + ry;
      const isle = { cx, cy, rx: RX, ry };

      // Stops: the meander gives each row its sway; the island's name sits
      // at the top of settled land (centred on fog), the count at the foot.
      const dots = flat.map((n, i) => {
        const d = {
          x: cx + (waveU(i) - 0.5) * MEANDER,
          y: isleTop + nameZone + (i + 0.5) * STEP,
          realm,
          page: n.page,
          fork: n.parentId != null && (!flat[i - 1] || flat[i - 1].nodeId !== n.parentId),
        };
        dotAt.set(n.page.id, d);
        return d;
      });

      isles.push({
        entry,
        isle,
        lines,
        nameY: flat.length ? isleTop + 58 : cy - (lines.length > 1 ? 30 : 14),
        countY: isleTop + 2 * ry - 30,
        dots,
        path: islePath(cx, cy, RX, ry, isleSeed(realm)),
      });

      cursor += 2 * ry + COL_GAP;
      if (realm === 'nature') natureBottom = cursor - COL_GAP;
    }
    colBottoms.push(cursor - COL_GAP);
  });

  const h = Math.max(1500, ...colBottoms) + 60;
  // The crossroads: the open water the first visit lands on.
  const crossY = artsTop ? (natureBottom + artsTop) / 2 : h / 2;

  // Edges. Within an island: the territory view's own flowing curves (the
  // parent is always higher on the trail, so the vertical tangents hold).
  // Between islands: a bowed moss arc — the hop the panorama can only
  // aggregate into a bridge.
  const trails = [];
  const crossings = [];
  for (const d of dotAt.values()) {
    const pid = d.page.parentId;
    if (pid == null) continue;
    const p = dotAt.get(pid);
    if (!p) continue; // beyond the API's per-realm cap: quietly no thread
    if (p.realm === d.realm) {
      trails.push({ key: d.page.id, fork: d.fork, d: curve(p, d) });
    } else {
      const mx = (p.x + d.x) / 2;
      const my = (p.y + d.y) / 2;
      const len = Math.hypot(d.x - p.x, d.y - p.y) || 1;
      const bow = Math.min(60, len * 0.12);
      crossings.push({
        key: d.page.id,
        d: `M ${p.x} ${p.y} Q ${mx + (-(d.y - p.y) / len) * bow} ${my + ((d.x - p.x) / len) * bow} ${d.x} ${d.y}`,
      });
    }
  }

  return {
    isles,
    dots: [...dotAt.values()],
    trails,
    crossings,
    h,
    start: { x: COL_X[1], y: crossY },
    isleOf: Object.fromEntries(isles.map((i) => [i.entry.realm, i.isle])),
  };
}

export default function Roam({ atlas, onOpenPage, onOpenTerritory }) {
  const viewportRef = useRef(null);
  const worldRef = useRef(null);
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
    worldH: 0,
    drag: null,
    vel: { x: 0, y: 0, t: 0 },
    raf: 0,
    anim: null, // glide: {fromX, fromY, toX, toY, t0}
    inertia: false,
  });
  st.current.worldH = world.h;

  function clampCam(cam) {
    const { w, h } = st.current.size;
    const wh = st.current.worldH;
    // A viewport wider or taller than the world pins that axis centred.
    const cx = w >= WORLD_W ? (WORLD_W - w) / 2 : Math.min(Math.max(cam.x, 0), WORLD_W - w);
    const cy = h >= wh ? (wh - h) / 2 : Math.min(Math.max(cam.y, 0), wh - h);
    return { x: cx, y: cy };
  }

  function applyCam() {
    const { cam } = st.current;
    if (worldRef.current) {
      worldRef.current.style.transform = `translate3d(${-cam.x}px, ${-cam.y}px, 0)`;
    }
    if (miniRectRef.current) {
      miniRectRef.current.setAttribute('x', cam.x);
      miniRectRef.current.setAttribute('y', cam.y);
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

  // A tap, resolved in world coordinates: the nearest stop within a finger's
  // reach walks straight back through its door (the label counts as part of
  // the stop); a tap on an island's name opens the territory; open water is
  // just water.
  function handleTap(clientX, clientY) {
    const rect = viewportRef.current.getBoundingClientRect();
    const wx = clientX - rect.left + st.current.cam.x;
    const wy = clientY - rect.top + st.current.cam.y;
    let best = null;
    let bestD = Infinity;
    for (const d of world.dots) {
      // Reach is generous sideways (labels flow beside the dot) and a row
      // tall vertically, so tapping a title opens its page.
      const dx = Math.abs(d.x - wx);
      const dy = Math.abs(d.y - wy);
      if (dx < 110 && dy < STEP / 2) {
        const dist = dx + dy * 3;
        if (dist < bestD) {
          best = d;
          bestD = dist;
        }
      }
    }
    if (best) {
      onOpenPage(best.page);
      return;
    }
    for (const { entry, isle, nameY, lines } of world.isles) {
      const top = nameY - 30;
      const bot = nameY + (lines.length - 1) * 28 + 10;
      if (wy > top && wy < bot && Math.abs(wx - isle.cx) < isle.rx * 0.85) {
        onOpenTerritory(entry);
        return;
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

  // Size the viewport to the room below its own top edge (leaving a strip
  // for the Lifestyle chip underneath), and aim the first camera: where the
  // reader left off this session, else the crossroads.
  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (!el) return undefined;
    const measure = () => {
      const top = el.getBoundingClientRect().top;
      const h = Math.max(340, window.innerHeight - Math.max(top, 0) - 58);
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
    const h0 = Math.max(340, window.innerHeight - Math.max(top, 0) - 58);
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

  // Minimap scale: the whole world in a palm-sized corner, whatever its
  // height this payload gave it.
  const MINI_H = 140;
  const MINI_W = Math.max(40, Math.round((MINI_H * WORLD_W) / world.h));

  const lifestyleIsle = world.isleOf.lifestyle;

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
          style={{ width: WORLD_W, height: world.h }}
          role="img"
          aria-label="A roaming map of eight territories of knowledge"
        >
          <svg
            className="roam-svg"
            width={WORLD_W}
            height={world.h}
            viewBox={`0 0 ${WORLD_W} ${world.h}`}
            aria-hidden="true"
          >
            {world.crossings.map((t) => (
              <path key={t.key} className="roam-thread cross" d={t.d} />
            ))}
            {world.isles.map(({ entry, isle, lines, nameY, countY, path }) => {
              const visited = entry.count > 0;
              return (
                <g
                  key={entry.realm}
                  className={'isle' + (visited ? ' visited ' + tierOf(entry.count) : ' fog')}
                >
                  <path className="isle-land" d={path} />
                  {lines.map((ln, i) => (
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
            {/* the trails inside each island — the territory view's own curves */}
            {world.trails.map((t) => (
              <path key={t.key} className={t.fork ? 'wtrail fork' : 'wtrail'} d={t.d} />
            ))}
          </svg>
          {/* Every door, named: the same dot-and-label stops as the territory
              view, one per trail row so labels never overlap. Taps are
              resolved by the viewport (pointer-events:none here), so a graze
              mid-pan opens nothing. */}
          {world.dots.map((d) => {
            const lft = d.x > world.isleOf[d.realm].cx;
            return (
              <div
                key={d.page.id}
                className={'wnode roam-node' + (lft ? ' lft' : '')}
                style={lft ? { right: WORLD_W - d.x, top: d.y } : { left: d.x, top: d.y }}
              >
                <span className={'tdot ' + (d.page.kind || 'topic')} />
                <span className="wlbl">{d.page.title}</span>
              </div>
            );
          })}
        </div>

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
          width={MINI_W}
          height={MINI_H}
          viewBox={`0 0 ${WORLD_W} ${world.h}`}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            glideTo(
              ((e.clientX - r.left) / r.width) * WORLD_W,
              ((e.clientY - r.top) / r.height) * world.h
            );
          }}
        >
          {world.isles.map(({ entry, isle }) => (
            <ellipse
              key={entry.realm}
              className={'roam-mini-isle' + (entry.count > 0 ? ' visited' : '')}
              cx={isle.cx}
              cy={isle.cy}
              rx={isle.rx}
              ry={isle.ry}
            />
          ))}
          <rect
            ref={miniRectRef}
            className="roam-mini-view"
            x="0"
            y="0"
            width={size.w || 1}
            height={size.h || 1}
          />
        </svg>
      </div>
      {/* The south-east chip lives under the map: its corner of the
          viewport belongs to the minimap. */}
      <div className="roam-underrow">
        {lifestyleIsle && (
          <button
            className="roam-hint under"
            onClick={() => glideTo(lifestyleIsle.cx, lifestyleIsle.cy)}
          >
            {`${nameOf.lifestyle || 'lifestyle'} ${LIFESTYLE_ARROW}`}
          </button>
        )}
      </div>
    </>
  );
}
