import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  ROAM_W,
  ROAM_H,
  ROAM_ISLES,
  islePath,
  isleSeed,
  scatterDots,
  tierOf,
  nameLines,
} from './atlasWorld.js';

// Roam: the atlas at walking pace. The same eight territories as the
// panorama, laid out compass-fashion across a world about three screens
// square, panned by finger at a fixed zoom. At this scale the network of
// doors is drawn for real: every page's thread back to the page it was
// opened from, including the hops between realms that the panorama can only
// aggregate into bridges.
//
// Performance is a two-rule affair: the world is one SVG whose position is a
// single composited translate3d written straight to the element inside
// requestAnimationFrame (React never hears about a pointermove), and nothing
// is recomputed during a drag — edge hints, storage, everything settles on
// pan end. No libraries, no physics; dot positions are the same seeded
// arithmetic as the panorama, so the world never rearranges itself.

const MAX_ROAM_DOTS = 48; // everything the API serves per realm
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
const T = '︎';
const REALM_CHIPS = [
  { realm: 'universe', arrow: `↖${T}`, pre: true, style: { left: 10, top: 10 } },
  { realm: 'nature', arrow: `↑${T}`, pre: true, style: { left: '50%', top: 10, transform: 'translateX(-50%)' } },
  { realm: 'mind', arrow: `↗${T}`, pre: false, style: { right: 10, top: 10 } },
  { realm: 'technology', arrow: `←${T}`, pre: true, style: { left: 10, top: '50%', transform: 'translateY(-50%)' } },
  { realm: 'society', arrow: `→${T}`, pre: false, style: { right: 10, top: '50%', transform: 'translateY(-50%)' } },
  { realm: 'history', arrow: `↙${T}`, pre: true, style: { left: 10, bottom: 10 } },
  { realm: 'arts', arrow: `↓${T}`, pre: false, style: { left: '50%', bottom: 10, transform: 'translateX(-50%)' } },
  // the bottom-right corner belongs to the minimap; its chip sits above it
  { realm: 'lifestyle', arrow: `↘${T}`, pre: false, style: { right: 10, bottom: 168 } },
];

// The world's static geometry: isle paths, label bands, every dot's place,
// and the threads between dots. Pure arithmetic on the atlas payload — built
// once per payload, never during interaction.
function buildWorld(atlas) {
  const isles = [];
  const dotAt = new Map(); // page id -> {x, y, realm, page}
  for (const entry of atlas.realms) {
    const isle = ROAM_ISLES[entry.realm];
    if (!isle) continue;
    const lines = nameLines(entry.name);
    const labelY = isle.cy - (lines.length > 1 ? 30 : 14);
    const nameTop = labelY - 26;
    const nameBot = labelY + (lines.length - 1) * 28 + 10;
    // A wider spread than the panorama (0.55): the dots carry labels here,
    // so they want the whole island, not just its middle.
    const dots =
      entry.count > 0
        ? scatterDots(isle, entry.pages, nameTop, nameBot, MAX_ROAM_DOTS, 44, 0.55)
        : [];
    for (const d of dots) dotAt.set(d.page.id, { x: d.x, y: d.y, realm: entry.realm, page: d.page });
    isles.push({
      entry,
      isle,
      lines,
      labelY,
      nameTop,
      nameBot,
      dots,
      path: islePath(isle.cx, isle.cy, isle.rx, isle.ry, isleSeed(entry.realm)),
    });
  }
  // Threads: child → the dot its page was opened from, wherever that dot
  // lives. A parent beyond the API's per-realm cap simply isn't here, and
  // its thread quietly isn't either.
  const threads = [];
  for (const d of dotAt.values()) {
    const pid = d.page.parentId;
    if (pid == null) continue;
    const p = dotAt.get(pid);
    if (!p) continue;
    const mx = (p.x + d.x) / 2;
    const my = (p.y + d.y) / 2;
    const len = Math.hypot(d.x - p.x, d.y - p.y) || 1;
    const bow = Math.min(26, len * 0.2);
    threads.push({
      key: d.page.id,
      cross: p.realm !== d.realm,
      d: `M ${p.x} ${p.y} Q ${mx + (-(d.y - p.y) / len) * bow} ${my + ((d.x - p.x) / len) * bow} ${d.x} ${d.y}`,
    });
  }
  return { isles, dots: [...dotAt.values()], threads };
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
    drag: null,
    vel: { x: 0, y: 0, t: 0 },
    raf: 0,
    anim: null, // glide: {fromX, fromY, toX, toY, t0}
    inertia: false,
  });

  function clampCam(cam) {
    const { w, h } = st.current.size;
    // A viewport wider or taller than the world pins that axis centred.
    const cx = w >= ROAM_W ? (ROAM_W - w) / 2 : Math.min(Math.max(cam.x, 0), ROAM_W - w);
    const cy = h >= ROAM_H ? (ROAM_H - h) / 2 : Math.min(Math.max(cam.y, 0), ROAM_H - h);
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
    s.anim = {
      fromX: s.cam.x,
      fromY: s.cam.y,
      toX: clampCam({ x: wx - s.size.w / 2, y: wy - s.size.h / 2 }).x,
      toY: clampCam({ x: wx - s.size.w / 2, y: wy - s.size.h / 2 }).y,
      t0: performance.now(),
    };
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

  // A tap, resolved in world coordinates: the nearest dot within a finger's
  // reach walks straight back through its door; a tap on an island's name
  // opens the territory; open water is just water.
  function handleTap(clientX, clientY) {
    const rect = viewportRef.current.getBoundingClientRect();
    const wx = clientX - rect.left + st.current.cam.x;
    const wy = clientY - rect.top + st.current.cam.y;
    let best = null;
    let bestD = 26; // finger-sized reach
    for (const d of world.dots) {
      const dist = Math.hypot(d.x - wx, d.y - wy);
      if (dist < bestD) {
        best = d;
        bestD = dist;
      }
    }
    if (best) {
      onOpenPage(best.page);
      return;
    }
    for (const { entry, isle, nameTop, nameBot } of world.isles) {
      if (wy > nameTop - 6 && wy < nameBot + 6 && Math.abs(wx - isle.cx) < isle.rx * 0.85) {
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

  // Size the viewport to the room below its own top edge, and aim the first
  // camera: where the reader left off this session, else the crossroads.
  useLayoutEffect(() => {
    const el = viewportRef.current;
    if (!el) return undefined;
    const measure = () => {
      const top = el.getBoundingClientRect().top;
      const h = Math.max(340, window.innerHeight - Math.max(top, 0) - 14);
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
    // First camera: where the reader left off this session, else dead
    // centre — the crossroads. Measure first so centring uses real size.
    const top = el.getBoundingClientRect().top;
    const h0 = Math.max(340, window.innerHeight - Math.max(top, 0) - 14);
    st.current.size = { w: el.clientWidth, h: h0 };
    st.current.cam =
      loadPan() || { x: (ROAM_W - el.clientWidth) / 2, y: (ROAM_H - h0) / 2 };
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

  // Minimap scale: the world in a palm-sized corner.
  const MINI_W = 84;
  const MINI_H = Math.round((MINI_W * ROAM_H) / ROAM_W); // keeps the aspect

  return (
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
        style={{ width: ROAM_W, height: ROAM_H }}
        role="img"
        aria-label="A roaming map of eight territories of knowledge"
      >
        <svg
          className="roam-svg"
          width={ROAM_W}
          height={ROAM_H}
          viewBox={`0 0 ${ROAM_W} ${ROAM_H}`}
          aria-hidden="true"
        >
          {world.threads.map((t) => (
            <path key={t.key} className={'roam-thread' + (t.cross ? ' cross' : '')} d={t.d} />
          ))}
          {world.isles.map(({ entry, isle, lines, labelY, path }) => {
            const visited = entry.count > 0;
            return (
              <g
                key={entry.realm}
                className={'isle' + (visited ? ' visited ' + tierOf(entry.count) : ' fog')}
              >
                <path className="isle-land" d={path} />
                {lines.map((ln, i) => (
                  <text key={i} className="isle-name" x={isle.cx} y={labelY + i * 28}>
                    {ln}
                  </text>
                ))}
                <text
                  className={'isle-count' + (visited ? '' : ' unexplored')}
                  x={isle.cx}
                  y={isle.cy + isle.ry - 24}
                >
                  {visited ? `${entry.count} door${entry.count === 1 ? '' : 's'}` : 'unexplored'}
                </text>
              </g>
            );
          })}
        </svg>
        {/* Every door, named: the same dot-and-label stops as the territory
            view. Labels flow away from their island's centre so they tend
            outward, toward the open water. Taps are resolved by the viewport
            (pointer-events:none here), so a graze mid-pan opens nothing. */}
        {world.dots.map((d) => {
          const lft = d.x > ROAM_ISLES[d.realm].cx;
          return (
            <div
              key={d.page.id}
              className={'wnode roam-node' + (lft ? ' lft' : '')}
              style={lft ? { right: ROAM_W - d.x, top: d.y } : { left: d.x, top: d.y }}
            >
              <span className={'tdot ' + (d.page.kind || 'topic')} />
              <span className="wlbl">{d.page.title}</span>
            </div>
          );
        })}
      </div>

      {REALM_CHIPS.map((c) => {
        const isle = ROAM_ISLES[c.realm];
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
        viewBox={`0 0 ${ROAM_W} ${ROAM_H}`}
        onPointerDown={(e) => e.stopPropagation()}
        onClick={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          glideTo(
            ((e.clientX - r.left) / r.width) * ROAM_W,
            ((e.clientY - r.top) / r.height) * ROAM_H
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
  );
}
