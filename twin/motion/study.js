/* global deck */
// Motion study of the design session "camera and animation" (directions B1 to B3).
//
// What this is
//   A light stand-in world with the Valencia data of the repo, and a player for the motion scores
//   in scores.json. The study decides how things move, not how they look: the colours here are
//   placeholders until the world design is chosen.
//
// Time
//   Everything on screen is a pure function of the score time t. t advances by the delta of the
//   requestAnimationFrame timestamp while the score plays. There is no timer, no frame counter and
//   no deck.gl transition, so a recorder that slows the page clock records the right speed, and
//   ?t=<seconds> shows any moment as a still.
//
// URL
//   ?dir=B1|B2|B3   which score (default B1)
//   ?t=<seconds>    a still of that moment
//   ?autoplay=1     play once after loading   ?loop=1  play again and again
//   ?hud=1          score time and frames per second
//   ?nav=tuned      free navigation with the controller settings this study proposes
//                   (&inertia=<ms> and &zoomspeed=<n> try other values); ?nav=twin uses the twin's settings
//   ?dpr=1          render at lower resolution

import { createIO } from '../src/core/io.js';
import { SOURCES } from '../src/core/sources.js';
import { createNumbers } from '../src/core/numbers.js';

// ---------------------------------------------------------------- display assumptions of the study
const FLOOR_M = 3; // storey height when only num_floors is known (same rule as layers/city.js)
const DEFAULT_M = 9; // building height when no source gives one (same rule as layers/city.js)
const DEPTH_SCALE = 1; // vertical exaggeration of the water depth; 1 = true scale
const WATER_LIFT_M = 0.5; // the water surface is drawn this far above its depth, against flicker on the ground
const WATER_FLOOR = 0.3; // share of its depth a cell shows at the moment the flood reaches it; it rises to 1
const WATER_SOFT = 0.07; // width of the soft edge of the spreading water, in units of the depth rank
const RECEIVE_GROW = 0.22; // buildings in districts that take in residents grow by this share in the plan
const RECEIVE_MIN_SHARE = 0.2; // a district counts as taking in residents when this share of its plan residents moves in
const BLOCK_CELLS = 10; // a block of moves.json is 10 x 10 cells of the 100 m grid
const MOVE_SEGMENTS = 20;
const MOVE_MIN_M = 120; // shorter moves are not drawn
const MOVE_MAJOR_SHARE = 0.6; // still lines show only the largest moves that together carry this share of the moving residents
const FLOW_SEGMENTS = 28; // points on the path of a flow
const FLOW_BOW = 0.14; // sideways bow of a flow path, as a share of its length
const FLOW_RADIUS_M = 2.1; // radius of a flow circle in metres per square root of its residents
const BLOCK_RADIUS_M = 58; // size of a flying block
const BLOCK_HEIGHT_M = 50;
const TINT_RADIUS_M = 9; // radius of the tinted buildings around a landing point, in metres per square root of the residents
const TINT_MIN_M = 320;
const TINT_MAX_M = 650;
const WATER_PX = 2; // pixels per 50 m cell in the soft picture of the flood
const WATER_LEVELS = 10; // pictures of the spreading flood; the layer fades from one to the next
const HEAD_M = 95; // length of the arrowhead at the landing point
const PARK_PX = 8; // pixels per 100 m cell in the picture of the cleared land
const MARK_SOFT = 0.04; // soft edge of the marking that follows the water, in units of the depth rank
const SNAPSHOT_LEAD_S = 0.25; // how long before a dissolve the outgoing picture is copied each frame
const LIMITS = { maxPitch: 85, minZoom: 8.5, maxZoom: 19.5 };
const VIEW_KEYS = ['longitude', 'latitude', 'zoom', 'pitch', 'bearing'];
const M_PER_LAT = 110574;

// Stand-in colours. Light ground, light buildings, light sky.
const LOOK = {
  far: [229, 225, 216],
  building: [252, 251, 248],
  buildingLine: [150, 156, 166, 95],
  receiving: [255, 228, 186],
  road: [255, 255, 255],
  waterBody: [176, 208, 234],
  floodShallow: [150, 202, 246],
  floodDeep: [52, 134, 236],
  parkRiver: [150, 204, 146],
  parkCoast: [196, 214, 160],
  parkFire: [186, 200, 128],
  moves: [58, 68, 84],
  affected: [242, 150, 136], // buildings that stand in the flood zone
  from: [224, 84, 68], // where residents leave
  to: [232, 138, 20], // where they arrive
  network: [236, 138, 18],
  networkTip: [255, 196, 70]
};
const BASE_LOOK = { ...LOOK };
// Colour code of the layer design E1 ("area and edge", chosen by Johannes on 5 December): river #1f66c9,
// plan #009e73, freed land #bde6db, river flood in three steps by depth. A score takes it with "palette": "e1".
const PALETTES = {
  e1: {
    affected: [31, 102, 201],
    from: [31, 102, 201],
    to: [0, 158, 115],
    receiving: [192, 229, 215],
    receivingDeep: [34, 171, 133],
    park: [189, 230, 219],
    moves: [28, 37, 48],
    waterSteps: [[196, 219, 245], [146, 187, 235], [92, 147, 220]] // under 1 m, 1 to 3 m, over 3 m
  }
};
let paletteKey = '';
const COVER = {
  'tree cover': [166, 204, 148],
  shrubland: [192, 214, 170],
  grassland: [190, 216, 168],
  cropland: [216, 220, 188],
  'herbaceous wetland': [190, 216, 204],
  wetland: [190, 216, 204],
  mangroves: [190, 216, 204],
  'moss and lichen': [214, 222, 200],
  'bare / sparse vegetation': [228, 223, 211],
  'bare or sparse vegetation': [228, 223, 211],
  'built-up': [231, 227, 219],
  'permanent water bodies': LOOK.waterBody,
  'snow and ice': [240, 240, 240]
};
const ROAD_WIDTH_M = { motorway: 22, trunk: 20, primary: 17, secondary: 13, tertiary: 10, residential: 6.5, living_street: 6, unclassified: 6, pedestrian: 5 };
const BUILDING_MATERIAL = { ambient: 0.56, diffuse: 0.62, shininess: 6, specularColor: [20, 20, 20] };

const params = new URLSearchParams(location.search);
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const lerp = (a, b, t) => a + (b - a) * t;
const smooth = (t) => t * t * (3 - 2 * t);
const mixRgb = (a, b, t) => [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)];
const hash = (i, salt = 0) => (Math.imul(i * 31 + salt + 1, 2654435761) >>> 0) / 4294967296;
const INT = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const TWO = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

// ---------------------------------------------------------------- curves
/** cubic-bezier(x1, y1, x2, y2) as a function of 0..1, like the CSS timing function. */
function bezier(x1, y1, x2, y2) {
  const cx = 3 * x1;
  const bx = 3 * (x2 - x1) - cx;
  const ax = 1 - cx - bx;
  const cy = 3 * y1;
  const by = 3 * (y2 - y1) - cy;
  const ay = 1 - cy - by;
  const fx = (t) => ((ax * t + bx) * t + cx) * t;
  const fy = (t) => ((ay * t + by) * t + cy) * t;
  return (x) => {
    if (x <= 0) return 0;
    if (x >= 1) return 1;
    let lo = 0;
    let hi = 1;
    let t = x;
    for (let i = 0; i < 24; i++) {
      const e = fx(t) - x;
      if (Math.abs(e) < 1e-6) break;
      if (e > 0) hi = t;
      else lo = t;
      t = (lo + hi) / 2;
    }
    return fy(t);
  };
}

let CURVES = { linear: (x) => clamp01(x) };
function ease(name) {
  if (!name) return CURVES.linear;
  if (Array.isArray(name)) return bezier(...name);
  return CURVES[name] || CURVES.linear;
}

/** A track is a list of keys {t, v, ease}. `ease` shapes the way from the key before to this key. */
function trackAt(keys, t, dflt = 0) {
  if (!keys || !keys.length) return dflt;
  if (t <= keys[0].t) return keys[0].v;
  for (let i = 1; i < keys.length; i++) {
    const a = keys[i - 1];
    const b = keys[i];
    if (t <= b.t) return a.v + (b.v - a.v) * ease(b.ease)((t - a.t) / Math.max(1e-6, b.t - a.t));
  }
  return keys[keys.length - 1].v;
}

// ---------------------------------------------------------------- camera
/** Hermite spline through the keys. Speed is continuous at every key; the ends keep a share of their speed. */
function splineAt(cam, t) {
  const keys = cam.keys;
  const n = keys.length;
  const tt = Math.max(keys[0].t, Math.min(keys[n - 1].t, t));
  let i = 0;
  while (i < n - 2 && tt > keys[i + 1].t) i++;
  const k0 = keys[i];
  const k1 = keys[i + 1];
  const h = k1.t - k0.t;
  const u = (tt - k0.t) / h;
  const u2 = u * u;
  const u3 = u2 * u;
  const out = {};
  for (const ch of VIEW_KEYS) {
    const slope = (j) => {
      if (j === 0) return ((keys[1][ch] - keys[0][ch]) / (keys[1].t - keys[0].t)) * (cam.start_speed ?? 1);
      if (j === n - 1) return ((keys[n - 1][ch] - keys[n - 2][ch]) / (keys[n - 1].t - keys[n - 2].t)) * (cam.end_speed ?? 1);
      return (keys[j + 1][ch] - keys[j - 1][ch]) / (keys[j + 1].t - keys[j - 1].t);
    };
    out[ch] = (2 * u3 - 3 * u2 + 1) * k0[ch] + (u3 - 2 * u2 + u) * slope(i) * h + (-2 * u3 + 3 * u2) * k1[ch] + (u3 - u2) * slope(i + 1) * h;
  }
  return out;
}

function shotIndexAt(cam, t) {
  let i = 0;
  while (i < cam.shots.length - 1 && t >= cam.shots[i].to) i++;
  return i;
}

function cameraAt(cam, t) {
  if (cam.mode !== 'shots') return splineAt(cam, t);
  const s = cam.shots[shotIndexAt(cam, t)];
  // a shot may be a path of its own: keys with times, played as a spline without a stop
  if (s.keys) return splineAt({ keys: s.keys, start_speed: s.start_speed, end_speed: s.end_speed }, Math.min(t, s.to));
  const e = ease(s.ease)(clamp01((t - s.from) / (s.to - s.from)));
  const end = { ...s.start, ...(s.end || {}) };
  const out = {};
  for (const ch of VIEW_KEYS) out[ch] = lerp(s.start[ch], end[ch], e);
  return out;
}

// ---------------------------------------------------------------- data
const io = createIO();
const hud = document.getElementById('hud');
const say = (text) => {
  if (params.get('hud') === '1') {
    hud.hidden = false;
    hud.textContent = text;
  }
};
say('loading');

const [scoreFile, tour, numbers, g100, g50, gLand, gHeight, buildingsFile, roadsFile, freedFile, districtsFile, movesFile, edgesFile] = await Promise.all([
  io.json('twin/motion/scores.json'),
  io.json('twin/tour/tour.json'),
  createNumbers(io, SOURCES.numbers.path),
  io.grid(SOURCES.grid100.path),
  io.grid(SOURCES.grid50.path),
  io.grid(SOURCES.gridLand.path).catch(() => null),
  io.grid(SOURCES.gridHeight.path).catch(() => null),
  io.json(SOURCES.buildings.path),
  io.json(SOURCES.roads.path).catch(() => null),
  io.optionalJson(SOURCES.freedLand.path, null),
  io.optionalJson(SOURCES.districts.path, null),
  io.optionalJson(SOURCES.moves.path, []),
  io.optionalJson(SOURCES.networkEdges.path, null)
]);

CURVES = { linear: (x) => clamp01(x) };
for (const [name, c] of Object.entries(scoreFile.curves || {})) CURVES[name] = bezier(...c);

const midLat = g100.north - (g100.height * g100.dy) / 2;
const M_PER_LON = 111320 * Math.cos((midLat * Math.PI) / 180);

function ringCentre(ring) {
  let x = 0;
  let y = 0;
  const n = ring.length - 1 || 1;
  for (let i = 0; i < n; i++) {
    x += ring[i][0];
    y += ring[i][1];
  }
  return [x / n, y / n];
}
function inRing(x, y, ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}
const polysOf = (f) => (!f.geometry ? [] : f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : []);

/** The 100 m cells whose centre lies inside the polygons. */
function cellsInside(polys, into) {
  for (const poly of polys) {
    const ring = poly[0];
    let w = Infinity;
    let e = -Infinity;
    let s = Infinity;
    let n = -Infinity;
    for (const [x, y] of ring) {
      if (x < w) w = x;
      if (x > e) e = x;
      if (y < s) s = y;
      if (y > n) n = y;
    }
    const x0 = Math.max(0, Math.floor((w - g100.west) / g100.dx));
    const x1 = Math.min(g100.width - 1, Math.ceil((e - g100.west) / g100.dx));
    const y0 = Math.max(0, Math.floor((g100.north - n) / g100.dy));
    const y1 = Math.min(g100.height - 1, Math.ceil((g100.north - s) / g100.dy));
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const lon = g100.west + (x + 0.5) * g100.dx;
        const lat = g100.north - (y + 0.5) * g100.dy;
        if (inRing(lon, lat, ring)) into.add(y * g100.width + x);
      }
    }
  }
}

function groundImage(g) {
  const covers = g.names.filter((n) => n.startsWith('land_cover:')).map((n) => ({ band: g.band(n), color: COVER[n.slice('land_cover:'.length)] || LOOK.far }));
  const small = document.createElement('canvas');
  small.width = g.width;
  small.height = g.height;
  const sctx = small.getContext('2d');
  const img = sctx.createImageData(g.width, g.height);
  const d = img.data;
  for (let i = 0; i < g.width * g.height; i++) {
    let r = 0;
    let gr = 0;
    let b = 0;
    let w = 0;
    let inside = false;
    for (const c of covers) {
      const s = c.band[i];
      if (!(s >= 0)) continue;
      inside = true;
      r += c.color[0] * s;
      gr += c.color[1] * s;
      b += c.color[2] * s;
      w += s;
    }
    if (!inside) continue;
    const k = w > 1 ? 1 / w : 1;
    const rest = Math.max(0, 1 - w);
    d[i * 4] = r * k + LOOK.far[0] * rest;
    d[i * 4 + 1] = gr * k + LOOK.far[1] * rest;
    d[i * 4 + 2] = b * k + LOOK.far[2] * rest;
    d[i * 4 + 3] = 255;
  }
  sctx.putImageData(img, 0, 0);
  const big = document.createElement('canvas');
  big.width = g.width * 4;
  big.height = g.height * 4;
  const bctx = big.getContext('2d');
  bctx.imageSmoothingEnabled = true;
  bctx.imageSmoothingQuality = 'high';
  bctx.drawImage(small, 0, 0, big.width, big.height);
  return { image: big, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
}

const D = {};
const pad2 = (n) => String(n).padStart(2, '0');
const blockOf = (lon, lat) => `${pad2(Math.floor((lon - g100.west) / g100.dx / BLOCK_CELLS))}-${pad2(Math.floor((g100.north - lat) / g100.dy / BLOCK_CELLS))}`;
const blockCentre = (key) => {
  const m = /^(\d+)-(\d+)$/.exec(String(key));
  return m ? [g100.west + (Number(m[1]) + 0.5) * BLOCK_CELLS * g100.dx, g100.north - (Number(m[2]) + 0.5) * BLOCK_CELLS * g100.dy] : null;
};
// per block: where the buildings stand that leave, and where buildings stand in districts that take residents in
const blockSums = { leave: new Map(), intake: new Map() };
const addTo = (map, key, pos) => {
  const sum = map.get(key) || [0, 0, 0];
  sum[0] += pos[0];
  sum[1] += pos[1];
  sum[2]++;
  map.set(key, sum);
};
const centroidOf = (map, key) => {
  const sum = map.get(key);
  return sum ? [sum[0] / sum[2], sum[1] / sum[2]] : null;
};

// ---- plan cells: land that is cleared, districts that take in residents
const freedCells = new Set();
const receivingCells = new Set();
const intakeCells = new Set(); // cells of every district that takes in residents
D.freed = [];
for (const f of (freedFile && freedFile.features) || []) {
  const polys = polysOf(f);
  cellsInside(polys, freedCells);
  const use = String((f.properties && f.properties.new_use) || '');
  const color = /river|flood/i.test(use) ? LOOK.parkRiver : /tidal|dune|shore/i.test(use) ? LOOK.parkCoast : LOOK.parkFire;
  for (const polygon of polys) D.freed.push({ polygon, color, pos: ringCentre(polygon[0]), order: 0 });
}
for (const f of (districtsFile && districtsFile.features) || []) {
  const p = f.properties || {};
  if (!(Number(p.residents_moved_in) > 0)) continue;
  cellsInside(polysOf(f), intakeCells);
  if (Number(p.residents_moved_in) / Math.max(1, Number(p.residents)) < RECEIVE_MIN_SHARE) continue;
  cellsInside(polysOf(f), receivingCells);
}

// ---- buildings, split by their role in the plan
D.bStatic = [];
D.bLeaving = [];
D.bReceiving = [];
{
  const cellHeight = gHeight && gHeight.has('building_height_100m') ? gHeight.band('building_height_100m') : null;
  for (const f of buildingsFile.features) {
    const p = f.properties || {};
    for (const polygon of polysOf(f)) {
      if (!polygon.length || polygon[0].length < 4) continue;
      const pos = ringCentre(polygon[0]);
      let h = DEFAULT_M;
      if (p.height_m > 0) h = p.height_m;
      else if (p.num_floors > 0) h = p.num_floors * FLOOR_M;
      else if (cellHeight) {
        const hc = cellHeight[gHeight.index(pos[0], pos[1])];
        if (hc > 0) h = hc;
      }
      const cell = g100.index(pos[0], pos[1]);
      const row = { polygon, h, pos, order: 0, block: blockOf(pos[0], pos[1]) };
      if (freedCells.has(cell)) {
        D.bLeaving.push(row);
        addTo(blockSums.leave, row.block, pos);
      } else {
        if (intakeCells.has(cell)) {
          row.intake = true;
          addTo(blockSums.intake, row.block, pos);
        }
        if (receivingCells.has(cell)) D.bReceiving.push(row);
        else D.bStatic.push(row);
      }
    }
  }
}

// ---- roads
D.roads = [];
for (const f of (roadsFile && roadsFile.features) || []) {
  const w = ROAD_WIDTH_M[f.properties && f.properties.class];
  if (!w || !f.geometry || f.geometry.type !== 'LineString') continue;
  D.roads.push({ path: f.geometry.coordinates, w, color: [255, 255, 255, w >= 10 ? 255 : 165] });
}

// ---- river flood, 1 in 500 years: 50 m cells with their depth and their rank by depth (deepest first)
D.water = [];
D.standing = [];
{
  const depth = g50.band('flood_river');
  const zone = g50.has('flood_river:in_zone') ? g50.band('flood_river:in_zone') : null;
  for (let i = 0; i < depth.length; i++) {
    if (!(depth[i] > 0)) continue;
    const row = { ring: g50.rect(i), d: depth[i], rank: 0, cell: i };
    if (zone && !(zone[i] > 0)) D.standing.push(row);
    else D.water.push(row);
  }
  D.water.sort((a, b) => b.d - a.d);
  const n = Math.max(1, D.water.length - 1);
  const deep = D.water.length ? D.water[Math.floor(0.05 * n)].d : 1; // 95th percentile of depth
  D.water.forEach((c, i) => {
    c.rank = i / n;
    c.color = mixRgb(LOOK.floodShallow, LOOK.floodDeep, Math.sqrt(clamp01(c.d / deep)));
  });
}

// ---- moves: one path per move, from block to block
D.moves = [];
{
  const centre = (key) => {
    const m = /^(\d+)-(\d+)$/.exec(String(key));
    return m ? [g100.west + (Number(m[1]) + 0.5) * BLOCK_CELLS * g100.dx, g100.north - (Number(m[2]) + 0.5) * BLOCK_CELLS * g100.dy] : null;
  };
  const list = Array.isArray(movesFile) ? movesFile : (movesFile && movesFile.moves) || [];
  let maxResidents = 0;
  let maxLength = 0;
  const rows = [];
  list.forEach((m, i) => {
    const a = centre(m.from_block);
    const b = centre(m.to_block);
    const residents = Number(m.residents) || 0;
    if (!a || !b || residents <= 0) return;
    // one place per move inside its block, so the paths of a block do not share one point
    const spread = BLOCK_CELLS * 0.32;
    const from = [a[0] + (hash(i, 1) - 0.5) * spread * g100.dx, a[1] + (hash(i, 2) - 0.5) * spread * g100.dy];
    const to = [b[0] + (hash(i, 3) - 0.5) * spread * g100.dx, b[1] + (hash(i, 4) - 0.5) * spread * g100.dy];
    const length = Math.hypot((to[0] - from[0]) * M_PER_LON, (to[1] - from[1]) * M_PER_LAT);
    if (length < MOVE_MIN_M) return;
    maxResidents = Math.max(maxResidents, residents);
    maxLength = Math.max(maxLength, length);
    rows.push({ i, from, to, residents, length });
  });
  for (const r of rows) {
    const share = Math.sqrt(r.residents / (maxResidents || 1));
    r.width = 5 + 17 * share;
    r.travel = 0.3 + 0.3 * (r.length / (maxLength || 1));
    r.flat = [];
    r.unit = [];
    r.u = [];
    for (let k = 0; k <= MOVE_SEGMENTS; k++) {
      const u = k / MOVE_SEGMENTS;
      r.flat.push([lerp(r.from[0], r.to[0], u), lerp(r.from[1], r.to[1], u), 2]);
      r.unit.push(Math.sin(Math.PI * u));
      r.u.push(smooth(u));
    }
    r.pos = r.from;
    r.order = 0;
    D.moves.push(r);
  }
  const total = D.moves.reduce((sum, r) => sum + r.residents, 0);
  let carried = 0;
  D.movesMajor = [];
  for (const r of [...D.moves].sort((x, y) => y.residents - x.residents)) {
    if (carried >= total * MOVE_MAJOR_SHARE) break;
    carried += r.residents;
    D.movesMajor.push(r);
  }
}

// ---- flows: one per entry of moves.json, from where the leaving buildings of its block stand
// to where the buildings of the receiving districts in its block stand
D.flows = [];
{
  const list = Array.isArray(movesFile) ? movesFile : (movesFile && movesFile.moves) || [];
  list.forEach((m, i) => {
    const residents = Number(m.residents) || 0;
    const from = centroidOf(blockSums.leave, m.from_block) || blockCentre(m.from_block);
    const to = centroidOf(blockSums.intake, m.to_block) || blockCentre(m.to_block);
    if (residents <= 0 || !from || !to) return;
    const dx = (to[0] - from[0]) * M_PER_LON;
    const dy = (to[1] - from[1]) * M_PER_LAT;
    const length = Math.hypot(dx, dy);
    if (length < MOVE_MIN_M) return;
    // the path bows to the right of the direction of travel, so two flows between neighbours do not lie on each other
    const ctrl = [(from[0] + to[0]) / 2 + ((dy / length) * FLOW_BOW * length) / M_PER_LON, (from[1] + to[1]) / 2 - ((dx / length) * FLOW_BOW * length) / M_PER_LAT];
    D.flows.push({ i, residents, fromBlock: m.from_block, toBlock: m.to_block, from, to, ctrl, length, radius: FLOW_RADIUS_M * Math.sqrt(residents) });
  });
}
const flowPoint = (f, e) => {
  const a = (1 - e) * (1 - e);
  const b = 2 * (1 - e) * e;
  const c = e * e;
  return [a * f.from[0] + b * f.ctrl[0] + c * f.to[0], a * f.from[1] + b * f.ctrl[1] + c * f.to[1]];
};

// ---- network: every vertex gets the distance at which the growth reaches it
D.edges = [];
D.tMax = 1;
if (edgesFile && edgesFile.features) {
  const metres = (a, b) => Math.hypot((b[0] - a[0]) * M_PER_LON, (b[1] - a[1]) * M_PER_LAT);
  let flowMax = 0;
  for (const f of edgesFile.features) {
    if (!f.geometry || f.geometry.type !== 'LineString') continue;
    const c = f.geometry.coordinates;
    const p = f.properties || {};
    const times = [p.dist_m || 0];
    for (let i = 1; i < c.length; i++) times.push(times[i - 1] + metres(c[i - 1], c[i]));
    D.tMax = Math.max(D.tMax, times[times.length - 1]);
    const flow = clamp01(p.flow || 0);
    flowMax = Math.max(flowMax, flow);
    D.edges.push({ path: c.map((q) => [q[0], q[1], 3]), times, flow });
  }
  for (const e of D.edges) e.w = 5 + 28 * Math.sqrt(e.flow / (flowMax || 1));
}

// When the river flood reaches a building: the rank of the water cell under it (deepest cells first, 0 to 1).
// A building on cleared land with no river water under it gets 3 and is never marked by this flood.
{
  const rankOf = new Map(D.water.map((c) => [c.cell, c.rank]));
  for (const d of D.bLeaving) {
    const r = rankOf.get(g50.index(d.pos[0], d.pos[1]));
    d.markOrder = r == null ? 3 : r;
  }
}
D.ground = gLand ? groundImage(gLand) : null;
D.bStay = [...D.bStatic, ...D.bReceiving]; // every building the plan keeps
D.bTint = [];

/**
 * The flood as soft pictures, for palettes that show the depth in steps: the 50 m cells are blurred
 * and cut off at a wandering threshold, so no single square shows. One picture per level of the
 * spreading flood (deepest cells first); the layer fades from one level to the next.
 */
let waterSoft = null;
function buildWaterSoft(steps) {
  const key = steps.map((c) => c.join(',')).join('|');
  if (waterSoft && waterSoft.key === key) return waterSoft;
  const W = g50.width * WATER_PX;
  const H = g50.height * WATER_PX;
  const canvas = () => {
    const c = document.createElement('canvas');
    c.width = W;
    c.height = H;
    return c;
  };
  const N = WATER_PX * 5;
  const noise = (x, y) => {
    const gx = Math.floor(x / N);
    const gy = Math.floor(y / N);
    const fx = smooth(x / N - gx);
    const fy = smooth(y / N - gy);
    const v = (i, j) => hash(i * 733 + j * 1289, 43);
    return lerp(lerp(v(gx, gy), v(gx + 1, gy), fx), lerp(v(gx, gy + 1), v(gx + 1, gy + 1), fx), fy);
  };
  const css = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;
  const cum = [];
  const mask = canvas();
  const colour = canvas();
  const mctx = mask.getContext('2d');
  const cctx = colour.getContext('2d');
  mctx.fillStyle = '#000';
  mctx.fillRect(0, 0, W, H);
  cctx.fillStyle = css(steps[0]);
  cctx.fillRect(0, 0, W, H);
  let next = 0; // cells are sorted by depth, deepest first
  for (let k = 0; k < WATER_LEVELS; k++) {
    const until = (k + 1) / WATER_LEVELS;
    for (; next < D.water.length && D.water[next].rank <= until; next++) {
      const c = D.water[next];
      const x = (c.cell % g50.width) * WATER_PX;
      const y = Math.floor(c.cell / g50.width) * WATER_PX;
      mctx.fillStyle = '#fff';
      mctx.fillRect(x, y, WATER_PX, WATER_PX);
      cctx.fillStyle = css(steps[c.d < 1 ? 0 : c.d < 3 ? 1 : 2]);
      cctx.fillRect(x, y, WATER_PX, WATER_PX);
    }
    const out = canvas();
    const octx = out.getContext('2d');
    octx.filter = `blur(${WATER_PX * 0.9}px)`;
    octx.drawImage(colour, 0, 0);
    const col = octx.getImageData(0, 0, W, H);
    octx.clearRect(0, 0, W, H);
    octx.drawImage(mask, 0, 0);
    const msk = octx.getImageData(0, 0, W, H).data;
    const px = col.data;
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = (y * W + x) * 4;
        const cut = 0.34 + 0.26 * noise(x, y);
        px[i + 3] = Math.round(255 * smooth(clamp01((msk[i] / 255 - cut) / 0.12)));
      }
    }
    octx.filter = 'none';
    octx.clearRect(0, 0, W, H);
    octx.putImageData(col, 0, 0);
    cum.push(out);
  }
  waterSoft = { key, cum, work: [canvas(), canvas()], flip: 0, shown: '', current: null, bounds: [g50.west, g50.north - g50.height * g50.dy, g50.west + g50.width * g50.dx, g50.north] };
  return waterSoft;
}
/** The picture of the flood at a level from 0 to 1: the levels below in full, the next one fading in. */
function waterPicture(level) {
  const w = waterSoft;
  const x = clamp01(level) * WATER_LEVELS;
  const k = Math.min(WATER_LEVELS - 1, Math.floor(x));
  const f = level >= 1 ? 1 : smooth(x - k);
  const key = `${k}:${Math.round(f * 250)}`;
  if (key === w.shown && w.current) return w.current;
  w.shown = key;
  w.flip = 1 - w.flip;
  const c = w.work[w.flip]; // a different canvas than last time, so the layer takes the new picture
  const ctx = c.getContext('2d');
  ctx.clearRect(0, 0, c.width, c.height);
  ctx.globalAlpha = 1;
  if (k > 0) ctx.drawImage(w.cum[k - 1], 0, 0);
  ctx.globalAlpha = f;
  ctx.drawImage(w.cum[k], 0, 0);
  ctx.globalAlpha = 1;
  w.current = c;
  return c;
}

/**
 * The cleared land as one picture: the 100 m cells are blurred and cut off at a threshold that
 * wanders a little, so the edge is round and irregular and no single square shows.
 */
const parkPictures = new Map();
function parkPicture(color) {
  const key = color.join(',');
  if (parkPictures.has(key)) return parkPictures.get(key);
  const W = g100.width * PARK_PX;
  const H = g100.height * PARK_PX;
  const mask = document.createElement('canvas');
  mask.width = W;
  mask.height = H;
  const mctx = mask.getContext('2d');
  mctx.fillStyle = '#000';
  mctx.fillRect(0, 0, W, H);
  mctx.fillStyle = '#fff';
  for (const cell of freedCells) mctx.fillRect((cell % g100.width) * PARK_PX, Math.floor(cell / g100.width) * PARK_PX, PARK_PX, PARK_PX);
  const soft = document.createElement('canvas');
  soft.width = W;
  soft.height = H;
  const sctx = soft.getContext('2d');
  sctx.filter = `blur(${PARK_PX * 0.7}px)`;
  sctx.drawImage(mask, 0, 0);
  const img = sctx.getImageData(0, 0, W, H);
  const px = img.data;
  // value noise with a period of about three cells moves the threshold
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
      const cut = 0.36 + 0.26 * noise(x, y);
      const a = clamp01((px[i] / 255 - cut) / 0.07);
      px[i] = color[0];
      px[i + 1] = color[1];
      px[i + 2] = color[2];
      px[i + 3] = Math.round(235 * smooth(a));
    }
  }
  sctx.filter = 'none';
  sctx.putImageData(img, 0, 0);
  const out = { image: soft, bounds: [g100.west, g100.north - g100.height * g100.dy, g100.west + g100.width * g100.dx, g100.north] };
  parkPictures.set(key, out);
  return out;
}
D.far = [{ polygon: [[-1.4, 38.6], [0.7, 38.6], [0.7, 40.3], [-1.4, 40.3], [-1.4, 38.6]] }];

// ---------------------------------------------------------------- score
let scoreId = (params.get('dir') || 'B1').toUpperCase();
let score = null;
let orderKey = 0;
const scenes = new Map(((tour && tour.scenes) || []).map((s) => [s.id, s]));

function orderFn(wave) {
  if (!wave || wave.type === 'none') return () => 0;
  const [ox, oy] = wave.origin;
  if (wave.type === 'radial') return (p) => clamp01(Math.hypot((p[0] - ox) * M_PER_LON, (p[1] - oy) * M_PER_LAT) / wave.radius_m);
  const b = (wave.bearing * Math.PI) / 180; // degrees clockwise from north
  const dx = Math.sin(b);
  const dy = Math.cos(b);
  return (p) => clamp01(((p[0] - ox) * M_PER_LON * dx + (p[1] - oy) * M_PER_LAT * dy) / wave.length_m);
}

function setScore(id) {
  if (!scoreFile.scores[id]) id = Object.keys(scoreFile.scores)[0];
  scoreId = id;
  score = scoreFile.scores[id];
  for (const k of Object.keys(LOOK)) delete LOOK[k];
  Object.assign(LOOK, BASE_LOOK, PALETTES[score.palette] || {});
  paletteKey = score.palette || '';
  if (LOOK.waterSteps) buildWaterSoft(LOOK.waterSteps);
  const order = orderFn(score.wave);
  for (const list of [D.bLeaving, D.freed, D.moves]) for (const d of list) d.order = order(d.pos);
  const style = score.moves_style || {};
  for (const r of D.moves) {
    const peak = Math.max(60, r.length * (style.height || 0));
    r.path = style.height > 0 ? r.flat.map((q, k) => [q[0], q[1], 2 + r.unit[k] * peak]) : r.flat;
    r.t0 = (score.wave && score.wave.type !== 'none' ? r.order : hash(r.i, 7)) * (1 - r.travel);
    r.times = r.u.map((u) => r.t0 + r.travel * u);
  }
  D.featured = [];
  D.restFlows = [];
  D.marks = [];
  if (score.flows) prepareFlows(score.flows);
  orderKey++;
  snapshotFor = -1;
  dirty = true;
}

/**
 * Flows that play one after another. The track `moves` is their clock: the featured flows share its
 * first part in turn, every other flow follows together in the last part.
 * Inside its turn a flow shows: the line, then its marks leaving one by one, then their arrival.
 */
function prepareFlows(cfg) {
  const [cx, cy] = cfg.centre;
  const near = (q) => Math.hypot((q[0] - cx) * M_PER_LON, (q[1] - cy) * M_PER_LAT) <= cfg.radius_m;
  const candidates = D.flows.filter((f) => near(f.from) && near(f.to) && f.length >= (cfg.min_m || 0) && f.length <= (cfg.max_m || Infinity)).sort((a, b) => b.residents - a.residents);
  const usedFrom = new Set();
  const usedTo = new Set();
  const featured = [];
  for (const f of candidates) {
    if (featured.length >= cfg.count) break;
    if (usedFrom.has(f.fromBlock) || usedTo.has(f.toBlock)) continue; // one flow per block at each end reads clearly
    usedFrom.add(f.fromBlock);
    usedTo.add(f.toBlock);
    featured.push(f);
  }
  // play order: along one direction across the picture, so the eye travels once
  const sweep = ((cfg.sweep_bearing ?? 0) * Math.PI) / 180;
  const along = (f) => (f.from[0] - cx) * M_PER_LON * Math.sin(sweep) + (f.from[1] - cy) * M_PER_LAT * Math.cos(sweep);
  featured.sort((a, b) => along(a) - along(b));
  const share = cfg.featured_share ?? 0.86;
  const per = cfg.residents_per_mark || 800;
  const arcs = cfg.marks === 'blocks';
  const set = new Set(featured);
  const timing = (f, t0, t1, isFeatured) => {
    const w = t1 - t0;
    f.featured = isFeatured;
    f.t0 = t0;
    f.t1 = t1;
    f.dep0 = t0 + 0.26 * w; // first mark leaves
    f.depN = t0 + 0.6 * w; // last mark leaves
    f.travel = 0.32 * w;
    f.peak = arcs ? Math.max(110, 0.22 * f.length) : 0;
    f.path = [];
    f.lineTimes = [];
    for (let k = 0; k <= FLOW_SEGMENTS; k++) {
      const u = k / FLOW_SEGMENTS;
      const q = flowPoint(f, u);
      f.path.push([q[0], q[1], 10 + Math.sin(Math.PI * u) * f.peak]);
      f.lineTimes.push(t0 + (0.06 + 0.3 * u) * w);
    }
  };
  featured.forEach((f, k) => timing(f, (k * share) / featured.length, ((k + 1) * share) / featured.length, true));
  const rest = D.flows.filter((f) => !set.has(f));
  for (const f of rest) timing(f, share + 0.02, 1, false);
  D.featured = featured;
  D.restFlows = rest;
  for (const f of featured) {
    const count = Math.max(2, Math.min(12, Math.round(f.residents / per)));
    f.marks = count;
    for (let j = 0; j < count; j++) {
      const dep = f.dep0 + ((f.depN - f.dep0) * j) / (count - 1);
      D.marks.push({ f, j, dep, arr: dep + f.travel });
    }
  }
  // buildings follow the flow of their block: they go when its marks leave, and change when they arrive
  const leaveOf = new Map();
  const arriveOf = new Map();
  for (const f of [...rest, ...featured]) {
    leaveOf.set(f.fromBlock, f);
    arriveOf.set(f.toBlock, f);
  }
  const restStart = share + 0.02;
  D.bLeaving.forEach((d, i) => {
    const f = leaveOf.get(d.block);
    d.order = f ? f.dep0 + (f.depN - f.dep0 + f.travel * 0.5) * hash(i, 21) : restStart + (1 - restStart) * (0.2 + 0.6 * hash(i, 21));
  });
  // Buildings around a landing point change with the arrivals: nearest first, each to its own degree,
  // fewer towards the edge. So the tinted buildings form an irregular patch around the point where the
  // marks land, and nothing is tinted where no flow is shown.
  for (const d of D.bStay) d.orderStay = 2;
  const tint = [];
  for (const f of featured) {
    const R = Math.max(TINT_MIN_M, Math.min(TINT_MAX_M, TINT_RADIUS_M * Math.sqrt(f.residents)));
    const near2 = [];
    D.bStay.forEach((d, i) => {
      if (d.orderStay < 2) return; // already part of another landing
      const dist = Math.hypot((d.pos[0] - f.to[0]) * M_PER_LON, (d.pos[1] - f.to[1]) * M_PER_LAT);
      if (dist <= R) near2.push({ d, i, dist });
    });
    const inDistricts = near2.filter((x) => x.d.intake);
    f.tintRadius = R;
    f.tintDistrictsOnly = inDistricts.length >= 12;
    for (const x of inDistricts.length >= 12 ? inDistricts : near2) {
      // near the landing point almost every building changes, towards the edge fewer and fewer
      const chance = Math.pow(1 - Math.pow(x.dist / R, 2), 0.6);
      if (hash(x.i, 31) > chance) continue;
      const degree = hash(x.i, 32); // how strongly this building is tinted
      const order = f.dep0 + f.travel + (f.depN - f.dep0) * (0.15 + 0.85 * (x.dist / R));
      x.d.orderStay = order;
      tint.push({ polygon: x.d.polygon, h: x.d.h * (1 + RECEIVE_GROW * (0.4 + 0.6 * degree)), color: mixRgb(LOOK.receiving, LOOK.receivingDeep || LOOK.receiving, degree).map(Math.round), order });
    }
    // arrowhead at the landing point, along the last stretch of the path
    const a = flowPoint(f, 0.94);
    const dx = (f.to[0] - a[0]) * M_PER_LON;
    const dy = (f.to[1] - a[1]) * M_PER_LAT;
    const len = Math.hypot(dx, dy) || 1;
    const ux = dx / len;
    const uy = dy / len;
    const at = (along, side) => [f.to[0] + (ux * along - uy * side) / M_PER_LON, f.to[1] + (uy * along + ux * side) / M_PER_LAT, 11];
    f.head = [at(0, 0), at(-HEAD_M, HEAD_M * 0.45), at(-HEAD_M * 0.72, 0), at(-HEAD_M, -HEAD_M * 0.45), at(0, 0)];
    f.headAt = f.t0 + 0.36 * (f.t1 - f.t0);
  }
  D.bTint = tint;
}

// ---------------------------------------------------------------- captions
function captionAt(t) {
  for (const c of score.captions || []) {
    if (t < c.from || t > c.to) continue;
    const scene = scenes.get(c.scene);
    if (!scene) continue;
    const text = c.step != null ? ((scene.steps || [])[c.step] || {}).caption : scene.caption;
    if (!text) continue;
    let share = 1;
    if (c.count && c.count !== 'none' && c.follow) {
      share = clamp01(trackAt(score.tracks[c.follow], t));
      if (c.count === 'steps') share = Math.floor(share * (c.steps || 10) + 1e-9) / (c.steps || 10);
    }
    let first = true;
    const html = String(text).replace(/\{\{\s*([^}]+?)\s*\}\}/g, (m, key) => {
      const n = numbers.verified(key);
      if (!n) return '<b>receipt missing</b>';
      const k = first ? share : 1;
      first = false;
      const v = n.value * k;
      return `<b>${Number.isInteger(n.value) ? INT.format(Math.round(v)) : TWO.format(v)}</b>`;
    });
    const a = Math.min(clamp01((t - c.from) / Math.max(0.001, c.in_s || 0.3)), clamp01((c.to - t) / Math.max(0.001, c.out_s || 0.3)));
    return { html, alpha: CURVES.out ? CURVES.out(a) : a };
  }
  return null;
}

const captionBox = document.getElementById('caption');
const captionText = document.getElementById('caption-text');
let shownCaption = '';
function drawCaption(t) {
  const c = params.get('caption') === '0' ? null : captionAt(t);
  if (!c) {
    captionBox.style.opacity = '0';
    return;
  }
  if (c.html !== shownCaption) {
    shownCaption = c.html;
    captionText.innerHTML = c.html;
  }
  captionBox.style.opacity = String(c.alpha);
  captionBox.style.transform = `translateY(${(1 - c.alpha) * 10}px)`;
}

// ---------------------------------------------------------------- deck
const SHADOW = params.get('shadow') === '1';
const sun = new deck.DirectionalLight({ color: [255, 250, 240], intensity: 0.85, direction: [0.6, 1, -1.4], _shadow: SHADOW });
const lighting = new deck.LightingEffect({
  ambient: new deck.AmbientLight({ color: [255, 255, 255], intensity: 1 }),
  sun,
  fill: new deck.DirectionalLight({ color: [220, 232, 255], intensity: 0.18, direction: [-1, -0.4, -0.6] })
});
if (SHADOW) lighting.shadowColor = [20, 30, 50, 0.22];
const filterExt = new deck.DataFilterExtension({ filterSize: 1 });
const filterExt2 = new deck.DataFilterExtension({ filterSize: 2 });
const NAV = params.get('nav') === 'tuned'
  ? { inertia: Number(params.get('inertia')) || 600, scrollZoom: { smooth: true, speed: Number(params.get('zoomspeed')) || 0.003 }, dragRotate: true, touchRotate: true, keyboard: true }
  : { inertia: 250, touchRotate: true, dragRotate: true }; // the twin's settings today (core/main.js)

const WIRE = params.get('wire') !== '0'; // fine roof and wall lines, so light buildings read on a light ground

const dissolve = document.getElementById('dissolve');
const dctx = dissolve.getContext('2d');
let snapshotFor = -1; // index of the shot whose incoming dissolve the copied picture belongs to
let armed = -1;
let playing = false;
let dirty = true;
let fixed = true; // false once the user may move the camera freely
let stepping = false; // true while a recorder sets the time of every frame with study.step(t)

setScore(scoreId);
let t = params.has('t') ? Math.max(0, Number(params.get('t')) || 0) : 0;
let currentView = cameraAt(score.camera, t);

const deckgl = new deck.Deck({
  parent: document.getElementById('map'),
  views: new deck.MapView({ repeat: false }),
  initialViewState: { ...currentView, ...LIMITS },
  controller: NAV,
  effects: [lighting],
  useDevicePixels: params.has('dpr') ? Number(params.get('dpr')) : true,
  layers: [],
  onViewStateChange: ({ viewState }) => {
    for (const k of VIEW_KEYS) currentView[k] = viewState[k];
  },
  onAfterRender: () => {
    // Copy the outgoing picture during the last moments before a dissolve. The copy is the still
    // the incoming shot fades in over.
    if (armed < 0) return;
    const c = deckgl.getCanvas();
    if (!c || !c.width) return;
    if (dissolve.width !== c.width || dissolve.height !== c.height) {
      dissolve.width = c.width;
      dissolve.height = c.height;
    }
    dctx.clearRect(0, 0, c.width, c.height);
    dctx.drawImage(c, 0, 0);
    snapshotFor = armed;
  },
  onError: (error, layer) => console.error('[study] deck error', layer ? layer.id : '', error)
});

function layersAt(S) {
  const L = deck;
  const overlay = { depthCompare: 'always', depthWriteEnabled: false };
  const softWater = !!(LOOK.waterSteps && waterSoft);
  const markByWater = score.mark === 'water'; // buildings take the colour of the zone as the water reaches them
  const W = S.water * (1 + MARK_SOFT);
  const circles = score.tracks.origins ? S.origins : S.affected; // the circles at the origins appear with this
  const wave = score.wave && score.wave.type !== 'none';
  const soft = (score.wave && score.wave.soft) || 0.12;
  const open = [-1, 2];
  // appearing in order: shown while order <= front
  const front = S.green * (1 + soft);
  // disappearing in order: shown while order >= gone
  const gone = S.vacate * (1 + soft) - soft;
  const waterFront = S.water * (1 + WATER_SOFT);
  const style = score.moves_style || {};
  const trail = style.trail || 0.2;
  const tokens = style.kind === 'tokens';
  const flowMode = !!score.flows;
  const P = S.moves; // the clock of the flows
  const FS = 0.02; // soft edge of buildings that go or change with their flow
  const blocks = flowMode && score.flows.marks === 'blocks';
  const markState = (m) => clamp01((P - m.dep) / (m.arr - m.dep));
  return [
    // Everything flat on the ground is drawn in this order without a depth test. With a depth test, layers at
    // the same height fight for each pixel and the streets flicker while the camera moves.
    new L.SolidPolygonLayer({ id: 'far', data: D.far, getPolygon: (d) => d.polygon, getFillColor: LOOK.far, material: false, parameters: overlay }),
    D.ground && new L.BitmapLayer({ id: 'ground', image: D.ground.image, bounds: D.ground.bounds, parameters: overlay }),
    // streets never thinner than one pixel: a thinner line appears and disappears from frame to frame
    new L.PathLayer({ id: 'roads', data: D.roads, getPath: (d) => d.path, getWidth: (d) => d.w, widthUnits: 'meters', widthMinPixels: 1, getColor: (d) => d.color, capRounded: true, jointRounded: true, parameters: overlay }),
    flowMode && S.green > 0 && new L.BitmapLayer({ id: 'freed-soft', ...parkPicture(LOOK.park || LOOK.parkRiver), opacity: 0.92 * S.green, parameters: overlay }),
    new L.SolidPolygonLayer({
      id: 'freed', data: D.freed, getPolygon: (d) => d.polygon, getFillColor: (d) => LOOK.park || d.color, material: false, parameters: overlay,
      visible: S.green > 0 && !flowMode,
      opacity: wave ? 0.92 : 0.92 * S.green,
      getFilterValue: (d) => d.order, updateTriggers: { getFilterValue: orderKey, getFillColor: paletteKey },
      filterRange: wave ? [-1, front] : open, filterSoftRange: wave ? [-1, front - soft] : open,
      extensions: [filterExt]
    }),
    softWater && S.water > 0 && new L.BitmapLayer({ id: 'water-soft', image: waterPicture(S.water), bounds: waterSoft.bounds, opacity: 0.9 * S.water_alpha, parameters: overlay }),
    new L.SolidPolygonLayer({
      id: 'standing', data: D.standing, getPolygon: (d) => d.ring, getFillColor: LOOK.waterBody, material: false, parameters: overlay,
      visible: S.water > 0 && !softWater, opacity: smooth(Math.min(1, S.water / 0.08)) * S.water_alpha
    }),
    new L.SolidPolygonLayer({
      id: 'water', data: D.water, getPolygon: (d) => d.ring, extruded: true, material: false,
      getElevation: (d) => d.d, elevationScale: DEPTH_SCALE * (WATER_FLOOR + (1 - WATER_FLOOR) * S.water),
      getFillColor: (d) => (LOOK.waterSteps ? LOOK.waterSteps[d.d < 1 ? 0 : d.d < 3 ? 1 : 2] : d.color), updateTriggers: { getFillColor: paletteKey },
      visible: S.water > 0 && !softWater, opacity: 0.86 * S.water_alpha,
      getFilterValue: (d) => d.rank, filterRange: [-1, waterFront], filterSoftRange: [-1, waterFront - WATER_SOFT],
      extensions: [filterExt],
      getPolygonOffset: ({ layerIndex }) => [0, -layerIndex * 100 - WATER_LIFT_M * 200]
    }),
    !flowMode && new L.SolidPolygonLayer({ id: 'b-static', data: D.bStatic, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h, getFillColor: LOOK.building, material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine }),
    !flowMode && new L.SolidPolygonLayer({
      id: 'b-receiving', data: D.bReceiving, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h,
      elevationScale: 1 + RECEIVE_GROW * S.receive,
      getFillColor: mixRgb(LOOK.building, LOOK.receiving, S.receive).map(Math.round), material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine
    }),
    // with flows: every building the plan keeps, and tinted copies around the landing points. A building
    // changes when the marks of its flow arrive: the plain one goes, the tinted and taller one comes.
    flowMode && new L.SolidPolygonLayer({
      id: 'b-stay', data: D.bStay, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h,
      getFillColor: LOOK.building, material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine,
      getFilterValue: (d) => d.orderStay, updateTriggers: { getFilterValue: orderKey },
      filterRange: [P, 3], filterSoftRange: [P + FS, 3], extensions: [filterExt]
    }),
    flowMode && P > 0 && new L.SolidPolygonLayer({
      id: 'b-tint', data: D.bTint, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h,
      getFillColor: (d) => d.color, material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine,
      getFilterValue: (d) => d.order,
      filterRange: [-1, P], filterSoftRange: [-1, P - FS], extensions: [filterExt]
    }),
    !(flowMode && markByWater) && new L.SolidPolygonLayer({
      id: 'b-leaving', data: D.bLeaving, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h,
      getFillColor: mixRgb(LOOK.building, LOOK.affected, S.affected).map(Math.round), material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine,
      visible: flowMode ? P < 1 : S.vacate < 1,
      // without a wave all leaving buildings sink together and fade at the end of the way down
      elevationScale: wave || flowMode ? 1 : Math.max(0.02, 1 - S.vacate),
      opacity: wave || flowMode ? 1 : 1 - S.vacate * S.vacate * S.vacate,
      getFilterValue: (d) => d.order, updateTriggers: { getFilterValue: orderKey },
      filterRange: flowMode ? [P, 2] : wave ? [gone, 2] : open, filterSoftRange: flowMode ? [P + FS, 2] : wave ? [gone + soft, 2] : open,
      extensions: [filterExt]
    }),
    // Marking that follows the water: each leaving building is drawn plain until the flood reaches it and in the
    // colour of the zone from then on. Two values filter it: when it leaves, and when the water marks it.
    flowMode && markByWater && P < 1 && new L.SolidPolygonLayer({
      id: 'b-leaving-plain', data: D.bLeaving, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h,
      getFillColor: LOOK.building, material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine,
      getFilterValue: (d) => [d.order, d.markOrder], updateTriggers: { getFilterValue: orderKey },
      filterRange: [[P, 2], [W, 4]], filterSoftRange: [[P + FS, 2], [W + MARK_SOFT, 4]], extensions: [filterExt2]
    }),
    flowMode && markByWater && P < 1 && S.water > 0 && new L.SolidPolygonLayer({
      id: 'b-leaving-marked', data: D.bLeaving, getPolygon: (d) => d.polygon, extruded: true, getElevation: (d) => d.h,
      getFillColor: LOOK.affected, material: BUILDING_MATERIAL, wireframe: WIRE, getLineColor: LOOK.buildingLine,
      getFilterValue: (d) => [d.order, d.markOrder], updateTriggers: { getFilterValue: orderKey },
      filterRange: [[P, 2], [-1, W]], filterSoftRange: [[P + FS, 2], [-1, W - MARK_SOFT]], extensions: [filterExt2]
    }),
    // ---- flows: every other flow as a hairline, the featured ones with circles, a line and marks
    // where residents leave: the outline stays, so the origin can still be read when everyone has left
    flowMode && circles > 0 && new L.ScatterplotLayer({
      id: 'flow-from-outline', data: D.featured, getPosition: (d) => [d.from[0], d.from[1], 6],
      getRadius: (d) => d.radius * CURVES.out(circles), radiusUnits: 'meters', filled: false, stroked: true,
      getLineColor: [...LOOK.from, 150], getLineWidth: 1.5, lineWidthUnits: 'pixels',
      parameters: overlay, updateTriggers: { getRadius: [circles, orderKey], getPosition: orderKey }
    }),
    flowMode && (circles > 0 || P > 0) && new L.ScatterplotLayer({
      id: 'flow-from', data: D.featured, getPosition: (d) => [d.from[0], d.from[1], 6],
      // the circle shows the residents who still live here: it appears with the marked buildings and shrinks as the marks leave
      getRadius: (d) => d.radius * CURVES.out(circles) * Math.sqrt(1 - clamp01((P - d.dep0) / (d.depN - d.dep0))),
      radiusUnits: 'meters', getFillColor: [...LOOK.from, 110], stroked: true, getLineColor: [...LOOK.from, 255], getLineWidth: 2.5, lineWidthUnits: 'pixels',
      parameters: overlay, updateTriggers: { getRadius: [P, circles, orderKey], getPosition: orderKey }
    }),
    flowMode && P > 0 && new L.ScatterplotLayer({
      id: 'flow-to', data: D.featured, getPosition: (d) => [d.to[0], d.to[1], 6],
      // the circle shows the residents who have arrived
      getRadius: (d) => d.radius * Math.sqrt(clamp01((P - (d.dep0 + d.travel)) / (d.depN - d.dep0))),
      radiusUnits: 'meters', getFillColor: [...LOOK.to, 110], stroked: true, getLineColor: [...LOOK.to, 255], getLineWidth: 2.5, lineWidthUnits: 'pixels',
      parameters: overlay, updateTriggers: { getRadius: [P, orderKey], getPosition: orderKey }
    }),
    flowMode && P > 0 && new L.TripsLayer({
      id: 'flow-lines', data: D.featured, getPath: (d) => d.path, getTimestamps: (d) => d.lineTimes,
      currentTime: P, trailLength: 10, fadeTrail: false, getColor: LOOK.moves, getWidth: 12, widthUnits: 'meters', widthMinPixels: 2,
      capRounded: true, jointRounded: true, opacity: 0.85, parameters: blocks ? {} : overlay, updateTriggers: { getPath: orderKey, getTimestamps: orderKey }
    }),
    flowMode && P > 0 && new L.SolidPolygonLayer({
      id: 'flow-heads', data: D.featured, getPolygon: (d) => d.head, material: false, parameters: overlay,
      getFillColor: (d) => [...LOOK.moves, P >= d.headAt ? 230 : 0], updateTriggers: { getFillColor: [P, orderKey], getPolygon: orderKey }
    }),
    // marks as dots: they slide along the line and change from the colour of the zone to the colour of the safe district
    flowMode && !blocks && P > 0 && P < 1 && new L.ScatterplotLayer({
      id: 'flow-dots', data: D.marks,
      getPosition: (m) => {
        const q = flowPoint(m.f, smooth(markState(m)));
        return [q[0], q[1], 12];
      },
      getFillColor: (m) => {
        const u = markState(m);
        return [...mixRgb(LOOK.from, LOOK.to, smooth(u)).map(Math.round), u > 0 && u < 1 ? 255 : 0];
      },
      getLineColor: (m) => {
        const u = markState(m);
        return [255, 255, 255, u > 0 && u < 1 ? 255 : 0];
      },
      getRadius: 44, radiusUnits: 'meters', radiusMinPixels: 6, stroked: true, getLineWidth: 1.8, lineWidthUnits: 'pixels',
      parameters: overlay, updateTriggers: { getPosition: [P, orderKey], getFillColor: [P, orderKey], getLineColor: [P, orderKey] }
    }),
    // marks as blocks: each lifts off, flies over the city and lands on the stack of its district
    blocks && P > 0 && new L.ColumnLayer({
      id: 'flow-blocks', data: D.marks, diskResolution: 4, angle: 45, radius: BLOCK_RADIUS_M, extruded: true,
      getPosition: (m) => {
        const u = markState(m);
        if (u <= 0) return [m.f.from[0], m.f.from[1], -900];
        const e = smooth(u);
        const q = flowPoint(m.f, e);
        return [q[0], q[1], 4 + Math.sin(Math.PI * e) * m.f.peak + e * m.j * (BLOCK_HEIGHT_M + 4)];
      },
      getElevation: BLOCK_HEIGHT_M,
      getFillColor: (m) => mixRgb(LOOK.from, LOOK.to, smooth(markState(m))).map(Math.round),
      material: { ambient: 0.7, diffuse: 0.5, shininess: 8, specularColor: [30, 30, 30] },
      updateTriggers: { getPosition: [P, orderKey], getFillColor: [P, orderKey] }
    }),
    D.edges.length && S.network > 0 && new L.TripsLayer({
      id: 'network', data: D.edges, getPath: (d) => d.path, getTimestamps: (d) => d.times,
      currentTime: S.network * D.tMax, trailLength: D.tMax * 2, fadeTrail: false,
      getColor: LOOK.network, getWidth: (d) => d.w, widthUnits: 'meters', widthMinPixels: 1.4, capRounded: true, jointRounded: true, opacity: 0.96
    }),
    D.edges.length && S.network > 0 && S.network < 1 && new L.TripsLayer({
      id: 'network-tip', data: D.edges, getPath: (d) => d.path, getTimestamps: (d) => d.times,
      currentTime: S.network * D.tMax, trailLength: D.tMax * 0.04, fadeTrail: true,
      getColor: LOOK.networkTip, getWidth: (d) => d.w * 1.7, widthUnits: 'meters', widthMinPixels: 2.4, capRounded: true, jointRounded: true
    }),
    S.moves_lines > 0 && new L.PathLayer({
      id: 'moves-lines', data: D.movesMajor, getPath: (d) => d.path, getWidth: (d) => d.width * 1.1, widthUnits: 'meters', widthMinPixels: 0.8,
      getColor: LOOK.moves, opacity: 0.62 * S.moves_lines, capRounded: true, jointRounded: true, updateTriggers: { getPath: orderKey }
    }),
    !flowMode && !tokens && S.moves > 0 && S.moves < 1 && new L.TripsLayer({
      id: 'moves', data: D.moves, getPath: (d) => d.path, getTimestamps: (d) => d.times,
      currentTime: S.moves * (1 + trail), trailLength: trail, fadeTrail: true,
      getColor: LOOK.moves, getWidth: (d) => d.width, widthUnits: 'meters', widthMinPixels: 1.6,
      capRounded: true, jointRounded: true, opacity: 0.8,
      updateTriggers: { getPath: orderKey, getTimestamps: orderKey }
    }),
    // tokens: one dot per move slides over the ground from its block to its district
    !flowMode && tokens && S.moves > 0 && S.moves < 1 && new L.ScatterplotLayer({
      id: 'moves-tokens', data: D.moves,
      getPosition: (d) => {
        const e = smooth(clamp01((S.moves - d.t0) / d.travel));
        return [lerp(d.from[0], d.to[0], e), lerp(d.from[1], d.to[1], e), 8];
      },
      getFillColor: (d) => {
        const u = (S.moves - d.t0) / d.travel;
        return [LOOK.moves[0], LOOK.moves[1], LOOK.moves[2], u > 0 && u < 1 ? 235 : 0];
      },
      getLineColor: (d) => {
        const u = (S.moves - d.t0) / d.travel;
        return [255, 255, 255, u > 0 && u < 1 ? 235 : 0];
      },
      getRadius: (d) => d.width * 3.6, radiusUnits: 'meters', radiusMinPixels: 4.5,
      stroked: true, getLineWidth: 1.5, lineWidthUnits: 'pixels',
      updateTriggers: { getPosition: S.moves, getFillColor: S.moves, getLineColor: S.moves }
    })
  ];
}

function stateAt(time) {
  const S = {};
  for (const name of ['water', 'vacate', 'green', 'moves', 'moves_lines', 'receive', 'network', 'affected', 'origins']) S[name] = clamp01(trackAt(score.tracks[name], time, 0));
  S.water_alpha = clamp01(trackAt(score.tracks.water_alpha, time, 1));
  return S;
}

const haze = document.getElementById('haze');
function draw(time, { camera = true } = {}) {
  dirty = false;
  const cam = score.camera;
  if (camera) {
    currentView = cameraAt(cam, time);
    deckgl.setProps({ initialViewState: { ...currentView, ...LIMITS } });
  }
  deckgl.setProps({ layers: layersAt(stateAt(time)) });
  haze.style.opacity = String(clamp01((currentView.pitch - 28) / 28));
  drawCaption(time);

  // dissolve between shots: the still of the outgoing shot fades out over the incoming one
  armed = -1;
  let veil = 0;
  if (cam.mode === 'shots') {
    const i = shotIndexAt(cam, time);
    const s = cam.shots[i];
    const next = cam.shots[i + 1];
    if ((playing || stepping) && next && next.in === 'dissolve' && time >= next.from - SNAPSHOT_LEAD_S) armed = i + 1;
    if (s.in === 'dissolve' && snapshotFor === i) veil = 1 - CURVES.inOut(clamp01((time - s.from) / (s.in_s || 0.6)));
    // The outgoing picture is a still. Scaled on at the zoom speed of its shot, it does not stand while it fades.
    const before = cam.shots[i - 1];
    const lastKeys = before && before.keys ? before.keys.slice(-2) : null;
    const zoomRate = lastKeys ? (lastKeys[1].zoom - lastKeys[0].zoom) / (lastKeys[1].t - lastKeys[0].t) : before ? (({ ...before.start, ...(before.end || {}) }).zoom - before.start.zoom) / (before.to - before.from) : 0;
    dissolve.style.transform = veil > 0 ? `scale(${Math.pow(2, zoomRate * (time - s.from))})` : 'none';
  }
  dissolve.style.opacity = String(veil);
}

// ---------------------------------------------------------------- frame loop
let last = null;
let fps = 0;
const events = [];
function emit(type) {
  events.push({ type, dir: scoreId, t });
  try {
    window.dispatchEvent(new CustomEvent('study', { detail: { type, dir: scoreId, t } }));
  } catch (e) {
    /* no listeners needed */
  }
}

function frame(now) {
  if (last == null) last = now;
  const dt = Math.min(0.25, Math.max(0, (now - last) / 1000));
  last = now;
  if (dt > 0) fps = fps ? fps * 0.9 + (1 / dt) * 0.1 : 1 / dt;
  if (playing) {
    t += dt;
    if (t >= score.duration_s) {
      t = score.duration_s;
      draw(t);
      playing = false;
      emit('end');
      if (params.get('loop') === '1') play();
    } else draw(t);
  } else if (dirty) {
    draw(t, { camera: fixed });
  }
  if (params.get('hud') === '1') say(`${scoreId} ${score.title}\nt ${t.toFixed(2)} / ${score.duration_s} s\n${fps.toFixed(0)} fps`);
  requestAnimationFrame(frame);
}

function play(id, from = 0) {
  if (id) setScore(String(id).toUpperCase());
  stepping = false;
  t = Math.max(0, Number(from) || 0);
  fixed = true;
  playing = true;
  dirty = true;
  emit('start');
}
function seek(time, id) {
  if (id) setScore(String(id).toUpperCase());
  stepping = false;
  playing = false;
  fixed = true;
  t = Math.max(0, Math.min(score.duration_s, Number(time) || 0));
  dirty = true;
}
/**
 * For a recorder that sets the time of every frame itself: draws the moment `time` as part of a take
 * (dissolves included) and resolves once the picture is on screen. Call it with rising times.
 */
function step(time) {
  playing = false;
  stepping = true;
  fixed = true;
  t = Math.max(0, Math.min(score.duration_s, Number(time) || 0));
  draw(t);
  return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(t))));
}

/** Leave the score: the layers stay as they are, the camera belongs to the user. */
function free() {
  playing = false;
  fixed = false;
  dirty = true;
}

/**
 * The moves of the current score as plain data for other renderers: the flows with their clock, and what
 * a renderer needs to decide for each of its own buildings whether it leaves or is tinted.
 * Written to twin/motion/moves.json by twin/motion/moves_export.mjs.
 */
function exportMoves() {
  if (!score.flows) return null;
  const r6 = (v) => Math.round(v * 1e6) / 1e6;
  const r4 = (v) => Math.round(v * 1e4) / 1e4;
  const share = score.flows.featured_share ?? 0.86;
  const w = 1 - (share + 0.02);
  return {
    palette: { building_in_zone: LOOK.affected, from: LOOK.from, to: LOOK.to, tint_light: LOOK.receiving, tint_deep: LOOK.receivingDeep || LOOK.receiving, park: LOOK.park || LOOK.parkRiver, line: LOOK.moves },
    flows: D.featured.map((f) => ({
      residents: f.residents, length_m: Math.round(f.length), from_block: f.fromBlock, to_block: f.toBlock,
      from: f.from.map(r6), to: f.to.map(r6), ctrl: f.ctrl.map(r6),
      radius_m: Math.round(f.radius), tint_radius_m: Math.round(f.tintRadius), tint_districts_only: f.tintDistrictsOnly,
      t0: r4(f.t0), t1: r4(f.t1), line_from: r4(f.lineTimes[0]), line_to: r4(f.lineTimes[f.lineTimes.length - 1]), head_at: r4(f.headAt),
      dep0: r4(f.dep0), depN: r4(f.depN), travel: r4(f.travel),
      marks: D.marks.filter((m) => m.f === f).map((m) => ({ dep: r4(m.dep), arr: r4(m.arr) }))
    })),
    mark: score.mark || 'affected', // 'water': a leaving building takes the colour of the zone when the water level reaches the rank of its cell
    // every other building on cleared land leaves in this window of the clock
    rest: { dep0: r4(share + 0.02 + 0.26 * w), depN: r4(share + 0.02 + 0.6 * w), travel: r4(0.32 * w) },
    rules: { tint_chance_exponent: 0.6, tint_grow: RECEIVE_GROW, leave_spread: 'order = dep0 + (depN - dep0 + travel / 2) * random', tint_order: 'order = dep0 + travel + (depN - dep0) * (0.15 + 0.85 * distance / tint_radius_m)' }
  };
}
/** What does not depend on the score: the 100 m grid, the cells the plan clears and the cells of districts that take residents in. */
function exportMovesBase() {
  return {
    grid: { west: g100.west, north: g100.north, dx: g100.dx, dy: g100.dy, width: g100.width, height: g100.height, block_cells: BLOCK_CELLS },
    freed_cells: [...freedCells].sort((a, b) => a - b),
    // river flood: the 50 m cells with water and their rank by depth (deepest first, 0 to 1), for marking that follows the water
    water: { grid: { west: g50.west, north: g50.north, dx: g50.dx, dy: g50.dy, width: g50.width, height: g50.height }, cells: D.water.map((c) => c.cell), ranks: D.water.map((c) => Math.round(c.rank * 1e4) / 1e4), soft: MARK_SOFT },
    intake_cells: [...intakeCells].sort((a, b) => a - b)
  };
}

window.study = {
  exportMoves,
  exportMovesBase,
  data: D,
  play,
  seek,
  step,
  free,
  setScore,
  scores: scoreFile.scores,
  events,
  deck: deckgl,
  state: () => ({ dir: scoreId, t, playing, fps, snapshotFor, veil: Number(dissolve.style.opacity) || 0, view: { ...currentView }, counts: { static: D.bStatic.length, leaving: D.bLeaving.length, receiving: D.bReceiving.length, roads: D.roads.length, water: D.water.length, moves: D.moves.length, edges: D.edges.length } })
};

window.addEventListener('keydown', (e) => {
  if (e.key === ' ') {
    e.preventDefault();
    play();
  } else if (['1', '2', '3'].includes(e.key)) play('B' + e.key);
  else if (e.key === 'f') free();
});

requestAnimationFrame(frame);
requestAnimationFrame(() => requestAnimationFrame(() => {
  document.body.dataset.ready = '1';
  if (params.get('autoplay') === '1') play();
  else if (params.get('nav')) free();
}));
