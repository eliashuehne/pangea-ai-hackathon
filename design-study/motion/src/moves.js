// The moves of a motion score (U1: circles and dots) as a model: which building leaves, which is
// tinted, and for any position P of the clock where the circles, lines and marks are.
// Reads twin/motion/moves.json. No dependency on three.js, React or a scene.
//
// The clock P is the layer track "moves" of twin/motion/playback.json, from 0 to 1.

const clamp01 = (v) => Math.max(0, Math.min(1, v));
const smooth = (t) => t * t * (3 - 2 * t);
const lerp = (a, b, t) => a + (b - a) * t;
const easeOut = (t) => 1 - Math.pow(1 - clamp01(t), 3);
const pad2 = (n) => String(n).padStart(2, '0');
/** The same fixed random numbers as the deck.gl study, so every take picks the same buildings. */
const hash = (i, salt = 0) => (Math.imul(i * 31 + salt + 1, 2654435761) >>> 0) / 4294967296;
const M_PER_LAT = 110574;
const PARK_PX = 8; // pixels per 100 m cell in the picture of the cleared land

export function createMoves(file, id) {
  const sc = file && file.scores && file.scores[id];
  if (!sc) return null;
  const g = file.grid;
  const freed = new Set(file.freed_cells);
  const intake = new Set(file.intake_cells);
  const mPerLon = 111320 * Math.cos(((g.north - (g.height * g.dy) / 2) * Math.PI) / 180);
  const cellOf = (lon, lat) => {
    const x = Math.floor((lon - g.west) / g.dx);
    const y = Math.floor((g.north - lat) / g.dy);
    return x < 0 || y < 0 || x >= g.width || y >= g.height ? -1 : y * g.width + x;
  };
  const blockOf = (lon, lat) => `${pad2(Math.floor((lon - g.west) / g.dx / g.block_cells))}-${pad2(Math.floor((g.north - lat) / g.dy / g.block_cells))}`;
  const metres = (a, b) => Math.hypot((a[0] - b[0]) * mPerLon, (a[1] - b[1]) * M_PER_LAT);
  const flows = sc.flows;
  // When the river flood reaches a place: the depth rank of the water cell there (deepest first, 0 to 1), or null.
  const wg = file.water && file.water.grid;
  const waterRank = new Map(file.water ? file.water.cells.map((c, i) => [c, file.water.ranks[i]]) : []);
  const rankAt = (lon, lat) => {
    if (!wg) return null;
    const x = Math.floor((lon - wg.west) / wg.dx);
    const y = Math.floor((wg.north - lat) / wg.dy);
    if (x < 0 || y < 0 || x >= wg.width || y >= wg.height) return null;
    const r = waterRank.get(y * wg.width + x);
    return r == null ? null : r;
  };
  const markSoft = (file.water && file.water.soft) || 0.04;
  const leaveOf = new Map(flows.map((f) => [f.from_block, f]));
  const rules = sc.rules || {};

  /** A point on the path of a flow, e from 0 (origin) to 1 (landing): [longitude, latitude]. */
  const flowPoint = (f, e) => {
    const a = (1 - e) * (1 - e);
    const b = 2 * (1 - e) * e;
    const c = e * e;
    return [a * f.from[0] + b * f.ctrl[0] + c * f.to[0], a * f.from[1] + b * f.ctrl[1] + c * f.to[1]];
  };
  /** A point `along` metres ahead and `side` metres to the left of the direction of travel at the landing. */
  const atLanding = (f, along, side) => {
    const a = flowPoint(f, 0.94);
    const dx = (f.to[0] - a[0]) * mPerLon;
    const dy = (f.to[1] - a[1]) * M_PER_LAT;
    const len = Math.hypot(dx, dy) || 1;
    return [f.to[0] + ((dx / len) * along - (dy / len) * side) / mPerLon, f.to[1] + ((dy / len) * along + (dx / len) * side) / M_PER_LAT];
  };

  /**
   * What happens to the buildings of a scene. centres: [[longitude, latitude], ...], one per building.
   * Returns one entry per building: null, { kind: 'leave', order, mark } or { kind: 'tint', order, degree }.
   * mark is the depth rank at which the flood reaches a leaving building, or null if no river water lies under it.
   * order is the position of the clock at which the building goes or changes. degree, from 0 to 1,
   * says how strongly it is tinted and how much it grows.
   */
  function assign(centres) {
    const roles = new Array(centres.length).fill(null);
    centres.forEach((c, i) => {
      if (!freed.has(cellOf(c[0], c[1]))) return;
      const f = leaveOf.get(blockOf(c[0], c[1])) || sc.rest;
      roles[i] = { kind: 'leave', order: f.dep0 + (f.depN - f.dep0 + f.travel * 0.5) * hash(i, 21), mark: rankAt(c[0], c[1]) };
    });
    for (const f of flows) {
      const R = f.tint_radius_m;
      const near = [];
      centres.forEach((c, i) => {
        if (roles[i]) return;
        const d = metres(c, f.to);
        if (d <= R) near.push({ i, d, district: intake.has(cellOf(c[0], c[1])) });
      });
      const inDistricts = near.filter((x) => x.district);
      for (const x of inDistricts.length >= 12 ? inDistricts : near) {
        // near the landing point almost every building changes, towards the edge fewer and fewer
        const chance = Math.pow(1 - Math.pow(x.d / R, 2), rules.tint_chance_exponent || 0.6);
        if (hash(x.i, 31) > chance) continue;
        roles[x.i] = { kind: 'tint', order: f.dep0 + f.travel + (f.depN - f.dep0) * (0.15 + 0.85 * (x.d / R)), degree: hash(x.i, 32) };
      }
    }
    return roles;
  }

  /**
   * How far a leaving building is marked in the colour of the zone, from 0 to 1.
   * With mark "water" the flood marks it when the water level passes its rank; else all buildings follow `affected`.
   */
  function markedShare(role, layers) {
    if (sc.mark !== 'water') return clamp01(layers.affected || 0);
    if (role.mark == null) return 0;
    return clamp01(((layers.water || 0) * (1 + markSoft) - role.mark) / markSoft);
  }

  /** Circles, lines and marks at the position P of the clock; origins is the share to which the circles at the origins have appeared. */
  function stateAt(P, affected) {
    return flows.map((f) => {
      const left = clamp01((P - f.dep0) / (f.depN - f.dep0));
      return {
        outline_m: f.radius_m * easeOut(affected), // stays, so the origin can be read after everyone has left
        origin_m: f.radius_m * easeOut(affected) * Math.sqrt(1 - left), // residents who still live here
        landing_m: f.radius_m * Math.sqrt(clamp01((P - (f.dep0 + f.travel)) / (f.depN - f.dep0))), // residents who have arrived
        line: clamp01((P - f.line_from) / Math.max(1e-6, f.line_to - f.line_from)),
        head: P >= f.head_at,
        marks: f.marks.map((m) => {
          const u = clamp01((P - m.dep) / (m.arr - m.dep));
          const e = smooth(u);
          return { on: u > 0 && u < 1, at: flowPoint(f, e), mix: e };
        })
      };
    });
  }

  /**
   * The cleared land as one picture with soft, irregular edges (a canvas, north at the top): the
   * 100 m cells are blurred and cut off at a threshold that wanders a little.
   * bounds: [west, south, east, north].
   */
  function parkPicture(color) {
    const W = g.width * PARK_PX;
    const H = g.height * PARK_PX;
    const mask = document.createElement('canvas');
    mask.width = W;
    mask.height = H;
    const mctx = mask.getContext('2d');
    mctx.fillStyle = '#000';
    mctx.fillRect(0, 0, W, H);
    mctx.fillStyle = '#fff';
    for (const cell of freed) mctx.fillRect((cell % g.width) * PARK_PX, Math.floor(cell / g.width) * PARK_PX, PARK_PX, PARK_PX);
    const soft = document.createElement('canvas');
    soft.width = W;
    soft.height = H;
    const sctx = soft.getContext('2d', { willReadFrequently: true });
    sctx.filter = `blur(${PARK_PX * 0.7}px)`;
    sctx.drawImage(mask, 0, 0);
    const img = sctx.getImageData(0, 0, W, H);
    const px = img.data;
    const N = PARK_PX * 3;
    const noise = (x, y) => {
      const gx = Math.floor(x / N);
      const gy = Math.floor(y / N);
      const fx = smooth(x / N - gx);
      const fy = smooth(y / N - gy);
      const v = (i, j) => hash(i * 733 + j * 1289, 41);
      return lerp(lerp(v(gx, gy), v(gx + 1, gy), fx), lerp(v(gx, gy + 1), v(gx + 1, gy + 1), fx), fy);
    };
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = (y * W + x) * 4;
        const a = clamp01((px[i] / 255 - (0.36 + 0.26 * noise(x, y))) / 0.07);
        px[i] = color[0];
        px[i + 1] = color[1];
        px[i + 2] = color[2];
        px[i + 3] = Math.round(235 * smooth(a));
      }
    }
    sctx.filter = 'none';
    sctx.putImageData(img, 0, 0);
    return { canvas: soft, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
  }

  /** The share to which the circles at the origins have appeared: the track `origins`, or `affected` in scores without it. */
  const originsOf = (layers) => (sc.mark === 'water' ? layers.origins || 0 : layers.affected || 0);

  return { id, mark: sc.mark || 'affected', palette: sc.palette, flows, mPerLon, mPerLat: M_PER_LAT, assign, stateAt, markedShare, originsOf, flowPoint, atLanding, parkPicture };
}
