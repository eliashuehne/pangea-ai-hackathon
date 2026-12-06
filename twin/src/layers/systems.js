// Package 7: the city systems (power, transit, shade, shelters) as clickable projects, and the finds
// of the bonus model. Contract for the sites: systems/README.md. Module contract: twin/README.md.
// Layer ids start with "systems-".
//
// Sites: systems/sites.geojson (merged by scripts/systems/build_sites.py). While that file is missing
// the module reads the per-system files that exist. Without any file the system draws nothing.
// Feature properties used: id, system, kind, receipt, verified, call_ids, and every measure with the
// unit in its name (capacity_people, pv_mwh_a, ...). Optional: name or title, why (one sentence on
// why the site is where it is), numbers (ids in data/numbers.json, as a list or as {measure: id}).
//
// Each kind has its own look (KIND below). An unknown kind is drawn by its geometry.
// Finds: data/bonus/valencia/finds.geojson with the evidence cards in data/bonus/valencia/finds/.
//
// ?systems=<folder> reads the site files from another folder, ?finds=<file> another finds file.

import { PALETTE, rgb, mix, smooth, clamp01 } from '../core/style.js';

// ---- display assumptions, named in the legend
const TREE_SPACING_M = 12; // one drawn tree per 12 m of a tree row
const TREE_HEIGHT_M = 10; // drawn height of a planted tree
const TREE_RADIUS_M = 3.2;
const ROOF_LIFT_M = 0.6; // solar plate above the roof it sits on
const BEACON = {
  // drawn column per point site: height grows with the capacity measure, scale is a display choice
  shelter: { height_m: 90, radius_m: 14, measure: 'capacity_people' },
  substation_new: { height_m: 140, radius_m: 20, measure: 'cooling_peak_mw_served_after_plan' }
};
const DOT_RADIUS_M = { substation_today: 26, demand_point: 22, exit_point: 6 };
const DOT_SIZE_MEASURE = { demand_point: 'residents' }; // dot area grows with this measure
const LINE_WIDTH_M = { crossing: 14, route_out: 3, power_line_today: 4, tree_row: 3 };
const LINE_ALPHA = { route_out: 120 }; // routes out of the zones cover every safe street there, so they stay faint
const LINE_DEFAULT_M = 8;
// solar plate on a roof: dim where the block's panels cover little of its cooling demand, bright from 100 %
const ROOF_MEASURE = 'pv_share_of_cooling_pct';
const roofColor = (share) => [...mix(rgb(PALETTE.buildingLit), rgb(PALETTE.energy), 0.3 + 0.7 * clamp01((Number(share) || 0) / 100)).slice(0, 3), 235];
const ARC_HEIGHT = 0.6; // arc from a replaced substation to its new site
const WATER_SHIMMER = 0.18; // share of the wetland opacity that pulses
const CATCHMENT_M = 500; // ring drawn around a selected shelter (the walk distance in the card comes from the street network)
const CATCHMENT_LIFT_M = 30; // the ring floats at roof level so buildings do not hide it
const FIND_PIN_M = 70; // height of the label pin over a find
const FIND_FILE = 'data/bonus/valencia/finds.geojson';
const FIND_IMAGES = 'data/bonus/valencia/finds';

const SYSTEMS = {
  energy: { control: 'power', label: 'Power', note: 'rooftop solar, wind, substations', color: PALETTE.energy },
  transit: { control: 'transit', label: 'Transit', note: 'demand and river crossings', color: PALETTE.transit },
  shade: { control: 'shade', label: 'Shade', note: 'tree rows and wetlands where heat lands', color: PALETTE.shade },
  shelters: { control: 'shelters', label: 'Shelters', note: 'safe buildings within a 500 m walk', color: PALETTE.shelters }
};
const SYSTEM_IDS = Object.keys(SYSTEMS);

// kind -> how it is drawn. roof: solar plate on the roof. beacon: column. dot: flat disc.
// line, faint: paths. trees: planted columns along a path. heat: hot area that cools with the plan.
// water: wetland. gap: area that the system does not reach. area: plain fill.
const KIND = {
  rooftop_pv: 'roof',
  solar_pv: 'area',
  wind_cell: 'area',
  substation_new: 'beacon',
  substation_today: 'dot',
  power_line_today: 'faint',
  crossing: 'line',
  demand_point: 'dot',
  heat_spot: 'heat',
  hot_cell: 'heat',
  tree_row: 'trees',
  wetland: 'water',
  shelter: 'beacon',
  gap_cell: 'gap',
  route_out: 'line',
  exit_point: 'dot'
};
const KIND_LABEL = {
  rooftop_pv: 'rooftop solar',
  wind_cell: 'wind cells',
  substation_new: 'new substations',
  substation_today: 'substations today',
  power_line_today: 'power lines today',
  crossing: 'river crossings',
  demand_point: 'demand points',
  heat_spot: 'heat spots',
  hot_cell: 'hot cells',
  tree_row: 'tree rows',
  wetland: 'wetlands',
  shelter: 'shelters',
  gap_cell: 'cells beyond a 500 m walk',
  route_out: 'routes out',
  exit_point: 'exit points'
};
// per-system file -> system and the kind its features have when they carry none
const PER_SYSTEM_FILES = [
  ['energy.geojson', 'energy', null],
  ['demand_points.geojson', 'transit', 'demand_point'],
  ['crossings.geojson', 'transit', 'crossing'],
  ['shade.geojson', 'shade', null],
  ['shelters.geojson', 'shelters', null]
];

const FIND_CLASSES = {
  park: { label: 'Park', color: PALETTE.freed },
  building: { label: 'Building', color: PALETTE.text },
  building_site: { label: 'Building site', color: PALETTE.warn },
  liveable_area: { label: 'Liveable area', color: PALETTE.quake }
};
const ZONE_NAMES = { flood_river: 'river flood', flood_coast: 'coastal flood', wildfire: 'wildfire', liquefaction: 'liquefaction', landslide: 'landslide' };

const SKIP = new Set(['id', 'system', 'kind', 'name', 'title', 'spot', 'why', 'text', 'receipt', 'verified', 'call_ids', 'numbers', 'note', 'reason', 'centroid_lon', 'centroid_lat', 'building_id']);
// unit suffixes of measure names, longest first
const UNITS = [['_per_ha', 'per ha'], ['_m_s', 'm/s'], ['_w_m2', 'W/m²'], ['_mwh_a', 'MWh per year'], ['_km2', 'km²'], ['_m2', 'm²'], ['_m3', 'm³'], ['_gwh', 'GWh'], ['_mwh', 'MWh'], ['_kwh', 'kWh'], ['_kwp', 'kWp'], ['_mw', 'MW'], ['_kw', 'kW'], ['_kv', 'kV'], ['_km', 'km'], ['_ha', 'ha'], ['_pct', '%'], ['_people', 'people'], ['_m', 'm']];

function words(s) {
  const t = String(s || '').replace(/_/g, ' ').trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function measure(key) {
  for (const [suffix, unit] of UNITS) if (key.endsWith(suffix)) return { label: words(key.slice(0, -suffix.length)), unit };
  return { label: words(key), unit: /^residents/.test(key) ? 'residents' : '' };
}

function ringCentroid(ring) {
  let x = 0;
  let y = 0;
  const n = ring.length > 1 ? ring.length - 1 : ring.length;
  for (let i = 0; i < n; i++) {
    x += ring[i][0];
    y += ring[i][1];
  }
  return [x / n, y / n];
}

/** Points every `step` metres along a path (lon/lat), with a local metre scale. */
function along(path, step) {
  const out = [];
  if (!path || path.length < 2) return out;
  const lat0 = (path[0][1] * Math.PI) / 180;
  const mx = 111320 * Math.cos(lat0);
  const my = 110540;
  let carry = step / 2;
  for (let i = 1; i < path.length; i++) {
    const [x0, y0] = path[i - 1];
    const [x1, y1] = path[i];
    const len = Math.hypot((x1 - x0) * mx, (y1 - y0) * my);
    let d = carry;
    while (d < len) {
      const t = d / len;
      out.push([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t]);
      d += step;
    }
    carry = d - len;
  }
  return out;
}

function insidePolygon(x, y, polygon) {
  let inside = false;
  for (const ring of polygon) {
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
  }
  return inside;
}

function lift(polygon, z) {
  return polygon.map((ring) => ring.map((c) => [c[0], c[1], z]));
}

function emptyGroups() {
  return { roof: [], roofEdge: [], area: [], heat: [], water: [], gap: [], line: [], faint: [], trees: [], dot: [], beacon: [], arc: [], plant: [] };
}

export default {
  id: 'systems',

  // group 'layer': the key 0 (all worst cases) leaves these switches alone. Key 6 switches all four systems.
  controls: [
    ...SYSTEM_IDS.map((s) => ({ id: SYSTEMS[s].control, label: SYSTEMS[s].label, note: SYSTEMS[s].note, color: SYSTEMS[s].color, duration_s: 3, fade_s: 1, group: 'layer' })),
    { id: 'finds', key: '7', label: 'Satellite finds', note: 'own model, inside the hazard zones', color: PALETTE.quake, duration_s: 2, fade_s: 1, group: 'layer' }
  ],

  async load(ctx) {
    const base = (ctx.params.get('systems') || 'systems').replace(/\/$/, '');
    this.base = base;
    this.ctx = ctx;
    ctx.keys.on('6', () => {
      const ids = SYSTEM_IDS.map((s) => SYSTEMS[s].control);
      const target = !ids.every((id) => ctx.state.on[id]);
      ctx.set({ on: Object.fromEntries(ids.map((id) => [id, target])) });
    }, 'City systems on / off');

    // ---- sites
    const features = [];
    this.files = [];
    const merged = await ctx.optionalJson(`${base}/sites.geojson`, null);
    if (merged && merged.features) {
      for (const f of merged.features) {
        f.properties = { ...(f.properties || {}), __file: `${base}/sites.geojson` };
        features.push(f);
      }
      this.files.push(`${base}/sites.geojson`);
    } else {
      const loaded = await Promise.all(PER_SYSTEM_FILES.map(([file]) => ctx.optionalJson(`${base}/${file}`, null)));
      PER_SYSTEM_FILES.forEach(([file, system, kind], i) => {
        const fc = loaded[i];
        if (!fc || !fc.features) return;
        this.files.push(`${base}/${file}`);
        for (const f of fc.features) {
          const p = f.properties || {};
          f.properties = { system, kind: kind || 'site', ...p, __file: `${base}/${file}` };
          if (!f.properties.system) f.properties.system = system;
          if (!f.properties.kind) f.properties.kind = kind || 'site';
          features.push(f);
        }
      });
    }

    // rooftop solar: the roofs of the city buildings inside a solar area get a plate
    const roofs = features.some((f) => KIND[f.properties.kind] === 'roof');
    let roofsIn = () => [];
    if (roofs) roofsIn = await this.roofIndex(ctx);

    this.groups = {};
    this.count = {};
    this.kinds = {};
    this.capMax = {};
    for (const s of SYSTEM_IDS) this.groups[s] = emptyGroups();
    for (const f of features) {
      const p = f.properties;
      const bm = BEACON[p.kind];
      if (bm && Number(p[bm.measure]) > 0) this.capMax[p.kind] = Math.max(this.capMax[p.kind] || 0, Number(p[bm.measure]));
    }
    // the toolkit calls behind the sites, for the input rows of a card (the call log loads asynchronously)
    this.calls = {};
    const callIds = [...new Set(features.flatMap((f) => (Array.isArray(f.properties.call_ids) ? f.properties.call_ids : [])))];
    await Promise.all(callIds.map(async (c) => {
      try {
        const call = await ctx.calllog.get(c);
        if (!call) return;
        const a = call.args || {};
        const what = a.kind || (a.layers ? [].concat(a.layers).join(', ') : a.name || (a.sites ? 'sites' : '')) || c;
        this.calls[c] = { tool: call.tool, what: String(what) };
      } catch (e) {
        /* a call missing from the log keeps its bare id */
      }
    }));
    const byId = new Map(features.map((f) => [f.properties.id, f]));
    for (const f of features) this.place(f, byId, roofsIn);

    // ---- finds of the bonus model
    const findFile = ctx.params.get('finds') || FIND_FILE;
    this.findFile = findFile;
    const finds = await ctx.optionalJson(findFile, null);
    this.finds = { areas: [], outlines: [], pins: [] };
    if (finds && finds.features) {
      for (const f of finds.features) {
        const p = f.properties || {};
        const cls = FIND_CLASSES[p.cls] || { label: words(p.cls), color: PALETTE.text };
        const g = f.geometry;
        const polys = !g ? [] : g.type === 'Polygon' ? [g.coordinates] : g.type === 'MultiPolygon' ? g.coordinates : [];
        const color = rgb(cls.color);
        for (const polygon of polys) {
          this.finds.areas.push({ p, polygon, color: [...color.slice(0, 3), p.jury ? 90 : 55] });
          for (const ring of polygon) this.finds.outlines.push({ p, path: ring, color: [...color.slice(0, 3), p.jury ? 255 : 170] });
        }
        const at = p.point || (Number.isFinite(p.lon) ? [p.lon, p.lat] : polys[0] && ringCentroid(polys[0][0]));
        if (at) {
          const h = p.jury ? FIND_PIN_M : FIND_PIN_M * 0.6;
          this.finds.pins.push({ p, from: [at[0], at[1], 0], to: [at[0], at[1], h], label: `${p.id} ${cls.label}`, color: [...color.slice(0, 3), p.jury ? 255 : 190] });
        }
      }
    }
    this.findCount = finds && finds.features ? finds.features.length : 0;
    this.juryCount = finds && finds.features ? finds.features.filter((f) => f.properties && f.properties.jury).length : 0;

    // the evidence card of a selected find is shown in a panel slot, the right card has its numbers
    this.slot = ctx.ui.slot('finds');
    this.slot.hidden = true;
    this.selected = null;
    this.selectedCard = null;
    ctx.onFrame((dt, state) => {
      if (this.selectedCard && state.selection !== this.selectedCard) {
        this.selected = null;
        this.selectedCard = null;
        this.slot.hidden = true;
        this.slot.replaceChildren();
        ctx.set({});
      }
      return false;
    });
  },

  /**
   * Returns polygon -> city buildings whose centre lies inside it (with their drawn height h).
   * Uses the buildings of the city module, so a plate sits on the same roof the city draws.
   * Without the city module it returns no roofs and the solar area is drawn flat.
   */
  async roofIndex(ctx) {
    let buildings = null;
    try {
      await ctx.ready('city');
      const c = ctx.shared.city;
      if (c && c.safe) buildings = c.safe; // zoned buildings sink in the plan and get no panels
    } catch (e) {
      buildings = null;
    }
    if (!buildings || !buildings.length) return null;
    const k = 500; // buckets of about 170 m by 220 m
    const buckets = new Map();
    for (const b of buildings) {
      const key = `${Math.floor(b.lon * k)},${Math.floor(b.lat * k)}`;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(b);
    }
    return (polygon) => {
      const ring = polygon[0];
      let x0 = Infinity;
      let y0 = Infinity;
      let x1 = -Infinity;
      let y1 = -Infinity;
      for (const [x, y] of ring) {
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
      }
      const out = [];
      for (let bx = Math.floor(x0 * k); bx <= Math.floor(x1 * k); bx++) {
        for (let by = Math.floor(y0 * k); by <= Math.floor(y1 * k); by++) {
          const list = buckets.get(`${bx},${by}`);
          if (!list) continue;
          for (const b of list) if (b.lon >= x0 && b.lon <= x1 && b.lat >= y0 && b.lat <= y1 && insidePolygon(b.lon, b.lat, polygon)) out.push(b);
        }
      }
      return out;
    };
  },

  place(f, byId, roofsIn) {
    const g = f.geometry;
    if (!g) return;
    const p = f.properties;
    const system = SYSTEMS[p.system] ? p.system : null;
    if (!system) return;
    const groups = this.groups[system];
    this.count[system] = (this.count[system] || 0) + 1;
    const kinds = (this.kinds[system] = this.kinds[system] || {});
    kinds[p.kind] = (kinds[p.kind] || 0) + 1;
    const base = rgb(SYSTEMS[system].color);
    const polys = g.type === 'Polygon' ? [g.coordinates] : g.type === 'MultiPolygon' ? g.coordinates : [];
    const paths = g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : [];
    const points = g.type === 'Point' ? [g.coordinates] : g.type === 'MultiPoint' ? g.coordinates : [];
    let as = KIND[p.kind] || (points.length ? 'dot' : paths.length ? 'line' : 'area');

    // a point site drawn as a column or disc; an area site of a point kind is drawn at its centre
    if (as === 'beacon' || as === 'dot') {
      const at = points.length ? points : Number.isFinite(p.centroid_lon) ? [[p.centroid_lon, p.centroid_lat]] : polys.map((poly) => ringCentroid(poly[0]));
      for (const c of at) {
        if (as === 'beacon') {
          const bm = BEACON[p.kind];
          const cap = Number(p[bm.measure]);
          const share = this.capMax[p.kind] && cap > 0 ? Math.sqrt(cap / this.capMax[p.kind]) : 0.5;
          groups.beacon.push({ p, position: [c[0], c[1]], height: bm.height_m * (0.35 + 0.65 * share), radius: bm.radius_m, color: [...base.slice(0, 3), 235] });
        } else {
          const r0 = DOT_RADIUS_M[p.kind] || 20;
          const m = DOT_SIZE_MEASURE[p.kind];
          const r = m && Number(p[m]) > 0 ? r0 * Math.max(0.4, Math.min(2.2, Math.sqrt(Number(p[m]) / 500))) : r0;
          const dim = p.kind === 'substation_today' || p.kind === 'exit_point';
          groups.dot.push({ p, position: [c[0], c[1]], radius: r, color: dim ? mix(base, rgb(PALETTE.muted), 0.55).slice(0, 3).concat(170) : [...base.slice(0, 3), 210] });
        }
      }
      if (as === 'beacon' && polys.length) for (const polygon of polys) groups.area.push({ p, polygon, color: [...base.slice(0, 3), 70] });
      // a new substation that replaces one of today's: an arc from the old site to the new one
      if (p.kind === 'substation_new' && p.replaces && byId.has(p.replaces)) {
        const old = byId.get(p.replaces).geometry;
        if (old && old.type === 'Point' && points.length) groups.arc.push({ p, from: old.coordinates, to: points[0], color: [...base.slice(0, 3), 230] });
      }
      return;
    }

    if (as === 'trees') {
      for (const path of paths) {
        groups.faint.push({ p, path, width: LINE_WIDTH_M.tree_row, color: [...base.slice(0, 3), 150] });
        for (const c of along(path, TREE_SPACING_M)) groups.plant.push({ p, position: c });
      }
      if (!paths.length) as = 'area';
      else return;
    }

    if (paths.length) {
      const faint = as === 'faint';
      for (const path of paths) {
        groups[faint ? 'faint' : 'line'].push({
          p,
          path,
          width: LINE_WIDTH_M[p.kind] || LINE_DEFAULT_M,
          color: faint ? mix(base, rgb(PALETTE.muted), 0.5).slice(0, 3).concat(150) : [...base.slice(0, 3), LINE_ALPHA[p.kind] || 235]
        });
      }
      return;
    }

    for (const polygon of polys) {
      if (!polygon.length || polygon[0].length < 4) continue;
      if (as === 'roof') {
        const found = roofsIn ? roofsIn(polygon) : null;
        if (found && found.length) {
          for (const b of found) groups.roof.push({ p, polygon: lift(b.polygon, b.h + ROOF_LIFT_M), color: roofColor(p[ROOF_MEASURE]) });
          groups.roofEdge.push({ p, path: polygon[0], color: [...base.slice(0, 3), 120] });
        } else groups.area.push({ p, polygon, color: [...base.slice(0, 3), 70] });
      } else if (as === 'heat') {
        groups.heat.push({ p, polygon, path: polygon[0] });
      } else if (as === 'water') {
        groups.water.push({ p, polygon, color: mix(rgb(PALETTE.coast), rgb(PALETTE.shade), 0.35).slice(0, 3).concat(170) });
      } else if (as === 'gap') {
        groups.gap.push({ p, polygon, path: polygon[0], color: [...rgb(PALETTE.warn).slice(0, 3), 70] });
      } else {
        groups.area.push({ p, polygon, color: [...base.slice(0, 3), 80] });
      }
    }
  },

  animated(state) {
    return (state.progress.shade ?? 0) > 0 && this.groups && this.groups.shade.water.length > 0;
  },

  layers(state, ctx) {
    const { deck } = ctx;
    const out = [];
    for (const s of SYSTEM_IDS) {
      const q = state.progress[SYSTEMS[s].control] ?? 0;
      if (q <= 0 || !this.groups) continue;
      const g = this.groups[s];
      const id = (name) => `systems-${s}-${name}`;
      const grow = smooth(clamp01(q));
      if (g.area.length) out.push(new deck.SolidPolygonLayer({ id: id('area'), data: g.area, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: q, pickable: true }));
      if (g.gap.length) {
        out.push(new deck.SolidPolygonLayer({ id: id('gap'), data: g.gap, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: q, pickable: true }));
        out.push(new deck.PathLayer({ id: id('gap-edge'), data: g.gap, getPath: (d) => d.path, getColor: rgb(PALETTE.warn, 200), getWidth: 2, widthUnits: 'meters', widthMinPixels: 1, opacity: q }));
      }
      if (g.heat.length) {
        // hot before the plan, cooled after it: two fills cross-fade with state.plan
        const plan = smooth(clamp01(state.plan));
        out.push(new deck.SolidPolygonLayer({ id: id('heat-hot'), data: g.heat, getPolygon: (d) => d.polygon, getFillColor: rgb(PALETTE.heat, 80), opacity: q * (1 - plan), pickable: plan < 0.5 }));
        out.push(new deck.SolidPolygonLayer({ id: id('heat-cool'), data: g.heat, getPolygon: (d) => d.polygon, getFillColor: rgb(PALETTE.shade, 55), opacity: q * plan, pickable: plan >= 0.5 }));
        out.push(new deck.PathLayer({ id: id('heat-edge'), data: g.heat, getPath: (d) => d.path, getColor: mix(rgb(PALETTE.heat), rgb(PALETTE.shade), plan).slice(0, 3).concat(170), getWidth: 3, widthUnits: 'meters', widthMinPixels: 1, opacity: q, updateTriggers: { getColor: Math.round(plan * 8) } }));
      }
      if (g.water.length) {
        const shimmer = 1 - WATER_SHIMMER + WATER_SHIMMER * Math.sin(state.t * 1.3);
        out.push(new deck.SolidPolygonLayer({ id: id('water'), data: g.water, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: q * shimmer, pickable: true }));
      }
      if (g.roof.length) out.push(new deck.SolidPolygonLayer({ id: id('roof'), data: g.roof, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: q, pickable: true }));
      if (g.roofEdge.length) out.push(new deck.PathLayer({ id: id('roof-edge'), data: g.roofEdge, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: 3, widthUnits: 'meters', widthMinPixels: 1, opacity: q * 0.6 }));
      if (g.faint.length) out.push(new deck.PathLayer({ id: id('faint'), data: g.faint, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: (d) => d.width, widthUnits: 'meters', widthMinPixels: 1, capRounded: true, jointRounded: true, opacity: q, pickable: true }));
      if (g.line.length) out.push(new deck.PathLayer({ id: id('line'), data: g.line, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: (d) => d.width, widthUnits: 'meters', widthMinPixels: 2, capRounded: true, jointRounded: true, opacity: q, pickable: true }));
      if (g.plant.length) {
        out.push(new deck.ColumnLayer({ id: id('trees'), data: g.plant, getPosition: (d) => d.position, diskResolution: 6, radius: TREE_RADIUS_M, extruded: true, getElevation: TREE_HEIGHT_M, elevationScale: grow, getFillColor: rgb(PALETTE.shade, 235), material: { ambient: 0.55, diffuse: 0.5, shininess: 8 }, opacity: Math.min(1, q * 1.5), pickable: true }));
      }
      if (g.dot.length) out.push(new deck.ScatterplotLayer({ id: id('dot'), data: g.dot, getPosition: (d) => d.position, getRadius: (d) => d.radius, radiusUnits: 'meters', radiusMinPixels: 2, getFillColor: (d) => d.color, stroked: true, getLineColor: [255, 255, 255, 120], lineWidthMinPixels: 0.5, opacity: q, pickable: true }));
      if (g.arc.length) out.push(new deck.ArcLayer({ id: id('arc'), data: g.arc, getSourcePosition: (d) => d.from, getTargetPosition: (d) => d.to, getSourceColor: rgb(PALETTE.muted, 200), getTargetColor: (d) => d.color, getWidth: 3, widthMinPixels: 2, getHeight: ARC_HEIGHT, opacity: q, pickable: true }));
      if (g.beacon.length) {
        for (const r of [...new Set(g.beacon.map((d) => d.radius))]) {
          const data = g.beacon.filter((d) => d.radius === r);
          out.push(new deck.ScatterplotLayer({ id: id(`beacon-base-${r}`), data, getPosition: (d) => d.position, getRadius: r * 3.2, radiusUnits: 'meters', filled: true, getFillColor: (d) => [...d.color.slice(0, 3), 45], stroked: true, getLineColor: (d) => d.color, lineWidthUnits: 'meters', getLineWidth: 2, lineWidthMinPixels: 1, opacity: q }));
          out.push(new deck.ColumnLayer({ id: id(`beacon-${r}`), data, getPosition: (d) => d.position, diskResolution: 12, radius: r, extruded: true, getElevation: (d) => d.height, elevationScale: grow, getFillColor: (d) => d.color, material: { ambient: 0.7, diffuse: 0.45, shininess: 40 }, opacity: q, pickable: true }));
        }
      }
    }

    // ring around a selected shelter: its 500 m catchment as a circle
    if (this.selected && this.selected.p && this.selected.p.kind === 'shelter' && this.selected.position) {
      out.push(new deck.ScatterplotLayer({ id: 'systems-selected-catchment', data: [this.selected], getPosition: (d) => [d.position[0], d.position[1], CATCHMENT_LIFT_M], getRadius: CATCHMENT_M, radiusUnits: 'meters', filled: true, getFillColor: rgb(PALETTE.shelters, 28), stroked: true, getLineColor: rgb(PALETTE.shelters, 230), lineWidthUnits: 'meters', getLineWidth: 6, lineWidthMinPixels: 1.5 }));
    }

    // finds of the bonus model
    const qf = state.progress.finds ?? 0;
    if (qf > 0 && this.finds && this.finds.areas.length) {
      const rise = smooth(clamp01(qf));
      out.push(new deck.SolidPolygonLayer({ id: 'systems-finds-area', data: this.finds.areas, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: qf, pickable: true }));
      out.push(new deck.PathLayer({ id: 'systems-finds-outline', data: this.finds.outlines, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: 4, widthUnits: 'meters', widthMinPixels: 1.5, opacity: qf, pickable: true }));
      const pins = this.finds.pins;
      out.push(new deck.LineLayer({ id: 'systems-finds-pin', data: pins, getSourcePosition: (d) => d.from, getTargetPosition: (d) => [d.to[0], d.to[1], d.to[2] * rise], getColor: (d) => d.color, getWidth: 1.5, widthMinPixels: 1, opacity: qf, updateTriggers: { getTargetPosition: Math.round(rise * 20) } }));
      out.push(new deck.TextLayer({ id: 'systems-finds-label', data: pins, getPosition: (d) => [d.to[0], d.to[1], d.to[2] * rise], getText: (d) => d.label, getColor: (d) => d.color, getSize: (d) => (d.p.jury ? 14 : 11), sizeUnits: 'pixels', getTextAnchor: 'start', getAlignmentBaseline: 'bottom', getPixelOffset: [4, -2], fontFamily: 'system-ui, -apple-system, Segoe UI, sans-serif', fontWeight: 600, outlineWidth: 2, outlineColor: [6, 8, 12, 230], fontSettings: { sdf: true }, billboard: true, opacity: qf, pickable: true, updateTriggers: { getPosition: Math.round(rise * 20) } }));
    }
    return out;
  },

  onClick(info, ctx) {
    const d = info.object;
    if (!d || !d.p) return null;
    const lid = String(info.layer && info.layer.id);
    const card = lid.startsWith('systems-finds') ? this.findCard(d.p) : this.siteCard(d, ctx);
    this.selected = lid.startsWith('systems-finds') ? null : d;
    this.selectedCard = card;
    if (lid.startsWith('systems-finds')) this.showEvidence(d.p);
    else {
      this.slot.hidden = true;
      this.slot.replaceChildren();
    }
    ctx.set({});
    return card;
  },

  siteCard(d, ctx) {
    const p = d.p;
    const system = SYSTEMS[p.system] || { label: words(p.system) };
    const receipt = p.verified && p.receipt ? p.receipt : null;
    const status = p.verified ? undefined : 'not verified yet';
    const ids = {};
    if (Array.isArray(p.numbers)) for (const id of p.numbers) ids[String(id).split('.').pop()] = id;
    else if (p.numbers && typeof p.numbers === 'object') Object.assign(ids, p.numbers);
    const rows = [];
    for (const [key, value] of Object.entries(p)) {
      if (SKIP.has(key) || key.startsWith('__') || value == null || typeof value === 'object') continue;
      const m = measure(key);
      // the registry entry wins when it exists; until then the site's own value is shown as unverified
      if (ids[key] && ctx.numbers.has(ids[key])) rows.push({ label: m.label, number: ids[key], unit: m.unit || undefined });
      else if (typeof value === 'number') rows.push({ label: m.label, value, unit: m.unit, receipt, status });
      else if (typeof value === 'boolean') rows.push({ label: m.label, value: value ? 'yes' : 'no' });
      else rows.push({ label: m.label, value: String(value) });
    }
    const inputs = Array.isArray(p.call_ids) ? p.call_ids : [];
    for (const c of inputs) {
      const call = this.calls[c];
      rows.push({ label: `Input: ${call ? call.tool : 'toolkit call'}`, value: call ? call.what : c, receipt: c });
    }
    const kind = KIND_LABEL[p.kind] ? words(KIND_LABEL[p.kind]).replace(/s$/, '') : words(p.kind);
    return {
      kicker: `City system · ${system.label} · ${kind}`,
      title: p.name || p.title || `${kind} ${p.id || ''}`.trim(),
      rows,
      note: p.why || p.text || p.reason || p.note || (p.kind === 'shelter' ? `The ring shows ${CATCHMENT_M} m around the shelter as a straight-line circle, drawn at roof level. The walk distances in this card come from the street network.` : ''),
      source: p.__file || `${this.base}/sites.geojson`
    };
  },

  findCard(p) {
    const cls = FIND_CLASSES[p.cls] || { label: words(p.cls) };
    const r = p.read_sites_call_id || null;
    const zones = (p.toolkit_zones_at_point || p.zones || []).map((z) => ZONE_NAMES[z] || z);
    const rows = [
      { label: 'Class', value: cls.label },
      { label: 'Zone at the point (toolkit)', value: zones.length ? zones.join(', ') : 'none', receipt: r }
    ];
    if (p.river_depth_m_at_point != null) rows.push({ label: 'River flood depth, 1 in 500 years', value: p.river_depth_m_at_point, unit: 'm', receipt: r });
    if (p.coast_depth_m_at_point != null) rows.push({ label: 'Coastal flood at the point', value: p.coast_depth_m_at_point, unit: 'm', receipt: r });
    if (Array.isArray(p.wildfire_classes_at_point) && p.wildfire_classes_at_point.length) rows.push({ label: 'Wildfire class at the point', value: p.wildfire_classes_at_point.join(', '), receipt: r });
    if (p.confidence_mean != null) rows.push({ label: 'Model confidence, mean over the patch', value: p.confidence_mean });
    if (p.confidence_min != null) rows.push({ label: 'Model confidence, lowest pixel', value: p.confidence_min });
    if (p.area_m2 != null) rows.push({ label: 'Patch area', value: p.area_m2, unit: 'm²' });
    if (Array.isArray(p.point)) rows.push({ label: 'Evidence point (lat, lon)', value: `${p.point[1]}, ${p.point[0]}` });
    return {
      kicker: `Satellite model · ${p.jury ? 'find for the jury' : 'reserve find'}`,
      title: `${p.id} ${cls.label}`,
      rows,
      note: 'Class, confidence and area come from our own model, which reads only Sentinel-2 images (scripts/bonus/). Zone and depth at the evidence point come from the toolkit call read_sites. The evidence card with the before, after and zone views is shown in the left panel.',
      source: this.findFile
    };
  },

  showEvidence(p) {
    const file = `${FIND_IMAGES}/${p.id}_${p.cls}.png`;
    const url = new URL(file, new URL('../', document.baseURI)).href;
    const head = document.createElement('div');
    head.className = 'finds-head';
    head.textContent = `Evidence card ${p.id}`;
    const link = document.createElement('a');
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener';
    const img = document.createElement('img');
    img.src = url;
    img.alt = `Evidence card of find ${p.id}: satellite views and the zone at the evidence point`;
    img.style.cssText = 'display:block;width:100%;margin-top:6px;border-radius:6px;border:1px solid rgba(255,255,255,.12)';
    img.onerror = () => {
      head.textContent = `Evidence card ${p.id} is not in this checkout (${file}).`;
      img.remove();
    };
    link.append(img);
    head.style.cssText = 'font-size:12px;color:var(--muted)';
    this.slot.replaceChildren(head, link);
    this.slot.hidden = false;
    img.addEventListener('load', () => this.slot.scrollIntoView({ block: 'nearest' }), { once: true });
  },

  legend(state) {
    const blocks = [];
    const anyOn = SYSTEM_IDS.some((s) => state.on[SYSTEMS[s].control]);
    if (anyOn && !this.files.length) blocks.push('<b>City systems</b> No file in systems/ is in this checkout yet.');
    for (const s of SYSTEM_IDS) {
      if (!state.on[SYSTEMS[s].control]) continue;
      const sys = SYSTEMS[s];
      const kinds = this.kinds[s] || {};
      if (!Object.keys(kinds).length) {
        if (this.files.length) blocks.push(`<b>${sys.label}</b> No ${sys.label.toLowerCase()} file in ${this.base}/ yet.`);
        continue;
      }
      const parts = Object.entries(kinds).map(([k, n]) => `${n} ${KIND_LABEL[k] || words(k).toLowerCase()}`);
      let rule = '';
      if (s === 'energy' && kinds.rooftop_pv) rule = ` Solar plates sit on the roofs of the city buildings in each solar block. A roof is brighter the larger the share of the block's cooling demand its panels cover, full orange from 100 %.`;
      if (s === 'energy' && kinds.substation_new) rule += ' Arcs run from a substation today to the new site that replaces it. Column height of a new substation grows with the cooling peak it serves.';
      if (s === 'shade' && kinds.tree_row) rule = ` One tree is drawn per ${TREE_SPACING_M} m of tree row, ${TREE_HEIGHT_M} m high.`;
      if (s === 'shade' && (kinds.heat_spot || kinds.hot_cell)) rule += ' Heat areas are pink today and turn green in the plan.';
      if (s === 'shelters' && kinds.shelter) rule = ' Column height grows with the capacity of the shelter. Orange cells are farther than a 500 m walk from a shelter.';
      blocks.push(`<span class="sw" style="background:${sys.color}"></span><b>${sys.label}</b> ${parts.join(', ')}.${rule} A click on a site opens its figures and receipts.`);
    }
    if (anyOn && this.files.length) blocks.push(`Sites read from ${this.files.join(', ')}.`);
    if (state.on.finds) {
      if (!this.findCount) blocks.push(`<b>Satellite finds</b> ${this.findFile} is not in this checkout.`);
      else {
        const sw = Object.values(FIND_CLASSES).map((c) => `<span class="sw" style="background:${c.color}"></span>${c.label}`).join(' ');
        blocks.push(`<b>Satellite finds</b> ${this.juryCount} finds for the jury and ${this.findCount - this.juryCount} reserves of our own model, each inside a hazard zone and checked with read_sites. ${sw}<br>A click on a find opens its evidence card.`);
      }
    }
    return blocks.join('<br>');
  }
};
