// Package 7: the city systems (power, transit, shade, shelters) as clickable projects, and the finds
// of the bonus model. Contract for the sites: systems/README.md. Module contract: twin/README.md.
// Layer ids start with "systems-".
//
// Sites: systems/sites.geojson (merged by twin_api.systems.sites). While that file is missing the
// module reads the per-system files that exist. Without any file the system draws nothing.
// Feature properties used: id, system, kind, receipt, verified, call_ids, text, and every measure with
// the unit in its name (capacity_people, mwh_per_year, ...). Optional: name, title or label, numbers
// (ids in data/numbers.json, as a list or as {measure: id}), replaces (substation_new), in_zone
// (substation_today), built (wind_cell), rank (crossing), walk_limit_m (shelters).
//
// Each kind has its own look (KIND below). An unknown kind is drawn by its geometry.
// Finds: data/bonus/valencia/finds.geojson with the evidence cards in data/bonus/valencia/finds/.
//
// ?systems=<folder> reads the site files from another folder, ?finds=<file> another finds file.

import { PALETTE, rgb, mix, smooth, clamp01, E1 } from '../core/style.js';
import * as e1 from './e1/systems.js'; // the look E1, used when E1 is on

// ---- display assumptions, named in the legend
const TREE_SPACING_M = 12; // one drawn tree per 12 m of a tree row
const TREE_HEIGHT_M = 10; // drawn height of a planted tree
const TREE_RADIUS_M = 3.2;
const TREE_MIN_ZOOM = 15; // trees are drawn from this zoom on; further out only the row line, so rows do not merge into a carpet
const ROOF_LIFT_M = 0.6; // solar plate above the roof it sits on
const SHELTER_ROOF_LIFT_M = 1.2; // lit shelter roof, above a solar plate on the same roof
const COLUMN = {
  // drawn column per point site. With a measure, the height grows with the square root of the site's
  // share of the largest site of its kind, up to height_m; the scale is a display choice.
  new_shelter: { height_m: 55, radius_m: 9, measure: 'capacity_people', base: true, alpha: 200 },
  existing_building: { height_m: 30, radius_m: 4, measure: 'capacity_people', base: false, alpha: 160 }, // stands on the building's own roof
  substation_new: { height_m: 140, radius_m: 20, measure: null, base: true, alpha: 235 }
};
const TRANSIT_QUIET = 0.45; // transit sites are mixed this far toward grey, so they do not outshine the plan; a hovered or selected site has full colour
const CANOPY_HEIGHT_M = 3; // ground solar: panel rows on canopies over paved yards
const CANOPY_ROW_M = 6; // distance between two drawn panel rows
const CANOPY_ROW_WIDTH_M = 3;
const WIND_MAST_M = 100; // the wind figures of a wind cell are given at 100 m above ground (receipt value wind_power_100m)
const WIND_MAST_RADIUS_M = 4;
const WIND_RING_M = 50; // ring on the ground around a wind cell's point
const DOT_RADIUS_M = { substation_today: 26, demand_point: 22 };
const DOT_SIZE_MEASURE = { demand_point: 'residents' }; // dot area grows with this measure
const DOT_SIZE_REF = 500; // a dot of this many residents has the radius in DOT_RADIUS_M
const LINE_WIDTH_M = { tree_row: 3 };
const LINE_DEFAULT_M = 8;
const CROSSING_WIDTH_M = { first: 9, last: 2 }; // crossing width from the first to the last rank
// solar plate on a roof: dim where the block's panels cover little of its cooling demand, bright from 100 %.
// Used only when the sites carry this measure; otherwise every plate has one colour.
const ROOF_MEASURE = 'pv_share_of_cooling_pct';
const roofColor = (share) => [...mix(rgb(PALETTE.buildingLit), rgb(PALETTE.energy), 0.3 + 0.7 * clamp01((Number(share) || 0) / 100)).slice(0, 3), 235];
const ROOF_TINT = 0.45; // share of the power colour in a plain solar plate: enough to read as solar, quiet enough when nearly every standing roof of the plan carries a plate
const ROOF_PLAIN = [...mix(rgb(PALETTE.buildingLit), rgb(PALETTE.energy), ROOF_TINT).slice(0, 3), 215];
const INPUT_NAMES_SHOWN = 3; // an input row names this many layers of a toolkit call and counts the rest
const ARC_HEIGHT = 0.6; // arc from a replaced substation to its new site
const WATER_SHIMMER = 0.18; // share of the wetland opacity that pulses
const CATCHMENT_LIFT_M = 30; // the walk-limit ring of a selected shelter floats at roof level so buildings do not hide it
const FIND_PIN_M = 70; // height of the label pin over a find
const FIND_FILE = 'data/bonus/valencia/finds.geojson';
const FIND_IMAGES = 'data/bonus/valencia/finds';

const SYSTEMS = {
  energy: { control: 'power', label: 'Power', note: 'rooftop and ground solar, wind, substations', color: PALETTE.energy },
  transit: { control: 'transit', label: 'Transit', note: 'demand and river crossings', color: PALETTE.transit },
  shade: { control: 'shade', label: 'Shade', note: 'tree rows and wetlands where heat lands', color: PALETTE.shade },
  shelters: { control: 'shelters', label: 'Shelters', note: 'safe buildings within a walk', color: PALETTE.shelters }
};
const SYSTEM_IDS = Object.keys(SYSTEMS);

// kind -> how it is drawn. roof: solar plates on the roofs of the city buildings. canopy: rows of panels
// over the ground. mast: thin column with a ring. column: column on the ground. lit: the shelter's
// own building with a lit roof and a column on top. dot: flat disc. crossing: line, wider by rank.
// trees: planted columns along a path. heat: hot area that cools with the plan. water: wetland.
const KIND = {
  rooftop_pv: 'roof',
  ground_pv: 'canopy',
  wind_cell: 'mast',
  substation_new: 'column',
  substation_today: 'dot',
  crossing: 'crossing',
  demand_point: 'dot',
  heat_spot: 'heat',
  tree_row: 'trees',
  wetland: 'water',
  existing_building: 'lit',
  new_shelter: 'column'
};
// kind -> [one, many]
const KIND_LABEL = {
  rooftop_pv: ['rooftop solar block', 'rooftop solar blocks'],
  ground_pv: ['ground solar site', 'ground solar sites'],
  wind_cell: ['wind cell', 'wind cells'],
  substation_new: ['new substation', 'new substations'],
  substation_today: ['substation today', 'substations today'],
  crossing: ['river crossing', 'river crossings'],
  demand_point: ['demand point', 'demand points'],
  heat_spot: ['heat spot', 'heat spots'],
  tree_row: ['tree row', 'tree rows'],
  wetland: ['wetland', 'wetlands'],
  existing_building: ['existing building as shelter', 'existing buildings as shelters'],
  new_shelter: ['new shelter', 'new shelters']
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

// properties that are no row of a card: identity, text, receipts, internal references
const SKIP = new Set(['id', 'system', 'kind', 'name', 'title', 'label', 'spot', 'why', 'text', 'receipt', 'verified', 'call_ids', 'numbers', 'note', 'reason', 'centroid_lon', 'centroid_lat', 'building_id', 'source_file', 'values_from', 'zone_source', 'receipt_group', 'building_floors_source', 'zone_mid_lonlat']);
// measure names whose unit is the whole name or whose words read badly
const LABELS = {
  kwp: ['Peak power', 'kWp'],
  mwh_per_year: ['Energy', 'MWh per year'],
  aep_mwh: ['Energy of one turbine', 'MWh per year'],
  pvout_kwh_per_kwp_day: ['PV output', 'kWh per kWp a day'],
  pvout_city_percentile: ['PV output, percentile among the city cells', ''],
  ghi_kwh_per_m2_day: ['Solar radiation', 'kWh per m² a day'],
  zone_share_max: ['Largest share of the site in a counted zone', ''],
  green_share: ['Green share of the land', ''],
  max_depth_rp500_m: ['Deepest river flood on the line, 1 in 500 years', 'm'],
  max_depth_rp500_100m_m: ['Deepest river flood on the line, 1 in 500 years, 100 m grid', 'm'],
  max_depth_rp100_m: ['Deepest river flood on the line, 1 in 100 years', 'm'],
  max_depth_rp10_m: ['Deepest river flood on the line, 1 in 10 years', 'm'],
  benefit_residents_per_m: ['Residents linked per metre in the zone', ''],
  receipt_not_modelled: ['Zones the toolkit does not model here', ''],
  hazards: ['Hazard zones', '']
};
// lowest and highest value of a measure shown as one row after the measure itself, and only when they differ
const RANGES = [{ mean: 'pvout_kwh_per_kwp_day', min: 'pvout_min', max: 'pvout_max', label: 'PV output, lowest to highest cell', unit: 'kWh per kWp a day' }];
const RANGE_KEYS = new Set(RANGES.flatMap((r) => [r.min, r.max]));
// unit suffixes of measure names, longest first
const UNITS = [['_per_ha', 'per ha'], ['_m_s', 'm/s'], ['_ms', 'm/s'], ['_w_m2', 'W/m²'], ['_mwh_a', 'MWh per year'], ['_km2', 'km²'], ['_m2', 'm²'], ['_m3', 'm³'], ['_gwh', 'GWh'], ['_mwh', 'MWh'], ['_kwh', 'kWh'], ['_kwp', 'kWp'], ['_mw', 'MW'], ['_kw', 'kW'], ['_kv', 'kV'], ['_km', 'km'], ['_ha', 'ha'], ['_pct', '%'], ['_people', 'people'], ['_m', 'm']];

function words(s) {
  const t = String(s || '').replace(/_/g, ' ').trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function measure(key) {
  if (LABELS[key]) return { label: LABELS[key][0], unit: LABELS[key][1] };
  // zone keys inside a name read as the zone's name: length_in_flood_river_m -> Length in river flood
  let name = key;
  for (const [z, n] of Object.entries(ZONE_NAMES)) name = name.replace(z, n.replace(/ /g, '_'));
  for (const [suffix, unit] of UNITS) if (name.endsWith(suffix)) return { label: words(name.slice(0, -suffix.length)), unit };
  return { label: words(name), unit: /^residents/.test(key) ? 'residents' : '' };
}

// a share between 0 and 1 is shown in percent: green_share, tree_share_after, need_covered_by_building, capacity_factor
const isShare = (key, unit) => /(^|_)share(_|$)/.test(key) || /^need_covered/.test(key) || key === 'capacity_factor' || /^share\b/.test(unit || '');
const percent = (v) => Math.round(v * 1000) / 10;
const shareUnit = (unit) => (/^share\b/.test(unit || '') ? String(unit).replace(/^share/, '%') : '%');

function kindLabel(kind, n = 1) {
  const l = KIND_LABEL[kind];
  return l ? l[n === 1 ? 0 : 1] : words(kind).toLowerCase();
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

/** East-west rows across a polygon every `step` metres: [[x0, y], [x1, y]] per row piece. */
function rows(polygon, step) {
  let y0 = Infinity;
  let y1 = -Infinity;
  for (const [, y] of polygon[0]) {
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  }
  const dy = step / 110540;
  const out = [];
  for (let y = y0 + dy / 2; y < y1; y += dy) {
    const xs = [];
    for (const ring of polygon) {
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const [xi, yi] = ring[i];
        const [xj, yj] = ring[j];
        if (yi > y !== yj > y) xs.push(xi + ((y - yi) * (xj - xi)) / (yj - yi));
      }
    }
    xs.sort((a, b) => a - b);
    for (let k = 0; k + 1 < xs.length; k += 2) out.push([[xs[k], y], [xs[k + 1], y]]);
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

const css = (c) => `rgba(${c[0]},${c[1]},${c[2]},${((c[3] ?? 255) / 255).toFixed(2)})`;

/** A small HTML key in the legend that looks like the drawn shape. */
function icon(look, color) {
  const c = css(color);
  const box = 'display:inline-block;margin-right:5px;vertical-align:-1px;';
  if (look === 'dot') return `<span style="${box}width:9px;height:9px;border-radius:50%;background:${c}"></span>`;
  if (look === 'line') return `<span style="${box}width:14px;height:3px;border-radius:2px;background:${c};vertical-align:2px"></span>`;
  if (look === 'column') return `<span style="${box}width:4px;height:12px;border-radius:2px 2px 0 0;background:${c};vertical-align:-2px"></span>`;
  if (look === 'mast') return `<span style="${box}width:2px;height:13px;background:${c};opacity:.7;vertical-align:-2px"></span>`;
  if (look === 'lit') return `<span style="${box}width:10px;height:12px;background:linear-gradient(${c},${c}) 50% 0/3px 7px no-repeat,linear-gradient(${c},${c}) 0 100%/10px 5px no-repeat;vertical-align:-2px"></span>`;
  if (look === 'trees') return `<span style="${box}width:14px;height:6px;background:radial-gradient(circle,${c} 1.6px,transparent 2px) 0 50%/5px 6px repeat-x;vertical-align:1px"></span>`;
  if (look === 'canopy') return `<span style="${box}width:10px;height:10px;background:repeating-linear-gradient(0deg,${c} 0 2px,transparent 2px 4px)"></span>`;
  return `<span style="${box}width:10px;height:10px;border-radius:2px;background:${c}"></span>`;
}

function emptyGroups() {
  return { roof: [], roofEdge: [], area: [], heat: [], water: [], line: [], faint: [], canopy: [], mast: [], trees: [], dot: [], column: [], lit: [], arc: [], plant: [] };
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

    // solar plates and lit shelters sit on the roofs the city module draws
    const onRoofs = features.some((f) => KIND[f.properties.kind] === 'roof' || KIND[f.properties.kind] === 'lit');
    this.roofs = onRoofs ? await this.buildingIndex(ctx) : null;
    this.roofScale = features.some((f) => KIND[f.properties.kind] === 'roof' && f.properties[ROOF_MEASURE] != null);

    this.groups = {};
    this.count = {};
    this.kinds = {};
    this.sizeMax = {};
    this.rankMax = {};
    this.sized = {}; // kinds whose column height follows a measure
    for (const s of SYSTEM_IDS) this.groups[s] = emptyGroups();
    for (const f of features) {
      const p = f.properties;
      const c = COLUMN[p.kind];
      if (c && c.measure && Number(p[c.measure]) > 0) {
        this.sizeMax[p.kind] = Math.max(this.sizeMax[p.kind] || 0, Number(p[c.measure]));
        this.sized[p.kind] = true;
      }
      if (Number(p.rank) > 0) this.rankMax[p.kind] = Math.max(this.rankMax[p.kind] || 0, Number(p.rank));
    }
    // the toolkit calls behind the sites, for the input rows of a card (the call log loads asynchronously)
    this.calls = {};
    const callIds = [...new Set(features.flatMap((f) => [...(Array.isArray(f.properties.call_ids) ? f.properties.call_ids : []), ...(f.properties.receipt ? [f.properties.receipt] : [])]))];
    await Promise.all(callIds.map(async (c) => {
      try {
        const call = await ctx.calllog.get(c);
        if (!call) return;
        const a = call.args || {};
        let what = a.kind || a.name || (a.sites ? 'sites' : a.boundary_ref ? 'city boundary' : '') || c;
        if (a.layers) {
          const names = [].concat(a.layers).map((l) => String(l).replace(/_/g, ' '));
          const rest = names.length - INPUT_NAMES_SHOWN;
          what = rest > 1 ? `${names.slice(0, INPUT_NAMES_SHOWN).join(', ')} and ${rest} more layers` : names.join(', ');
        }
        this.calls[c] = { tool: call.tool, what: String(what).replace(/_/g, ' ') };
      } catch (e) {
        /* a call missing from the log keeps its bare id */
      }
    }));
    const byId = new Map(features.map((f) => [f.properties.id, f]));
    for (const f of features) this.place(f, byId);
    // one column layer per radius: the data arrays are built here once, never per frame
    for (const s of SYSTEM_IDS) {
      const g = this.groups[s];
      g.columnBy = [...new Set(g.column.map((d) => d.radius))].map((r) => ({ r, data: g.column.filter((d) => d.radius === r), base: g.column.filter((d) => d.radius === r && d.base) }));
    }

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
    this.selectedRing = null;
    this.selectedHi = null;
    this.selectedCard = null;
    this.treesNear = (ctx.view.get().zoom ?? 0) >= TREE_MIN_ZOOM;
    ctx.onFrame((dt, state) => {
      // trees show from TREE_MIN_ZOOM on: redraw once when the camera crosses it
      const near = (ctx.view.get().zoom ?? 0) >= TREE_MIN_ZOOM;
      if (near !== this.treesNear) {
        this.treesNear = near;
        ctx.set({});
      }
      if (this.selectedCard && state.selection !== this.selectedCard) {
        this.selected = null;
        this.selectedRing = null;
        this.selectedHi = null;
        this.selectedCard = null;
        this.slot.hidden = true;
        this.slot.replaceChildren();
        ctx.set({});
      }
      return false;
    });
  },

  /**
   * Returns the city buildings that stand in the plan (safe and receiving), with their drawn height h:
   * `inPolygon(polygon)` lists those whose centre lies inside it, `at(lon, lat)` the one whose footprint
   * holds the point. Uses the buildings of the city module, so a plate sits on the same roof the city
   * draws. Without the city module it returns null and the sites are drawn on the ground.
   */
  async buildingIndex(ctx) {
    let buildings = null;
    try {
      await ctx.ready('city');
      const c = ctx.shared.city;
      if (c) buildings = [...(c.safe || []), ...(c.receiving || [])]; // zoned buildings sink in the plan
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
    const near = (x0, y0, x1, y1, fn) => {
      for (let bx = Math.floor(x0 * k); bx <= Math.floor(x1 * k); bx++) {
        for (let by = Math.floor(y0 * k); by <= Math.floor(y1 * k); by++) {
          const list = buckets.get(`${bx},${by}`);
          if (list) for (const b of list) fn(b);
        }
      }
    };
    return {
      inPolygon(polygon) {
        let x0 = Infinity;
        let y0 = Infinity;
        let x1 = -Infinity;
        let y1 = -Infinity;
        for (const [x, y] of polygon[0]) {
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
        const out = [];
        near(x0, y0, x1, y1, (b) => {
          if (b.lon >= x0 && b.lon <= x1 && b.lat >= y0 && b.lat <= y1 && insidePolygon(b.lon, b.lat, polygon)) out.push(b);
        });
        return out;
      },
      at(lon, lat) {
        // a footprint's centre lies within one bucket of any point inside it, except for very large buildings.
        // Only the outline counts: a site point at the centre of a building with a courtyard lies in the courtyard.
        const pad = 1 / k;
        let found = null;
        near(lon - pad, lat - pad, lon + pad, lat + pad, (b) => {
          if (!found && insidePolygon(lon, lat, [b.polygon[0]])) found = b;
        });
        return found;
      }
    };
  },

  place(f, byId) {
    const g = f.geometry;
    if (!g) return;
    const p = f.properties;
    const system = SYSTEMS[p.system] ? p.system : null;
    if (!system) return;
    const groups = this.groups[system];
    this.count[system] = (this.count[system] || 0) + 1;
    const kinds = (this.kinds[system] = this.kinds[system] || {});
    kinds[p.kind] = (kinds[p.kind] || 0) + 1;
    const base = system === 'transit' ? mix(rgb(SYSTEMS[system].color), rgb(PALETTE.muted), TRANSIT_QUIET) : rgb(SYSTEMS[system].color);
    const polys = g.type === 'Polygon' ? [g.coordinates] : g.type === 'MultiPolygon' ? g.coordinates : [];
    const paths = g.type === 'LineString' ? [g.coordinates] : g.type === 'MultiLineString' ? g.coordinates : [];
    const points = g.type === 'Point' ? [g.coordinates] : g.type === 'MultiPoint' ? g.coordinates : [];
    let as = KIND[p.kind] || (points.length ? 'dot' : paths.length ? 'line' : 'area');
    // a point kind given as an area is drawn at the area's centre
    const at = points.length ? points : Number.isFinite(p.centroid_lon) ? [[p.centroid_lon, p.centroid_lat]] : polys.map((poly) => ringCentroid(poly[0]));
    const column = (c, z = 0) => {
      const spec = COLUMN[p.kind];
      const v = spec.measure ? Number(p[spec.measure]) : NaN;
      const share = this.sizeMax[p.kind] && v > 0 ? Math.sqrt(v / this.sizeMax[p.kind]) : 0.5;
      return { p, position: [c[0], c[1], z], height: spec.height_m * (0.35 + 0.65 * share), radius: spec.radius_m, base: spec.base && z === 0, color: [...base.slice(0, 3), spec.alpha] };
    };

    // the shelter's own building: its roof lights up and a column stands on it; without the building, a column on the ground
    if (as === 'lit') {
      for (const c of at) {
        const b = this.roofs ? this.roofs.at(c[0], c[1]) : null;
        if (b) {
          groups.lit.push({ p, position: [c[0], c[1]], polygon: lift(b.polygon, b.h + SHELTER_ROOF_LIFT_M), color: [...base.slice(0, 3), 210] });
          groups.column.push(column(c, b.h + SHELTER_ROOF_LIFT_M));
        } else groups.column.push({ ...column(c), base: true });
      }
      return;
    }

    if (as === 'column') {
      for (const c of at) groups.column.push(column(c));
      if (polys.length) for (const polygon of polys) groups.area.push({ p, polygon, color: [...base.slice(0, 3), 70] });
      // a new substation that replaces one of today's: an arc from the old site to the new one
      if (p.replaces && byId.has(p.replaces)) {
        const old = byId.get(p.replaces).geometry;
        if (old && old.type === 'Point' && at.length) groups.arc.push({ p, from: old.coordinates, to: at[0], color: [...base.slice(0, 3), 230] });
      }
      return;
    }

    if (as === 'mast') {
      const built = p.built !== false;
      for (const c of at) groups.mast.push({ p, position: [c[0], c[1]], color: [...base.slice(0, 3), built ? 235 : 110] });
      return;
    }

    if (as === 'dot') {
      for (const c of at) {
        const r0 = DOT_RADIUS_M[p.kind] || 20;
        const m = DOT_SIZE_MEASURE[p.kind];
        const r = m && Number(p[m]) > 0 ? r0 * Math.max(0.4, Math.min(2.2, Math.sqrt(Number(p[m]) / DOT_SIZE_REF))) : r0;
        if (p.kind === 'substation_today') {
          // today's substations are muted; those in a hazard zone get an amber ring
          const zoned = p.in_zone === true;
          groups.dot.push({ p, position: [c[0], c[1]], radius: r, color: mix(base, rgb(PALETTE.muted), 0.55).slice(0, 3).concat(zoned ? 120 : 170), line: zoned ? rgb(PALETTE.warn, 240) : [255, 255, 255, 120], lineWidth: zoned ? 6 : 1 });
        } else groups.dot.push({ p, position: [c[0], c[1]], radius: r, color: [...base.slice(0, 3), 170], line: [255, 255, 255, 90], lineWidth: 1 });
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
      // a crossing is wider and brighter the higher its rank (rank 1 links the most residents per metre in the zone)
      let width = LINE_WIDTH_M[p.kind] || LINE_DEFAULT_M;
      let alpha = 235;
      if (as === 'crossing') {
        const n = this.rankMax[p.kind] || 0;
        const t = n > 1 && Number(p.rank) > 0 ? 1 - (Number(p.rank) - 1) / (n - 1) : 0.5;
        width = CROSSING_WIDTH_M.last + (CROSSING_WIDTH_M.first - CROSSING_WIDTH_M.last) * t * t;
        alpha = Math.round(60 + 140 * t);
      }
      for (const path of paths) groups.line.push({ p, path, width, color: [...base.slice(0, 3), alpha] });
      return;
    }

    for (const polygon of polys) {
      if (!polygon.length || polygon[0].length < 4) continue;
      if (as === 'roof') {
        const found = this.roofs ? this.roofs.inPolygon(polygon) : null;
        if (found && found.length) {
          const color = this.roofScale ? roofColor(p[ROOF_MEASURE]) : ROOF_PLAIN;
          for (const b of found) groups.roof.push({ p, polygon: lift(b.polygon, b.h + ROOF_LIFT_M), color });
          groups.roofEdge.push({ p, path: polygon[0], color: [...base.slice(0, 3), 70] });
        } else groups.area.push({ p, polygon, color: [...base.slice(0, 3), 70] });
      } else if (as === 'canopy') {
        groups.area.push({ p, polygon, color: [...mix(base, rgb(PALETTE.ground), 0.6).slice(0, 3), 150] });
        for (const [a, b] of rows(polygon, CANOPY_ROW_M)) groups.canopy.push({ p, from: [a[0], a[1], CANOPY_HEIGHT_M], to: [b[0], b[1], CANOPY_HEIGHT_M] });
      } else if (as === 'heat') {
        groups.heat.push({ p, polygon, path: polygon[0] });
      } else if (as === 'water') {
        groups.water.push({ p, polygon, color: mix(rgb(PALETTE.coast), rgb(PALETTE.shade), 0.35).slice(0, 3).concat(170) });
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
      if (g.canopy.length) out.push(new deck.LineLayer({ id: id('canopy'), data: g.canopy, getSourcePosition: (d) => d.from, getTargetPosition: (d) => d.to, getColor: rgb(PALETTE.energy, 230), getWidth: CANOPY_ROW_WIDTH_M, widthUnits: 'meters', widthMinPixels: 1, opacity: q, pickable: true }));
      if (g.roof.length) out.push(new deck.SolidPolygonLayer({ id: id('roof'), data: g.roof, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: q, pickable: true }));
      if (g.roofEdge.length) out.push(new deck.PathLayer({ id: id('roof-edge'), data: g.roofEdge, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: 3, widthUnits: 'meters', widthMinPixels: 1, opacity: q * 0.6 }));
      if (g.lit.length) out.push(new deck.SolidPolygonLayer({ id: id('lit'), data: g.lit, getPolygon: (d) => d.polygon, getFillColor: (d) => d.color, opacity: q, pickable: true }));
      // a hovered transit site takes its full colour (deck.gl autoHighlight)
      const hover = s === 'transit' ? { autoHighlight: true, highlightColor: rgb(SYSTEMS[s].color, 255) } : {};
      // tree rows: the line carries the row at city zoom, the trees take over from TREE_MIN_ZOOM
      if (g.faint.length) out.push(new deck.PathLayer({ id: id('faint'), data: g.faint, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: (d) => d.width, widthUnits: 'meters', widthMinPixels: 1, capRounded: true, jointRounded: true, opacity: q * (g.plant.length && this.treesNear ? 0.6 : 1), pickable: true }));
      if (g.line.length) out.push(new deck.PathLayer({ id: id('line'), data: g.line, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: (d) => d.width, widthUnits: 'meters', widthMinPixels: 1, capRounded: true, jointRounded: true, opacity: q, pickable: true, ...hover }));
      if (g.plant.length) {
        out.push(new deck.ColumnLayer({ id: id('trees'), data: g.plant, getPosition: (d) => d.position, diskResolution: 6, radius: TREE_RADIUS_M, extruded: true, getElevation: TREE_HEIGHT_M, elevationScale: grow, getFillColor: rgb(PALETTE.shade, 235), material: { ambient: 0.55, diffuse: 0.5, shininess: 8 }, opacity: Math.min(1, q * 1.5), visible: this.treesNear, pickable: true }));
      }
      if (g.dot.length) out.push(new deck.ScatterplotLayer({ id: id('dot'), data: g.dot, getPosition: (d) => d.position, getRadius: (d) => d.radius, radiusUnits: 'meters', radiusMinPixels: 2, getFillColor: (d) => d.color, stroked: true, getLineColor: (d) => d.line, getLineWidth: (d) => d.lineWidth, lineWidthUnits: 'meters', lineWidthMinPixels: 0.5, opacity: q, pickable: true, ...hover }));
      if (g.mast.length) {
        out.push(new deck.ScatterplotLayer({ id: id('mast-ring'), data: g.mast, getPosition: (d) => d.position, getRadius: WIND_RING_M, radiusUnits: 'meters', filled: true, getFillColor: (d) => [...d.color.slice(0, 3), 30], stroked: true, getLineColor: (d) => d.color, lineWidthUnits: 'meters', getLineWidth: 3, lineWidthMinPixels: 1, opacity: q }));
        out.push(new deck.ColumnLayer({ id: id('mast'), data: g.mast, getPosition: (d) => d.position, diskResolution: 8, radius: WIND_MAST_RADIUS_M, extruded: true, getElevation: WIND_MAST_M, elevationScale: grow, getFillColor: (d) => d.color, material: { ambient: 0.7, diffuse: 0.45, shininess: 40 }, opacity: q, pickable: true }));
      }
      if (g.arc.length) out.push(new deck.ArcLayer({ id: id('arc'), data: g.arc, getSourcePosition: (d) => d.from, getTargetPosition: (d) => d.to, getSourceColor: rgb(PALETTE.muted, 200), getTargetColor: (d) => d.color, getWidth: 3, widthMinPixels: 2, getHeight: ARC_HEIGHT, opacity: q, pickable: true }));
      for (const { r, data, base } of g.columnBy) {
        if (base.length) out.push(new deck.ScatterplotLayer({ id: id(`column-base-${r}`), data: base, getPosition: (d) => d.position, getRadius: r * 3.2, radiusUnits: 'meters', filled: true, getFillColor: (d) => [...d.color.slice(0, 3), 45], stroked: true, getLineColor: (d) => d.color, lineWidthUnits: 'meters', getLineWidth: 2, lineWidthMinPixels: 1, opacity: q }));
        out.push(new deck.ColumnLayer({ id: id(`column-${r}`), data, getPosition: (d) => d.position, diskResolution: 12, radius: r, extruded: true, getElevation: (d) => d.height, elevationScale: grow, getFillColor: (d) => d.color, material: { ambient: 0.7, diffuse: 0.45, shininess: 40 }, opacity: q, pickable: true }));
      }
    }

    // the selected line or disc in its system's full colour
    if (this.selectedHi) {
      if (this.selectedHi[0].path) out.push(new deck.PathLayer({ id: 'systems-selected-path', data: this.selectedHi, getPath: (d) => d.path, getColor: (d) => d.color, getWidth: (d) => d.width, widthUnits: 'meters', widthMinPixels: 3, capRounded: true, jointRounded: true }));
      else out.push(new deck.ScatterplotLayer({ id: 'systems-selected-dot', data: this.selectedHi, getPosition: (d) => d.position, getRadius: (d) => d.radius, radiusUnits: 'meters', radiusMinPixels: 4, getFillColor: (d) => d.color, stroked: true, getLineColor: [255, 255, 255, 230], lineWidthMinPixels: 1.5 }));
    }

    // ring around a selected shelter: its walk limit as a straight-line circle
    if (this.selectedRing) {
      out.push(new deck.ScatterplotLayer({ id: 'systems-selected-catchment', data: this.selectedRing, getPosition: (d) => d.position, getRadius: (d) => d.radius, radiusUnits: 'meters', filled: true, getFillColor: rgb(PALETTE.shelters, 28), stroked: true, getLineColor: rgb(PALETTE.shelters, 230), lineWidthUnits: 'meters', getLineWidth: 6, lineWidthMinPixels: 1.5 }));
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
    return E1 ? e1.systems(this, state, ctx, out) : out;
  },

  onClick(info, ctx) {
    const d = info.object;
    if (!d || !d.p) return null;
    const lid = String(info.layer && info.layer.id);
    const isFind = lid.startsWith('systems-finds');
    const card = isFind ? this.findCard(d.p) : E1 ? e1.card(this.siteCard(d, ctx)) : this.siteCard(d, ctx);
    this.selected = isFind ? null : d;
    const limit = !isFind && d.p.system === 'shelters' ? Number(d.p.walk_limit_m) : NaN;
    this.selectedRing = limit > 0 && d.position ? [{ position: [d.position[0], d.position[1], CATCHMENT_LIFT_M], radius: limit }] : null;
    const full = !isFind && SYSTEMS[d.p.system] ? rgb(SYSTEMS[d.p.system].color, 255) : null;
    if (full && d.path && (lid.endsWith('-line') || lid.endsWith('-faint'))) this.selectedHi = [{ path: d.path, width: d.width * 1.5, color: full }];
    else if (full && lid.endsWith('-dot')) this.selectedHi = [{ position: d.position, radius: d.radius, color: full }];
    else this.selectedHi = null;
    this.selectedCard = card;
    if (isFind) this.showEvidence(d.p);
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
    // the site's own figures share one receipt: it is shown once in the first row, not on every figure.
    // A registry number keeps its own chip when its call id differs from that receipt.
    const receipt = p.verified && p.receipt ? p.receipt : null;
    const ids = {};
    if (Array.isArray(p.numbers)) for (const id of p.numbers) ids[String(id).split('.').pop()] = id;
    else if (p.numbers && typeof p.numbers === 'object') Object.assign(ids, p.numbers);
    const rows = [receipt
      ? { label: 'Receipt of the site figures', value: (this.calls[receipt] && this.calls[receipt].tool) || 'toolkit call', receipt }
      : { label: 'Receipt of the site figures', value: 'none yet', status: 'not verified yet' }];
    for (const [key, value] of Object.entries(p)) {
      if (SKIP.has(key) || RANGE_KEYS.has(key) || key.startsWith('__') || value == null) continue;
      const m = measure(key);
      // a list of names or zones reads as text; other objects (receipt details, zone shares) stay out of the card
      if (Array.isArray(value)) {
        if (value.length && value.every((v) => typeof v === 'string')) rows.push({ label: m.label, value: value.map((v) => ZONE_NAMES[v] || v).join(', ') });
        continue;
      }
      if (typeof value === 'object') continue;
      // the registry entry wins when it exists; otherwise the site's own value, covered by the first row
      const n = ids[key] && ctx.numbers.has(ids[key]) ? ctx.numbers.get(ids[key]) : null;
      if (n && n.value != null && typeof n.value === 'number' && isShare(key, n.unit) && n.value >= 0 && n.value <= 1) {
        const r = ctx.numbers.receipt(ids[key]);
        rows.push({ label: m.label, value: percent(n.value), unit: shareUnit(n.unit), receipt: r && r !== receipt ? r : undefined, status: r ? undefined : 'not verified yet' });
      } else if (n && receipt && ctx.numbers.receipt(ids[key]) === receipt && n.value != null) rows.push({ label: m.label, value: n.value, unit: m.unit || n.unit });
      else if (n) rows.push({ label: m.label, number: ids[key], unit: m.unit || undefined });
      else if (typeof value === 'boolean') rows.push({ label: m.label, value: value ? 'yes' : 'no' });
      else if (typeof value === 'number' && isShare(key) && value >= 0 && value <= 1) rows.push({ label: m.label, value: percent(value), unit: '%' });
      else rows.push({ label: m.label, value: typeof value === 'number' ? value : String(value), unit: typeof value === 'number' ? m.unit : undefined });
      for (const r of RANGES) {
        if (key !== r.mean) continue;
        const lo = Number(p[r.min]);
        const hi = Number(p[r.max]);
        if (Number.isFinite(lo) && Number.isFinite(hi) && lo !== hi) rows.push({ label: r.label, value: `${lo} to ${hi}`, unit: r.unit });
      }
    }
    const inputs = Array.isArray(p.call_ids) ? p.call_ids : [];
    for (const c of inputs) {
      const call = this.calls[c];
      rows.push({ label: `Input, ${call ? call.tool : 'toolkit call'}`, value: call ? call.what : c, receipt: c });
    }
    const kind = words(kindLabel(p.kind));
    return {
      kicker: `City system · ${system.label} · ${kind}`,
      title: p.name || p.title || (p.label && words(p.label)) || `${kind} ${p.id || ''}`.trim(),
      rows,
      note: p.why || p.text || p.reason || p.note || '',
      source: p.source_file && p.__file && p.source_file !== p.__file ? `${p.__file}, from ${p.source_file}` : p.__file || `${this.base}/sites.geojson`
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

  /** Legend key of a kind, in the colour the map draws it. */
  key(kind, s) {
    const base = rgb(SYSTEMS[s].color);
    const quiet = mix(base, rgb(PALETTE.muted), TRANSIT_QUIET);
    switch (KIND[kind]) {
      case 'roof': return icon('square', this.roofScale ? roofColor(100) : ROOF_PLAIN);
      case 'canopy': return icon('canopy', rgb(PALETTE.energy));
      case 'mast': return icon('mast', base);
      case 'column': return icon('column', base);
      case 'lit': return icon('lit', base);
      case 'dot': return icon('dot', kind === 'substation_today' ? mix(base, rgb(PALETTE.muted), 0.55) : s === 'transit' ? quiet : base);
      case 'crossing': return icon('line', s === 'transit' ? quiet : base);
      case 'trees': return icon('trees', rgb(PALETTE.shade));
      case 'heat': return icon('square', rgb(PALETTE.heat, 150));
      case 'water': return icon('square', mix(rgb(PALETTE.coast), rgb(PALETTE.shade), 0.35));
      default: return icon('square', base);
    }
  },

  legend(state) {
    if (E1) return e1.legend(this, state, { SYSTEMS, SYSTEM_IDS, kindLabel, FIND_CLASSES });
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
      const parts = Object.entries(kinds).map(([k, n]) => `<span style="white-space:nowrap;margin-right:8px">${this.key(k, s)}${n} ${kindLabel(k, n)}</span>`);
      const rules = [];
      if (s === 'energy') {
        if (kinds.rooftop_pv) rules.push(this.roofScale ? "Solar plates sit on the roofs of the city buildings in each rooftop solar block. A roof is brighter the larger the share of the block's cooling demand its panels cover, full orange from 100 %." : 'Solar plates sit on the roofs of the city buildings in each rooftop solar block.');
        if (kinds.ground_pv) rules.push(`Ground solar is drawn as panel rows ${CANOPY_ROW_M} m apart on canopies ${CANOPY_HEIGHT_M} m above the paved yard.`);
        if (kinds.wind_cell) rules.push(`A wind cell is a mast of ${WIND_MAST_M} m, the height its wind figures refer to; the mast is faint where the turbine was checked and not built.`);
        if (kinds.substation_today) rules.push('Substations today in a hazard zone have an amber ring.');
        if (kinds.substation_new) rules.push(`Arcs run from a substation today to the new site that replaces it.${this.sized.substation_new ? ' Column height of a new substation grows with the demand it serves.' : ''}`);
      }
      if (s === 'transit') {
        if (kinds.demand_point) rules.push('A demand point is larger the more plan residents it pools.');
        if (kinds.crossing && this.rankMax.crossing) rules.push('A river crossing is wider and brighter the higher its rank by residents linked per metre in the zone.');
        rules.push('Transit is drawn muted so the plan stays readable; the site under the pointer and the selected site are drawn in full colour.');
      }
      if (s === 'shade') {
        if (kinds.tree_row) rules.push(`One tree is drawn per ${TREE_SPACING_M} m of tree row, ${TREE_HEIGHT_M} m high, from zoom level ${TREE_MIN_ZOOM} on; further out only the row line is drawn.`);
        if (kinds.heat_spot) rules.push('Heat spots are pink today and turn green in the plan.');
      }
      if (s === 'shelters') {
        if (kinds.existing_building) rules.push('The roof of an existing building that serves as a shelter is lit, with a column on top.');
        if (this.sized.existing_building || this.sized.new_shelter) rules.push('Column height grows with the capacity of the shelter.');
        rules.push('A click on a shelter draws its walk limit as a straight-line circle at roof level; the walk distances in its card follow the street network.');
      }
      blocks.push(`<span class="sw" style="background:${sys.color}"></span><b>${sys.label}</b><br>${parts.join(' ')}${rules.length ? `<br>${rules.join(' ')}` : ''}`);
    }
    if (anyOn && this.files.length) blocks.push(`A click on a site opens its figures and receipts. Sites read from ${this.files.join(', ')}.`);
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
