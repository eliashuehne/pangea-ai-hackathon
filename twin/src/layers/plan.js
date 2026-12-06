// Package 5: the plan (housing districts, freed land, the move from today to the plan).
// Contract: twin/README.md. Layer ids start with "plan-".
//
// What state.plan (0 to 1) plays, in this order:
//   1. the land in the counted zones turns green and its planting grows,
//   2. the moves of plan/moves.json travel as arcs from the freed land to the districts
//      (the largest ones clearly, the others faintly; they fade when the plan is complete),
//   3. the districts light up and a stem per district rises with the residents moving in.
// With state.plan at 0 this module draws nothing.
//
// Every number on screen is read at run time from plan/*.json. The constants below are
// display assumptions and are named in the legend.

import { PALETTE, rgb, mix, clamp01, smooth, E1 } from '../core/style.js';
import { SOURCES } from '../core/sources.js';
import * as e1 from './e1/plan.js'; // the look E1, used when E1 is on

// ---- structure of the plan files (scripts/build_plan.py)
const BLOCK_CELLS = 10; // a block of moves.json is 10 x 10 cells of the 100 m grid
const USE_SEPARATOR = ' / '; // new_use in freed_land.geojson joins one use per hazard
// The documented use of freed land: one entry per combination of counted hazards, with the land
// cover the use aims for (target_cover), the reason and the sources. Not in core/sources.js yet.
const FREED_USES_PATH = 'plan/freed_land_uses.json';
const COVER_PATCH = 4; // lattice sites per side of one patch of a single land cover (about 135 m)

// ---- key figures of the plan
// ids: candidate entries in data/numbers.json, first verified one wins. The list holds the ids of the
//      registry on `twin` and the names the data run-up plans to rename three of them to.
//      An id may carry its own scale to the display unit: ['freed.area_m2', 1e-6].
// key: the same figure as the plan declares it in plan/plan_meta.json; scale converts it to `unit`.
// A figure is shown from the registry only when the registry marks it verified with a receipt.
// Otherwise the value of plan_meta.json is shown and labelled as declared by the plan.
const NUMBER_PREFIX = 'valencia.plan.';
const FIGURES = [
  { ids: ['population.residents', 'population.declared'], key: 'population_declared', label: 'Residents housed', unit: 'residents' },
  { ids: ['any_zone.residents'], label: 'Residents in a counted zone with the plan', unit: 'residents' },
  { ids: ['moves.residents', 'moves.residents_moved'], key: 'residents_moved', label: 'Residents who move', unit: 'residents' },
  { ids: ['moves.mean_distance_m'], key: 'move_distance_mean_m', label: 'Mean move', unit: 'm' },
  { ids: ['moves.max_distance_m'], key: 'move_distance_max_m', label: 'Longest move', unit: 'm' },
  { ids: ['freed_land.area_km2', ['freed.area_m2', 1e-6]], key: 'freed_area_m2', scale: 1e-6, label: 'Land freed', unit: 'km²' },
  { ids: [['freed_land.built_m2', 1e-6], ['freed.built_m2_before', 1e-6]], key: 'freed_built_m2_before', scale: 1e-6, label: 'Built footprint freed', unit: 'km²' },
  { ids: ['density.cap_per_ha'], key: 'density_cap_per_ha', label: 'Density cap', unit: 'residents per ha' },
  { ids: [], key: 'max_district_density_per_ha', label: 'Densest district', unit: 'residents per ha' },
  { ids: ['districts.count'], key: 'districts', label: 'Housing districts', unit: 'districts' },
  { ids: ['valencia.green.city_green_area.delta_ha'], label: 'Green area gained with the plan', unit: 'ha' },
  { ids: ['valencia.green.city_green_area.today_ha'], label: 'Green area today', unit: 'ha', cardOnly: true },
  { ids: ['valencia.green.city_green_area.plan_ha'], label: 'Green area with the plan', unit: 'ha', cardOnly: true },
  { ids: ['valencia.green.freed_land.newly_green_ha'], label: 'Freed land that turns green', unit: 'ha', cardOnly: true }
];
// Per counted zone, card only: valencia.plan.<zone>.residents_in_zone and .built_m2_in_zone
const ZONE_FIGURES = [
  { zone: 'flood_river', label: 'river flood zone' },
  { zone: 'flood_coast', label: 'coastal flood zone' },
  { zone: 'wildfire', label: 'wildfire zone' },
  { zone: 'liquefaction', label: 'liquefaction zone' },
  { zone: 'landslide', label: 'landslide zone' }
];
const PLAN_VALUE = 'plan value, not verified yet';
const PLAN_COMPUTED = 'computed by the plan';

// ---- display assumptions (drawings, not data)
const INTAKE_STEM_MAX_M = 340; // height of the stem of the district with the most residents moving in
const INTAKE_STEM_WIDTH_PX = 2.5; // the stem is a line of constant width on screen, so it hides no buildings
const INTAKE_HEAD_RADIUS_M = 26; // the dot on top of a stem
const INTAKE_HEAD_PX = [2.5, 8]; // smallest and largest size of that dot on screen
const INTAKE_BASE_RADIUS_M = 70; // ring on the ground under each stem
const INTAKE_STEPS = 48; // the stems rise in this many steps during the transition
// Planting on land that the river flood reaches (band flood_river of the 100 m grid) goes under
// while the river flood plays, so it does not look as if it stood on the water.
const RIVER_CONTROL = 'river';
const RIVER_BAND = 'flood_river';
const FLOW_ARC_HEIGHT = 0.22; // peak height of a move arc as a share of its length
const FLOW_ARC_MIN_M = 60; // lowest peak, so short moves still read as arcs
const FLOW_MAJOR_SHARE = 0.5; // the largest moves that together carry this share of all moving residents are drawn clearly
const FLOW_WIDTH_MIN_M = 10; // line width of the smallest clearly drawn move
const FLOW_WIDTH_MAX_M = 46; // line width of the largest move (width follows the square root of residents)
const FLOW_MINOR_WIDTH_M = 4; // line width of every other move
const FLOW_DOT_RADIUS = 2.4; // the dot where a clearly drawn move arrives, as a multiple of its line width
const FLOW_SEGMENTS = 22;
const FLOW_TRAIL = 0.22; // length of the travelling light, as a share of the move phase
const PLANT_SPACING_M = 34; // planting sites lie on a lattice of this spacing
const PLANT_LIMIT = 90000; // upper bound of planting sites, the lattice widens beyond it

// ---- timing inside state.plan: [start, end] of each part
const T_FREED = [0.0, 0.42];
const T_PLANTS = [0.22, 1.0];
const T_FLOWS = [0.1, 0.9];
const T_DISTRICTS = [0.3, 0.8];
const T_COLUMNS = [0.42, 1.0];
const FLOW_LINE_OPACITY = 0.42; // the still arcs of the largest moves while they travel
const FLOW_MINOR_OPACITY = 0.045; // the still arcs of every other move
const FLOW_REST_OPACITY = 0.1; // share of the largest arcs that stays visible in the finished plan; the others vanish
const FLOW_REST_WIDTH = 0.1; // in the finished plan the arcs thin out to hairlines
// When the living network is switched on, the plan steps back so the network is the brightest layer.
const NETWORK_CONTROL = 'network';
const DIM_UNDER_NETWORK = 0.7; // share of brightness that outlines, columns and planting give up
const DIM_GROUND_UNDER_NETWORK = 0.35; // share that freed land and the district wash give up
// opacities in the finished plan
const FREED_OPACITY = 0.62;
const PLANT_OPACITY = 0.7;

// ---- looks per use of freed land. A use is matched by words in new_use, so new wordings still land somewhere.
const C = (name, a) => rgb(PALETTE[name], a);
const LAND = mix(C('ground'), C('green'), 0.82); // base tone of freed land: dark, so buildings, streets and the network stay readable
const LEAF = mix(C('green'), C('freed'), 0.42); // base tone of planting
// density: share of lattice sites planted. jitter: 0 = rows, 1 = scattered. height and radius in metres.
const USES = [
  {
    key: 'river park', match: /river|flood/i, label: 'Floodable river park',
    ground: mix(LAND, C('river'), 0.14), plant: mix(LEAF, C('river'), 0.14),
    density: 0.32, jitter: 0.95, height: [9, 22], radius: 8
  },
  {
    key: 'shoreline', match: /shore|tidal|dune|coast/i, label: 'Tidal shoreline and dune park',
    ground: mix(LAND, C('coast'), 0.14), plant: mix(LEAF, C('coast'), 0.2),
    density: 0.2, jitter: 0.95, height: [2, 5], radius: 6
  },
  {
    key: 'orchard', match: /orchard|fire/i, label: 'Irrigated fire break with orchards',
    ground: mix(LAND, C('fire'), 0.07), plant: mix(LEAF, C('warn'), 0.16),
    density: 1, jitter: 0, height: [4, 6], radius: 5.5
  },
  {
    key: 'forest', match: /forest|slope/i, label: 'Slope forest',
    ground: mix(LAND, C('green'), 0.3), plant: mix(LEAF, C('green'), 0.3),
    density: 0.75, jitter: 0.95, height: [12, 24], radius: 9
  }
];
const USE_DEFAULT = {
  key: 'park', match: /./, label: 'Park',
  ground: LAND, plant: LEAF,
  density: 0.3, jitter: 0.95, height: [8, 16], radius: 8
};
const useOf = (text) => USES.find((u) => u.match.test(text)) || USE_DEFAULT;

// Looks by the land cover a documented use aims for (target_cover in plan/freed_land_uses.json,
// WorldCover class names). These are used when that file is present; the word match above is the fallback.
const COVERS = {
  'tree cover': {
    key: 'cover-tree', label: 'Tree cover',
    ground: mix(LAND, C('green'), 0.3), plant: mix(LEAF, C('green'), 0.15),
    density: 0.5, jitter: 0.95, height: [10, 22], radius: 8
  },
  grassland: {
    key: 'cover-grass', label: 'Grassland',
    ground: mix(LAND, C('freed'), 0.14), plant: mix(LEAF, C('freed'), 0.25),
    density: 0.1, jitter: 0.95, height: [1, 2.5], radius: 6
  },
  shrubland: {
    key: 'cover-shrub', label: 'Shrubland',
    ground: mix(LAND, C('freed'), 0.05), plant: mix(LEAF, C('coast'), 0.1),
    density: 0.3, jitter: 0.95, height: [2, 5], radius: 6
  },
  wetland: {
    key: 'cover-wetland', label: 'Wetland',
    ground: mix(LAND, C('river'), 0.24), plant: mix(LEAF, C('coast'), 0.3),
    density: 0.16, jitter: 0.95, height: [1.5, 3.5], radius: 5
  },
  cropland: {
    key: 'cover-crop', label: 'Cropland (orchards and fields)',
    ground: mix(LAND, C('warn'), 0.06), plant: mix(LEAF, C('warn'), 0.16),
    density: 1, jitter: 0, height: [3, 5], radius: 5.5
  }
};
const COVER_DEFAULT = { ...USE_DEFAULT, key: 'cover-other', label: 'Other green cover' };

/** Key of a hazard list in plan/freed_land_uses.json: names sorted and joined with '+' (its key_rule). */
const hazardKey = (hazards) => [...(hazards || [])].map(String).sort().join('+');

const DISTRICT_LOW = mix(C('ground'), C('plan'), 0.45); // wash of the least dense district
const DISTRICT_HIGH = C('plan'); // wash of the densest district
const DISTRICT_LIGHT = mix(C('plan'), C('text'), 0.3); // outlines
const INTAKE_COLOR = mix(C('plan'), C('text'), 0.6); // stems of the residents moving in
const FLOW_COLOR = mix(C('plan'), C('text'), 0.6); // a move from a block that has no freed land in freed_land.geojson
// A move takes the colour of the zone it leaves. Keys are the values of `hazards` in freed_land.geojson.
const FLOW_TINT = 0.4; // share of white light mixed into the zone colour
const ZONES = [
  { match: /river/i, label: 'river flood zone', color: mix(C('river'), C('text'), FLOW_TINT) },
  { match: /coast/i, label: 'coastal flood zone', color: mix(C('coast'), C('text'), FLOW_TINT) },
  { match: /fire/i, label: 'wildfire zone', color: mix(C('fire'), C('text'), FLOW_TINT) },
  { match: /./, label: 'other counted zone', color: mix(C('quake'), C('text'), FLOW_TINT) }
];
const zoneOf = (hazard) => ZONES.find((z) => z.match.test(hazard));
const PLANT_MATERIAL = { ambient: 0.42, diffuse: 0.7, shininess: 6, specularColor: [30, 45, 30] };
const css = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;

// ---- small helpers
const ramp = (p, [a, b]) => smooth(clamp01((p - a) / (b - a)));
const lerp = (a, b, t) => a + (b - a) * t;
const num = (v) => (Number.isFinite(Number(v)) ? Number(v) : 0);
const pad2 = (n) => String(n).padStart(2, '0');

/** Deterministic 0..1 from two integers and a salt. */
function hash(x, y, salt = 0) {
  let h = (Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(salt | 0, 2147483647)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

/** Polygon and MultiPolygon alike: a list of polygons, each a list of rings. */
function polygonsOf(feature) {
  const g = feature && feature.geometry;
  if (!g) return [];
  if (g.type === 'Polygon') return [g.coordinates];
  if (g.type === 'MultiPolygon') return g.coordinates;
  if (g.type === 'GeometryCollection') return (g.geometries || []).flatMap((x) => polygonsOf({ geometry: x }));
  return [];
}

/** Signed area (degrees squared) and centroid of a ring. */
function ringStats(ring) {
  let a = 0;
  let cx = 0;
  let cy = 0;
  for (let i = 0; i < ring.length - 1; i++) {
    const [x0, y0] = ring[i];
    const [x1, y1] = ring[i + 1];
    const k = x0 * y1 - x1 * y0;
    a += k;
    cx += (x0 + x1) * k;
    cy += (y0 + y1) * k;
  }
  if (Math.abs(a) < 1e-18) return { area: 0, cx: ring[0][0], cy: ring[0][1] };
  return { area: a / 2, cx: cx / (3 * a), cy: cy / (3 * a) };
}

/** Area-weighted centroid of a feature (holes are subtracted). */
function centroidOf(polys) {
  let A = 0;
  let X = 0;
  let Y = 0;
  for (const poly of polys) {
    poly.forEach((ring, r) => {
      const s = ringStats(ring);
      const w = Math.abs(s.area) * (r === 0 ? 1 : -1);
      A += w;
      X += s.cx * w;
      Y += s.cy * w;
    });
  }
  if (A <= 0) {
    const first = polys[0] && polys[0][0] && polys[0][0][0];
    return first ? [first[0], first[1]] : null;
  }
  return [X / A, Y / A];
}

/** Centres of the pieces of a feature with their areas: [{at: [lon, lat], w, tag}]. */
function placesOf(polys, tag) {
  return polys.map((poly) => {
    const s = ringStats(poly[0]);
    return { at: [s.cx, s.cy], w: Math.abs(s.area), tag };
  });
}

/** One place out of a list, chosen by area with a number 0..1. */
function pickPlace(places, r) {
  if (!places || !places.length) return null;
  const total = places.reduce((s, p) => s + p.w, 0);
  let acc = 0;
  for (const p of places) {
    acc += p.w;
    if (r * total <= acc) return p;
  }
  return places[places.length - 1];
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
const inPolygon = (x, y, poly) => inRing(x, y, poly[0]) && !poly.slice(1).some((h) => inRing(x, y, h));

/**
 * Outline of a set of polygons that lie on the 100 m grid: edges shared by two polygons
 * cancel, the rest is chained into closed paths. Polygons that do not lie on the grid
 * keep their own rings. Returns a list of paths [[lon, lat], ...].
 */
function outlineOf(polys, grid) {
  const paths = [];
  const edges = new Map(); // "x0,y0>x1,y1" in grid corner units, unit length
  const TOL = 0.02; // share of a cell; sides set back from the boundary (plan v0e, 10 m) are off the grid and keep their own rings
  const corner = ([lon, lat]) => [(lon - grid.west) / grid.dx, (grid.north - lat) / grid.dy];
  const snapped = (v) => Math.abs(v - Math.round(v)) <= TOL;
  for (const poly of polys) {
    const onGrid = poly.every((ring) =>
      ring.every((pt, i) => {
        const [u, v] = corner(pt);
        if (!snapped(u) || !snapped(v)) return false;
        if (i === 0) return true;
        const [pu, pv] = corner(ring[i - 1]);
        return Math.round(u) === Math.round(pu) || Math.round(v) === Math.round(pv); // axis-parallel
      })
    );
    if (!onGrid) {
      for (const ring of poly) paths.push(ring);
      continue;
    }
    for (const ring of poly) {
      for (let i = 0; i < ring.length - 1; i++) {
        const [u0, v0] = corner(ring[i]).map(Math.round);
        const [u1, v1] = corner(ring[i + 1]).map(Math.round);
        const steps = Math.abs(u1 - u0) + Math.abs(v1 - v0);
        const du = Math.sign(u1 - u0);
        const dv = Math.sign(v1 - v0);
        for (let s = 0; s < steps; s++) {
          const a = `${u0 + du * s},${v0 + dv * s}`;
          const b = `${u0 + du * (s + 1)},${v0 + dv * (s + 1)}`;
          if (edges.has(`${b}>${a}`)) edges.delete(`${b}>${a}`);
          else edges.set(`${a}>${b}`, [a, b]);
        }
      }
    }
  }
  const out = new Map(); // start corner -> edge keys
  for (const [key, [a]] of edges) {
    if (!out.has(a)) out.set(a, []);
    out.get(a).push(key);
  }
  const lonLat = (c) => {
    const [u, v] = c.split(',').map(Number);
    return [grid.west + u * grid.dx, grid.north - v * grid.dy];
  };
  for (const startKey of edges.keys()) {
    if (!edges.has(startKey)) continue;
    const path = [];
    let key = startKey;
    let guard = edges.size + 2;
    while (key && edges.has(key) && guard-- > 0) {
      const [a, b] = edges.get(key);
      edges.delete(key);
      const prev = path.length >= 2 ? path[path.length - 2] : null;
      // drop the middle point of a straight run
      if (prev && (prev.split(',')[0] === b.split(',')[0] || prev.split(',')[1] === b.split(',')[1])) path.pop();
      if (!path.length) path.push(a);
      path.push(b);
      key = (out.get(b) || []).find((k) => edges.has(k));
    }
    if (path.length > 2) paths.push(path.map(lonLat));
  }
  return paths;
}

export default {
  id: 'plan',

  async load(ctx) {
    const [districts, freed, moves, meta, usesDoc, grid] = await Promise.all([
      ctx.optionalJson(SOURCES.districts.path, null),
      ctx.optionalJson(SOURCES.freedLand.path, null),
      ctx.optionalJson(SOURCES.moves.path, null),
      ctx.optionalJson(SOURCES.planMeta.path, null),
      ctx.optionalJson(FREED_USES_PATH, null),
      ctx.grid(SOURCES.grid100.path).catch(() => null)
    ]);
    this.meta = meta;
    this.grid = grid;
    this.missing = [
      !districts && SOURCES.districts.path, !freed && SOURCES.freedLand.path,
      !moves && SOURCES.moves.path, !meta && SOURCES.planMeta.path
    ].filter(Boolean);

    // metres per degree at the city, from the grid (fallback: the first district)
    const lat0 = grid ? grid.north - (grid.height * grid.dy) / 2 : 39.47;
    this.mPerLon = grid ? grid.metres.x / grid.dx : 111320 * Math.cos((lat0 * Math.PI) / 180);
    this.mPerLat = grid ? grid.metres.y / grid.dy : 110574;

    const blockKey = (lon, lat) => {
      if (!grid) return null;
      const bx = Math.floor((lon - grid.west) / grid.dx / BLOCK_CELLS);
      const by = Math.floor((grid.north - lat) / grid.dy / BLOCK_CELLS);
      return `${pad2(bx)}-${pad2(by)}`;
    };
    const blockCentre = (key) => {
      const m = /^(\d+)-(\d+)$/.exec(String(key));
      if (!m || !grid) return null;
      return [
        grid.west + (Number(m[1]) + 0.5) * BLOCK_CELLS * grid.dx,
        grid.north - (Number(m[2]) + 0.5) * BLOCK_CELLS * grid.dy
      ];
    };

    this.prepareDistricts(districts, blockKey);
    this.prepareFreed(freed, blockKey, usesDoc);
    this.prepareMoves(moves, blockCentre);
    this.legendShown = false;

    // A button in the panel opens the key figures as a card, where each receipt can be opened.
    this.ctx = ctx;
    const slot = ctx.ui.slot('plan');
    slot.hidden = true;
    const button = document.createElement('button');
    button.className = 'wide';
    button.id = 'plan-figures';
    button.textContent = 'Plan figures and receipts';
    button.setAttribute('aria-label', 'Open the key figures of the plan with their receipts');
    button.addEventListener('click', () => {
      this.selected = null;
      ctx.select(E1 ? e1.card(this.figuresCard(ctx)) : this.figuresCard(ctx));
    });
    slot.replaceChildren(button);
    this.slot = slot;
  },

  /**
   * One key figure: from the registry when it is verified there, else as the plan declares it.
   * Returns {state: 'verified' | 'plan', value, unit, receipt, id} or null when neither has it.
   */
  figure(fig, ctx) {
    for (const entry of fig.ids || []) {
      const [short, scale] = Array.isArray(entry) ? entry : [entry, 1];
      const id = short.startsWith('valencia.') ? short : NUMBER_PREFIX + short;
      const n = ctx.numbers.verified(id);
      if (n && Number.isFinite(n.value)) {
        // a scaled value is shown in the display unit; an unscaled one keeps the unit of the registry
        return { state: 'verified', value: n.value * scale, unit: fig.unit || n.unit, receipt: ctx.numbers.receipt(id), id, scaled: scale !== 1 };
      }
    }
    const v = fig.key && this.meta ? this.meta[fig.key] : null;
    if (Number.isFinite(v)) return { state: 'plan', value: v * (fig.scale || 1), unit: fig.unit, receipt: null };
    return null;
  },

  figuresCard(ctx) {
    // A figure without a verified registry entry falls back to the value of plan_meta.json.
    // A figure that neither source has is left out.
    const rows = [];
    for (const fig of FIGURES) {
      const f = this.figure(fig, ctx);
      if (f && f.state === 'verified' && !f.scaled) rows.push({ label: fig.label, number: f.id, unit: f.unit });
      else if (f && f.state === 'verified') rows.push({ label: fig.label, value: f.value, unit: f.unit, receipt: f.receipt });
      else if (f) rows.push({ label: fig.label, value: f.value, unit: f.unit, receipt: null, status: PLAN_VALUE });
    }
    for (const z of ZONE_FIGURES) {
      const residents = `${NUMBER_PREFIX}${z.zone}.residents_in_zone`;
      const built = `${NUMBER_PREFIX}${z.zone}.built_m2_in_zone`;
      if (ctx.numbers.verified(residents)) rows.push({ label: `Residents in the ${z.label} with the plan`, number: residents, unit: 'residents' });
      if (ctx.numbers.verified(built)) rows.push({ label: `Built footprint in the ${z.label} with the plan`, number: built, unit: 'm²' });
    }
    return {
      kicker: this.meta && this.meta.plan ? `Plan · key figures · ${[this.meta.plan, this.meta.version].filter(Boolean).join(' ')}` : 'Plan · key figures',
      title: 'Key figures of the plan',
      rows,
      note:
        `A row with a call id is verified in ${SOURCES.numbers.path}, and the call id opens the logged toolkit call. ` +
        `A row marked "${PLAN_VALUE}" is declared by the plan in ${SOURCES.planMeta.path} and has no verified entry in ${SOURCES.numbers.path}.`,
      source: `${SOURCES.numbers.path}, ${SOURCES.planMeta.path}`
    };
  },

  // ---------------------------------------------------------------- districts
  prepareDistricts(fc, blockKey) {
    const features = (fc && fc.features) || [];
    this.districtTiles = []; // one entry per polygon, flat fill
    this.districtOutlines = []; // one entry per outline path
    this.districtColumns = []; // one entry per district with residents moving in
    this.districtAt = new Map(); // block key -> places in the district of that block (centres of its pieces)
    let maxDensity = 0;
    let minDensity = Infinity;
    let maxIntake = 0;
    for (const f of features) {
      const p = f.properties || {};
      maxDensity = Math.max(maxDensity, num(p.density_per_ha));
      minDensity = Math.min(minDensity, num(p.density_per_ha));
      maxIntake = Math.max(maxIntake, num(p.residents_moved_in));
    }
    this.maxDensity = maxDensity;
    this.minDensity = Number.isFinite(minDensity) ? minDensity : maxDensity;
    this.maxIntake = maxIntake;
    this.districtCount = features.length;
    this.districtsVerified = features.filter((f) => f.properties && f.properties.verified && f.properties.receipt).length;
    for (const f of features) {
      const p = f.properties || {};
      const polys = polygonsOf(f);
      if (!polys.length) continue;
      const t = maxDensity > 0 ? Math.sqrt(num(p.density_per_ha) / maxDensity) : 0;
      const fill = mix(DISTRICT_LOW, DISTRICT_HIGH, t);
      fill[3] = Math.round(lerp(18, 90, t));
      const line = mix(C('plan'), C('text'), 0.25 + 0.35 * t);
      for (const poly of polys) this.districtTiles.push({ polygon: poly, fill, feature: f });
      const outline = this.grid ? outlineOf(polys, this.grid) : polys.flat();
      for (const path of outline) this.districtOutlines.push({ path, line, feature: f });
      const centre = centroidOf(polys);
      if (!centre) continue;
      const key = blockKey(centre[0], centre[1]);
      if (key) this.districtAt.set(key, placesOf(polys));
      const intake = num(p.residents_moved_in);
      if (intake > 0 && maxIntake > 0) {
        this.districtColumns.push({ position: centre, height: (intake / maxIntake) * INTAKE_STEM_MAX_M, feature: f });
      }
    }
  },

  // ---------------------------------------------------------------- freed land
  /**
   * The documented use of a hazard list, by the key_rule of plan/freed_land_uses.json: the entry
   * of the full key, else the single-hazard entry of the first hazard in fallback_priority.
   */
  documentedUse(hazards) {
    const doc = this.usesDoc;
    if (!doc || !doc.uses || !hazards || !hazards.length) return null;
    const exact = doc.uses[hazardKey(hazards)];
    if (exact) return exact;
    const has = new Set(hazards.map(String));
    const first = (doc.fallback_priority || []).find((h) => has.has(h) && doc.uses[h]);
    return first ? doc.uses[first] : null;
  },

  prepareFreed(fc, blockKey, usesDoc) {
    this.usesDoc = usesDoc && usesDoc.uses ? usesDoc : null;
    this.usesDocumented = 0; // freed areas whose look comes from the documented use
    const features = (fc && fc.features) || [];
    this.freedTiles = [];
    this.plantGroups = new Map(); // use key (+ ':wet' on land the river flood reaches) -> {use, wet, data}
    const grid = this.grid;
    const flood = grid && grid.has(RIVER_BAND) ? grid.band(RIVER_BAND) : null;
    this.freedAt = new Map(); // block key -> places on the freed land of that block (centres of its pieces)
    this.usesSeen = new Map(); // use key -> use, for the legend
    const prepared = [];
    let area = 0;
    for (const f of features) {
      const p = f.properties || {};
      const polys = polygonsOf(f);
      if (!polys.length) continue;
      // Looks: the land cover of the documented use, else words in new_use of the geojson.
      const documented = this.documentedUse(p.hazards);
      const covers = documented && Array.isArray(documented.target_cover) ? documented.target_cover : [];
      let uses;
      if (covers.length) {
        uses = covers.map((c) => COVERS[String(c).toLowerCase()] || COVER_DEFAULT);
        this.usesDocumented++;
      } else {
        const parts = String(p.new_use || '').split(USE_SEPARATOR).map((s) => s.trim()).filter(Boolean);
        uses = (parts.length ? parts : ['']).map(useOf);
      }
      for (const u of uses) this.usesSeen.set(u.key, u);
      let ground = uses[0].ground;
      for (let i = 1; i < uses.length; i++) ground = mix(ground, uses[i].ground, 1 / (i + 1));
      for (const poly of polys) this.freedTiles.push({ polygon: poly, ground, feature: f, use: documented });
      prepared.push({ polys, uses });
      area += polys.reduce((s, poly) => s + Math.abs(ringStats(poly[0]).area), 0);

      const centre = centroidOf(polys);
      const key = centre && blockKey(centre[0], centre[1]);
      if (key) this.freedAt.set(key, (this.freedAt.get(key) || []).concat(placesOf(polys, p.hazards || [])));
    }

    // Planting: sites on one lattice across the city, so neighbouring pieces join without seams.
    let spacing = PLANT_SPACING_M;
    const areaM2 = area * this.mPerLon * this.mPerLat;
    if (areaM2 / (spacing * spacing) > PLANT_LIMIT) spacing = Math.sqrt(areaM2 / PLANT_LIMIT);
    const sx = spacing / this.mPerLon;
    const sy = spacing / this.mPerLat;
    for (const { polys, uses } of prepared) {
      for (const poly of polys) {
        let w = Infinity;
        let e = -Infinity;
        let s = Infinity;
        let n = -Infinity;
        for (const [x, y] of poly[0]) {
          if (x < w) w = x;
          if (x > e) e = x;
          if (y < s) s = y;
          if (y > n) n = y;
        }
        for (let i = Math.ceil(w / sx - 0.5); (i + 0.5) * sx < e; i++) {
          for (let j = Math.ceil(s / sy - 0.5); (j + 0.5) * sy < n; j++) {
            // one land cover per patch, so fields, marsh and tree stands form areas
            const use = uses[Math.floor(hash(Math.floor(i / COVER_PATCH), Math.floor(j / COVER_PATCH), 1) * uses.length) % uses.length];
            if (hash(i, j, 2) >= use.density) continue;
            const x = (i + 0.5 + (hash(i, j, 3) - 0.5) * use.jitter) * sx;
            const y = (j + 0.5 + (hash(i, j, 4) - 0.5) * use.jitter) * sy;
            if (!inPolygon(x, y, poly)) continue;
            const shade = 0.7 + 0.3 * hash(i, j, 6);
            const cell = flood ? grid.index(x, y) : -1;
            const wet = cell >= 0 && flood[cell] > 0;
            const group = wet ? `${use.key}:wet` : use.key;
            if (!this.plantGroups.has(group)) this.plantGroups.set(group, { use, wet, data: [] });
            this.plantGroups.get(group).data.push({
              position: [x, y],
              height: lerp(use.height[0], use.height[1], hash(i, j, 5)),
              color: [use.plant[0] * shade, use.plant[1] * shade, use.plant[2] * shade, 255]
            });
          }
        }
      }
    }
  },

  // ---------------------------------------------------------------- moves
  prepareMoves(raw, blockCentre) {
    const list = Array.isArray(raw) ? raw : (raw && raw.moves) || [];
    this.flows = []; // the largest moves, drawn clearly
    this.flowsMinor = []; // every other move, drawn faintly
    this.zonesSeen = new Set();
    let maxResidents = 0;
    let maxLength = 0;
    const rows = [];
    for (const m of list) {
      const residents = num(m.residents);
      if (residents <= 0) continue;
      // One place per move, so the arcs of a block do not all share one point.
      const n = rows.length;
      const origin = pickPlace(this.freedAt.get(m.from_block), hash(n, 11, 12));
      const target = pickPlace(this.districtAt.get(m.to_block), hash(n, 13, 14));
      const from = origin ? origin.at : blockCentre(m.from_block);
      const to = target ? target.at : blockCentre(m.to_block);
      if (!from || !to) continue;
      const hazards = (origin && origin.tag) || [];
      const zone = hazards.length ? zoneOf(String(hazards[Math.floor(hash(n, 15, 16) * hazards.length) % hazards.length])) : null;
      if (zone) this.zonesSeen.add(zone);
      const length = Math.hypot((to[0] - from[0]) * this.mPerLon, (to[1] - from[1]) * this.mPerLat);
      maxResidents = Math.max(maxResidents, residents);
      maxLength = Math.max(maxLength, length);
      rows.push({ move: m, from, to, residents, length, tone: zone ? zone.color : FLOW_COLOR });
    }
    // The largest moves that together carry FLOW_MAJOR_SHARE of all moving residents are drawn clearly.
    const total = rows.reduce((sum, r) => sum + r.residents, 0);
    let carried = 0;
    for (const r of [...rows].sort((x, y) => y.residents - x.residents)) {
      r.major = carried < total * FLOW_MAJOR_SHARE;
      if (r.major) carried += r.residents;
    }
    this.flowResidents = total;
    this.flowMajorResidents = carried;

    rows.forEach((r, index) => {
      const peak = Math.max(FLOW_ARC_MIN_M, r.length * FLOW_ARC_HEIGHT);
      const path = [];
      const timestamps = [];
      // Each move leaves at its own moment and takes longer the further it goes; all arrive by 1.
      const travel = 0.3 + 0.3 * (maxLength > 0 ? r.length / maxLength : 0);
      const start = hash(index, 7, 8) * (1 - travel);
      for (let i = 0; i <= FLOW_SEGMENTS; i++) {
        const t = i / FLOW_SEGMENTS;
        path.push([lerp(r.from[0], r.to[0], t), lerp(r.from[1], r.to[1], t), Math.sin(Math.PI * t) * peak]);
        timestamps.push(start + travel * smooth(t));
      }
      const share = maxResidents > 0 ? Math.sqrt(r.residents / maxResidents) : 0;
      (r.major ? this.flows : this.flowsMinor).push({
        move: r.move, path, timestamps, length: r.length, major: r.major,
        end: [r.to[0], r.to[1]],
        arrival: start + travel,
        width: r.major ? lerp(FLOW_WIDTH_MIN_M, FLOW_WIDTH_MAX_M, share) : FLOW_MINOR_WIDTH_M,
        color: [r.tone[0], r.tone[1], r.tone[2], 255]
      });
    });
    this.flowsDrawn = this.flows.length + this.flowsMinor.length;
    this.flowsListed = list.length;
  },

  // ---------------------------------------------------------------- drawing
  layers(state, ctx) {
    const { deck } = ctx;
    const p = state.plan;
    const shown = p > 0 || state.mode === 'plan';
    if (shown !== this.legendShown) {
      this.legendShown = shown;
      if (this.slot) this.slot.hidden = !shown;
      ctx.ui.legendChanged();
    }
    if (p <= 0) return [];

    const freed = ramp(p, T_FREED);
    const plants = ramp(p, T_PLANTS);
    const districts = ramp(p, T_DISTRICTS);
    const columns = ramp(p, T_COLUMNS);
    const flowTime = clamp01((p - T_FLOWS[0]) / (T_FLOWS[1] - T_FLOWS[0])) * (1 + FLOW_TRAIL);
    const flowRest = ramp(p, [T_FLOWS[1] - 0.15, 1]);
    const flowIn = ramp(p, [T_FLOWS[0], T_FLOWS[0] + 0.2]);
    const flowLines = flowIn * lerp(1, FLOW_REST_OPACITY, flowRest); // the largest moves
    const flowMinor = flowIn * (1 - flowRest); // every other move
    const flowDots = ramp(p, [0.35, 0.7]) * (1 - flowRest); // where the largest moves arrive
    // with the living network on, the plan gives up brightness
    const net = clamp01((state.progress && state.progress[NETWORK_CONTROL]) || 0);
    const quiet = 1 - DIM_UNDER_NETWORK * net;
    const quietGround = 1 - DIM_GROUND_UNDER_NETWORK * net;
    // share of the planting on river flood land that still shows: it goes under as the river flood plays
    const dryShare = 1 - smooth(clamp01((state.progress && state.progress[RIVER_CONTROL]) || 0));
    const rise = Math.round(columns * INTAKE_STEPS) / INTAKE_STEPS; // stems rise in steps, so their positions update a few times only

    const out = [
      freed > 0 && this.freedTiles.length &&
        new deck.SolidPolygonLayer({
          id: 'plan-freed',
          data: this.freedTiles,
          getPolygon: (d) => d.polygon,
          getFillColor: (d) => d.ground,
          opacity: FREED_OPACITY * quietGround * freed,
          pickable: true
        }),
      districts > 0 && this.districtTiles.length &&
        new deck.SolidPolygonLayer({
          id: 'plan-districts',
          data: this.districtTiles,
          getPolygon: (d) => d.polygon,
          getFillColor: (d) => d.fill,
          opacity: quietGround * districts,
          // drawn over the buildings, so the colour of a district also washes its roofs
          parameters: { depthCompare: 'always', depthWriteEnabled: false },
          pickable: true
        }),
      ...(plants > 0
        ? [...this.plantGroups.values()].map(
            (g) =>
              new deck.ColumnLayer({
                id: `plan-plants-${g.use.key.replace(/\W+/g, '-')}${g.wet ? '-wet' : ''}`,
                data: g.data,
                diskResolution: 6,
                radius: g.use.radius,
                getPosition: (d) => d.position,
                getElevation: (d) => d.height,
                getFillColor: (d) => d.color,
                coverage: 0.3 + 0.7 * plants, // the crown widens with the plan
                elevationScale: plants * (g.wet ? dryShare : 1),
                extruded: true,
                opacity: PLANT_OPACITY * quiet * Math.min(1, plants * 3) * (g.wet ? dryShare : 1),
                material: PLANT_MATERIAL
              })
          )
        : []),
      districts > 0 && this.districtOutlines.length &&
        new deck.PathLayer({
          id: 'plan-district-outlines',
          data: this.districtOutlines,
          getPath: (d) => d.path,
          getColor: (d) => d.line,
          getWidth: 6,
          widthUnits: 'meters',
          widthMinPixels: 1.2,
          jointRounded: true,
          opacity: 0.7 * quiet * districts
        }),
      flowMinor > 0 && this.flowsMinor.length &&
        new deck.PathLayer({
          id: 'plan-flow-minor',
          data: this.flowsMinor,
          getPath: (d) => d.path,
          getColor: (d) => d.color,
          getWidth: (d) => d.width,
          widthUnits: 'meters',
          widthMinPixels: 0.6,
          opacity: FLOW_MINOR_OPACITY * flowMinor,
          pickable: p < T_FLOWS[1]
        }),
      flowLines > 0 && this.flows.length &&
        new deck.PathLayer({
          id: 'plan-flow-lines',
          data: this.flows,
          getPath: (d) => d.path,
          getColor: (d) => d.color,
          getWidth: (d) => d.width,
          widthScale: lerp(1, FLOW_REST_WIDTH, flowRest),
          widthUnits: 'meters',
          widthMinPixels: 0.8,
          jointRounded: true,
          capRounded: true,
          opacity: FLOW_LINE_OPACITY * flowLines * (flowRest > 0 ? lerp(1, quiet, flowRest) : 1),
          pickable: p < T_FLOWS[1] // in the finished plan a click goes to the district under the arc
        }),
      flowDots > 0 && this.flows.length &&
        new deck.ScatterplotLayer({
          id: 'plan-flow-arrivals',
          data: this.flows,
          getPosition: (d) => d.end,
          getRadius: (d) => d.width * FLOW_DOT_RADIUS,
          radiusMinPixels: 2,
          getFillColor: (d) => d.color,
          opacity: 0.8 * flowDots,
          parameters: { depthCompare: 'always', depthWriteEnabled: false }
        }),
      flowTime > 0 && flowTime < 1 + FLOW_TRAIL && this.flows.length &&
        new deck.TripsLayer({
          id: 'plan-flow-lights',
          data: this.flows,
          getPath: (d) => d.path,
          getTimestamps: (d) => d.timestamps,
          getColor: (d) => d.color,
          getWidth: (d) => d.width * 1.5,
          widthUnits: 'meters',
          widthMinPixels: 2.5,
          jointRounded: true,
          capRounded: true,
          fadeTrail: true,
          trailLength: FLOW_TRAIL,
          currentTime: flowTime,
          opacity: 1
        }),
      this.selected && state.selection === this.selected.card &&
        new deck.PathLayer({
          id: 'plan-selected',
          data: this.selected.paths,
          getPath: (d) => d.path,
          getColor: C('text'),
          getWidth: 14,
          widthUnits: 'meters',
          widthMinPixels: 2.5,
          jointRounded: true,
          opacity: Math.min(1, p * 3),
          parameters: { depthCompare: 'always', depthWriteEnabled: false }
        }),
      columns > 0 && this.districtColumns.length &&
        new deck.ScatterplotLayer({
          id: 'plan-intake-base',
          data: this.districtColumns,
          getPosition: (d) => d.position,
          getRadius: INTAKE_BASE_RADIUS_M,
          radiusScale: 0.4 + 0.6 * columns,
          filled: false,
          stroked: true,
          getLineColor: INTAKE_COLOR,
          getLineWidth: 4,
          lineWidthMinPixels: 1,
          opacity: 0.45 * quiet * columns,
          parameters: { depthCompare: 'always', depthWriteEnabled: false }
        }),
      rise > 0 && this.districtColumns.length &&
        new deck.LineLayer({
          id: 'plan-intake',
          data: this.districtColumns,
          getSourcePosition: (d) => [d.position[0], d.position[1], 0],
          getTargetPosition: (d) => [d.position[0], d.position[1], d.height * rise],
          getColor: INTAKE_COLOR,
          getWidth: INTAKE_STEM_WIDTH_PX,
          widthUnits: 'pixels',
          opacity: 0.95 * quiet * Math.min(1, columns * 2),
          updateTriggers: { getTargetPosition: rise }
        }),
      rise > 0 && this.districtColumns.length &&
        new deck.ScatterplotLayer({
          id: 'plan-intake-head',
          data: this.districtColumns,
          getPosition: (d) => [d.position[0], d.position[1], d.height * rise],
          getRadius: INTAKE_HEAD_RADIUS_M,
          radiusMinPixels: INTAKE_HEAD_PX[0],
          radiusMaxPixels: INTAKE_HEAD_PX[1],
          billboard: true,
          getFillColor: INTAKE_COLOR,
          opacity: 0.95 * quiet * Math.min(1, columns * 2),
          updateTriggers: { getPosition: rise },
          pickable: true
        })
    ];
    return E1 ? e1.plan(this, state, ctx, out) : out;
  },

  // ---------------------------------------------------------------- cards
  onClick(info) {
    const d = info.object;
    if (!d) return null;
    const id = info.layer.id;
    let card = null;
    let paths = [];
    if ((id === 'plan-districts' || id === 'plan-intake-head') && d.feature) {
      card = this.districtCard(d.feature);
      paths = this.outline(d.feature);
    } else if (id === 'plan-freed' && d.feature) {
      card = this.freedCard(d.feature, d.use);
      paths = this.outline(d.feature);
    } else if ((id === 'plan-flow-lines' || id === 'plan-flow-minor') && d.move) {
      card = this.moveCard(d);
      paths = [d.path];
    }
    if (E1 && card) card = e1.card(card);
    // the clicked object stays outlined while its card is open
    this.selected = card ? { card, paths: paths.map((path) => ({ path })) } : null;
    return card;
  },

  outline(feature) {
    const polys = polygonsOf(feature);
    return this.grid ? outlineOf(polys, this.grid) : polys.flat();
  },

  districtCard(f) {
    const p = f.properties || {};
    // receipt is the read_sites call_id; null until the district is checked.
    // A plan number counts as confirmed only when `verified` is true and a receipt exists.
    // scripts/verify_plan.py sets both when read_sites has read the district back: inside the city
    // boundary, no residents and no built surface in a counted zone it models there, and the
    // declared residents and built footprint echoed. Only those values carry the receipt.
    const receipt = p.receipt || null;
    const confirmed = !!(p.verified && receipt);
    const open = 'not verified yet';
    const read = (label, value, unit) => ({ label, value, unit, receipt, status: confirmed ? undefined : open });
    const computed = (label, value, unit) => ({ label, value, unit, receipt: null, status: confirmed ? PLAN_COMPUTED : open });
    const gaps = Array.isArray(p.data_gaps) ? p.data_gaps.filter(Boolean) : [];
    const check = confirmed
      ? 'confirmed by read_sites'
      : receipt
        ? 'receipt logged, result not confirmed'
        : open;
    return {
      kicker: confirmed ? 'Plan · housing district · checked with read_sites' : 'Plan · housing district · declared, not verified',
      title: p.id || 'District',
      rows: [
        { label: 'Check with read_sites', value: check },
        read('Residents in the plan', p.residents, 'residents'),
        read('Built footprint, unchanged', p.built_m2, 'm²'),
        read('Area read by read_sites', p.area_m2_read_sites, 'm²'),
        read('Density on that area', p.density_per_ha_read_sites, 'residents per ha'),
        gaps.length ? { label: 'Data gaps in the check', value: gaps.join('; ') } : null,
        computed('Residents here today', p.residents_today, 'residents'),
        computed('Residents moving in', p.residents_moved_in, 'residents'),
        computed('Area of the grid cells', p.area_m2, 'm²'),
        computed('Density on the grid cells', p.density_per_ha, 'residents per ha')
      ].filter((r) => r && r.value != null),
      note:
        'The plan places this district outside every counted hazard zone, on land that is built today (rules in scripts/build_plan.py). ' +
        (confirmed
          ? 'read_sites has read this district back: it lies inside the city boundary and has no residents and no built surface in a counted zone that read_sites models here (scripts/verify_plan.py). ' +
            `Rows with a call id show values from that read_sites call. Rows marked "${PLAN_COMPUTED}" come from scripts/build_plan.py and the 100 m grid.` +
            (gaps.length ? ' The data gaps listed above are layers without data under this district.' : '')
          : receipt
            ? 'A read_sites call for this district is logged, but the plan file does not mark the district as verified.'
            : 'The check of this district with read_sites is pending, so the numbers on this card are declared by the plan and not yet verified.'),
      source: SOURCES.districts.path
    };
  },

  freedCard(f, use) {
    const p = f.properties || {};
    const receipt = p.receipt || null;
    const confirmed = !!(p.verified && receipt);
    const status = confirmed ? undefined : 'not verified yet';
    const row = (label, value, unit) => ({ label, value, unit, receipt, status });
    const sources = use && Array.isArray(use.sources) ? use.sources.map((x) => x && x.title).filter(Boolean) : [];
    return {
      kicker: p.id ? `Plan · freed land · ${p.id}` : 'Plan · freed land',
      title: 'Freed land',
      rows: [
        { label: 'New use', value: (use && use.new_use) || p.new_use },
        use && Array.isArray(use.target_cover) ? { label: 'Land cover the use aims for', value: use.target_cover.join(', ') } : null,
        use && use.housing_allowed === false ? { label: 'Housing', value: 'not allowed' } : null,
        { label: 'Counted zones on this land', value: (p.hazards || []).join(', ') },
        row('Residents today', p.residents_before, 'residents'),
        row('Residents in the plan', p.residents, 'residents'),
        row('Built footprint today', p.built_m2_before, 'm²'),
        row('Built footprint in the plan', p.built_m2, 'm²'),
        row('Area', p.area_m2, 'm²'),
        sources.length ? { label: `Sources named in ${FREED_USES_PATH}`, value: sources.join('; ') } : null
      ].filter((r) => r && r.value != null && r.value !== ''),
      note:
        (use && use.reason ? `Reason given in ${FREED_USES_PATH}: ${use.reason} ` : '') +
        `In the plan, the residents of this land move to housing districts (${SOURCES.moves.path}). ` +
        'The planting on the map illustrates the land cover of the new use and does not count trees. The numbers on this card are declared by the plan and not yet verified.',
      source: use ? `${SOURCES.freedLand.path}, ${FREED_USES_PATH}` : SOURCES.freedLand.path
    };
  },

  moveCard(d) {
    const m = d.move;
    return {
      kicker: 'Plan · move',
      title: `${m.from_block} → ${m.to_block}`,
      rows: [
        { label: 'Residents moving', value: m.residents, unit: 'residents', receipt: null, status: 'not verified yet' },
        { label: 'From block', value: m.from_block },
        { label: 'To block', value: m.to_block }
      ],
      note: `A block is ${BLOCK_CELLS} × ${BLOCK_CELLS} cells of the 100 m grid. ${SOURCES.moves.path} names only the two blocks. The twin draws the arc from one piece of freed land in the first block to one piece of the district in the second block.`,
      source: SOURCES.moves.path
    };
  },

  // ---------------------------------------------------------------- legend
  legend(state, ctx) {
    if (!(state.plan > 0 || state.mode === 'plan')) return '';
    if (E1) return e1.legend(this);
    const fmt = ctx.formatValue;
    const meta = this.meta || {};
    const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
    const sw = (c) => `<span class="sw" style="background:${css(c)}"></span>`;
    const dot = (filled) =>
      `<span style="display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:6px;box-sizing:border-box;` +
      (filled ? `background:${PALETTE.plan}` : `border:1px solid ${PALETTE.warn}`) + '"></span>';
    let verifiedCount = 0;
    let declaredCount = 0;
    const figures = FIGURES.filter((fig) => !fig.cardOnly).map((fig) => {
      const f = this.figure(fig, ctx);
      if (!f) return '';
      if (f.state === 'verified') verifiedCount++;
      else declaredCount++;
      const title = f.state === 'verified' ? `Verified in ${SOURCES.numbers.path}${f.receipt ? `, receipt ${f.receipt}` : ''}.` : `Declared by the plan in ${SOURCES.planMeta.path}, not verified yet.`;
      return (
        `<div style="display:flex;justify-content:space-between;gap:10px" title="${esc(title)}">` +
        `<span>${dot(f.state === 'verified')}${esc(fig.label)}</span>` +
        `<span style="text-align:right"><b>${esc(fmt(f.value))}</b> ${esc(f.unit === 'residents' || f.unit === 'districts' ? '' : f.unit)}</span></div>`
      );
    }).join('');
    const figureKey =
      (verifiedCount ? `${dot(true)}A filled dot marks a figure that ${esc(SOURCES.numbers.path)} lists as verified with a receipt. ` : '') +
      (declaredCount ? `${dot(false)}An open dot marks a figure that the plan declares in ${esc(SOURCES.planMeta.path)} and that is not verified yet. ` : '') +
      'The button "Plan figures and receipts" opens every figure with its receipt.';

    const src = (path) => esc(path);
    const out = [];
    out.push(
      `<b>The plan</b>${meta.plan ? ` ${esc(meta.plan)}` : ''}${meta.version ? ` ${esc(meta.version)}` : ''}<br>` +
        `read_sites has confirmed <b>${esc(fmt(this.districtsVerified))}</b> of <b>${esc(fmt(this.districtCount))}</b> districts in ${src(SOURCES.districts.path)} so far.` +
        (figures ? `<div style="margin-top:6px">${figures}</div><div style="margin-top:6px">${figureKey}</div>` : '') +
        (meta.density_cap_rule ? `<div style="margin-top:4px">The plan defines the density cap as: ${esc(meta.density_cap_rule)}.</div>` : '')
    );
    if (this.missing.length) {
      out.push(`<span style="color:${PALETTE.warn}">The twin could not load these plan files: ${esc(this.missing.join(', '))}.</span>`);
    }

    const uses = [...this.usesSeen.values()];
    if (uses.length) {
      out.push(
        (this.usesDocumented
          ? `<b>Freed land</b> is drawn by the land cover that ${src(FREED_USES_PATH)} sets for its new use. The planting illustrates that cover and does not count trees. A click shows the use, its reason and its sources.<br>`
          : `<b>Freed land</b> is coloured by its new use in ${src(SOURCES.freedLand.path)}. The planting illustrates the use and does not count trees.<br>`) +
          uses.map((u) => `${sw(mix(u.ground, u.plant, 0.7))}${esc(u.label)}`).join('<br>')
      );
    }
    if (this.districtCount) {
      out.push(
        `<b>Housing districts</b> are coloured by residents per ha in the plan (density_per_ha in ${src(SOURCES.districts.path)}), ` +
          `from ${esc(fmt(this.minDensity))} to ${esc(fmt(this.maxDensity))}.<br>` +
          `<span style="display:inline-block;width:120px;height:8px;border-radius:2px;vertical-align:middle;background:linear-gradient(90deg,${css(DISTRICT_LOW)},${css(DISTRICT_HIGH)})"></span><br>` +
          `${sw(INTAKE_COLOR)}<b>Stems</b> show the residents moving into each district (residents_moved_in in the same file). ` +
          `The twin draws the tallest stem ${INTAKE_STEM_MAX_M} m high. The height is a display scale and does not show a building height.`
      );
    }
    if (this.flowsDrawn) {
      const zones = ZONES.filter((z) => this.zonesSeen.has(z));
      out.push(
        `<b>Moves</b> ${src(SOURCES.moves.path)} lists ${esc(fmt(this.flowsDrawn))} flows with ${esc(fmt(this.flowResidents))} residents. ` +
          `The twin draws clearly the largest flows that together carry at least ${esc(fmt(FLOW_MAJOR_SHARE * 100))} % of these residents (display rule). ` +
          `These are ${esc(fmt(this.flows.length))} flows with ${esc(fmt(this.flowMajorResidents))} residents. ` +
          `The other ${esc(fmt(this.flowsMinor.length))} flows are drawn as faint lines. ` +
          'Each flow runs from the freed land of one block to the district of another block. Line width and the dot at the arrival follow the number of residents. ' +
          `The colour shows a counted zone on the freed land that the flow leaves (hazards in ${src(SOURCES.freedLand.path)}).<br>` +
          zones.map((z) => `${sw(z.color)}${esc(z.label)}`).join(' ') +
          ` ${sw(FLOW_COLOR)}block without freed land<br>` +
          'The file names only blocks, so the twin chooses the place inside each block and the shape of the arc. The arcs fade when the plan is complete.'
      );
    }
    return out.join('</div><div class="legend-block">');
  }
};
