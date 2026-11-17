// The atlas's shared geography: the deterministic geometry both views draw
// from. Panorama shows the whole world on one screen; Roam walks the same
// world at territory scale. Everything here is seeded arithmetic — no
// randomness that survives a reload, no physics — because a map that redraws
// itself under the reader's feet stops being a map.

// ── the panorama world: eight territories in one 360×640 screen ─────────
export const ISLES = {
  universe: { cx: 95, cy: 85, rx: 82, ry: 62 },
  nature: { cx: 262, cy: 110, rx: 80, ry: 70 },
  technology: { cx: 90, cy: 235, rx: 78, ry: 64 },
  mind: { cx: 265, cy: 265, rx: 78, ry: 62 },
  history: { cx: 100, cy: 390, rx: 84, ry: 68 },
  society: { cx: 268, cy: 415, rx: 72, ry: 58 },
  arts: { cx: 92, cy: 540, rx: 76, ry: 60 },
  lifestyle: { cx: 262, cy: 560, rx: 80, ry: 64 },
};
export const VIEW_W = 360;
export const VIEW_H = 640;

// ── the roam world: the same eight, compass-laid at territory scale ─────
// Roughly 3×3 phone screens. The centre is an open crossroads — roaming
// starts there with the nearest coasts of several realms already in view.
export const ROAM_W = 1080;
export const ROAM_H = 1920;
export const ROAM_ISLES = {
  universe: { cx: 195, cy: 330, rx: 200, ry: 160 },
  nature: { cx: 540, cy: 275, rx: 210, ry: 155 },
  mind: { cx: 885, cy: 330, rx: 200, ry: 160 },
  technology: { cx: 190, cy: 960, rx: 195, ry: 165 },
  society: { cx: 890, cy: 960, rx: 195, ry: 165 },
  history: { cx: 200, cy: 1590, rx: 200, ry: 160 },
  arts: { cx: 540, cy: 1645, rx: 210, ry: 155 },
  lifestyle: { cx: 880, cy: 1590, rx: 200, ry: 160 },
};

// Small deterministic PRNG — coastlines and dot scatter must be the same on
// every visit.
export function mulberry(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// A wobbly closed loop around an ellipse: points with jittered radii, joined
// through their midpoints so the coast curves instead of cornering. The same
// seed at any scale draws the same coastline, just larger.
export function islePath(cx, cy, rx, ry, seed) {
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

// The per-realm coastline seed — both views must agree on it so Roam's
// islands read as the panorama's, seen closer.
export function isleSeed(realm) {
  return realm.length * 7349 + 11;
}

// Scatter a realm's pages inside its island, seeded per page so each dot
// keeps its spot for good. The island's name and its "N doors" count are
// text the dots must not sit on: redraw from the same seeded stream until
// the point clears both bands (names span the island, so the name band is
// full-width), and failing that, tuck the dot just below the name.
export function scatterDots(isle, pages, nameTop, nameBot, maxDots, countGap = 26, spread = 0.45) {
  const countTop = isle.cy + isle.ry - countGap;
  return pages.slice(0, maxDots).map((p) => {
    const rnd = mulberry(p.id * 2654435761);
    let x = isle.cx;
    let y = nameBot + 8;
    for (let tries = 0; tries < 8; tries++) {
      const a = rnd() * Math.PI * 2;
      const r = 0.25 + Math.sqrt(rnd()) * spread;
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
export function tierOf(count) {
  if (count >= 15) return 'tier3';
  if (count >= 5) return 'tier2';
  return count > 0 ? 'tier1' : '';
}

// The point where an island's (idealised) coast meets the line toward a
// point — where a bridge should land. `inset` pulls it slightly onto land so
// the rope visibly ties to the island rather than floating at the coast.
export function coastPoint(isle, towardX, towardY, inset = 0.86) {
  const dx = towardX - isle.cx;
  const dy = towardY - isle.cy;
  const t = 1 / Math.sqrt((dx / isle.rx) ** 2 + (dy / isle.ry) ** 2 || 1);
  return [isle.cx + dx * t * inset, isle.cy + dy * t * inset];
}

// A bridge between two islands: a gentle dashed arc, bowed perpendicular to
// the crossing so neighbouring routes don't lie on top of each other.
export function bridgePath(a, b) {
  const [x1, y1] = coastPoint(a, b.cx, b.cy);
  const [x2, y2] = coastPoint(b, a.cx, a.cy);
  const mx = (x1 + x2) / 2;
  const my = (y1 + y2) / 2;
  const len = Math.hypot(x2 - x1, y2 - y1) || 1;
  const bow = Math.min(18, len * 0.18);
  return `M ${x1} ${y1} Q ${mx + (-(y2 - y1) / len) * bow} ${my + ((x2 - x1) / len) * bow} ${x2} ${y2}`;
}

// "Science & the Cosmos" won't fit on one line of an island; break at the &.
export function nameLines(name) {
  const at = name.indexOf(' & ');
  return at === -1 ? [name] : [name.slice(0, at + 2), name.slice(at + 3)];
}
