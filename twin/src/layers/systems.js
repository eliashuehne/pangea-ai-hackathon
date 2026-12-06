// Package 7: the city systems (power, transit, shade, shelters) as clickable projects.
// This is the walking skeleton for the sites contract in systems/README.md.
// It reads systems/sites.geojson (the merged file from scripts/systems/build_sites.py). While that
// file is missing it reads the per-system files that exist. Without any file it draws nothing.
// Contract: twin/README.md. Layer ids must start with "systems-".
//
// Feature properties used: id, system, kind, receipt, verified, call_ids, and every measure with
// the unit in its name (max_depth_m, capacity_people, peak_mw, ...). Optional: name or title (short
// label), why (one sentence on why the site is where it is), numbers (ids in data/numbers.json, as a
// list or as {measure: id}; a list is matched to a measure by the last segment of the id).
//
// ?systems=<folder> reads the files from another folder (for test data).

import { PALETTE, rgb } from '../core/style.js';

const SYSTEMS = {
  energy: { label: 'Power', color: PALETTE.energy },
  transit: { label: 'Transit', color: PALETTE.transit },
  shade: { label: 'Shade', color: PALETTE.shade },
  shelters: { label: 'Shelters', color: PALETTE.shelters }
};
const PER_SYSTEM_FILES = {
  'energy.geojson': 'energy',
  'demand_points.geojson': 'transit',
  'crossings.geojson': 'transit',
  'shade.geojson': 'shade',
  'shelters.geojson': 'shelters'
};
const POINT_RADIUS_M = 45; // display size of a point site
const LINE_WIDTH_M = 10; // display width of a line site
const AREA_ALPHA = 60; // fill of an area site, out of 255: faint, so that many sites do not cover the city
const SKIP = new Set(['id', 'system', 'kind', 'name', 'title', 'spot', 'why', 'text', 'receipt', 'verified', 'call_ids', 'numbers', 'note']);
// unit suffixes of measure names, longest first
const UNITS = [['_per_ha', 'per ha'], ['_km2', 'km²'], ['_m2', 'm²'], ['_gwh', 'GWh'], ['_mwh', 'MWh'], ['_kwh', 'kWh'], ['_mw', 'MW'], ['_kw', 'kW'], ['_km', 'km'], ['_ha', 'ha'], ['_pct', '%'], ['_people', 'people'], ['_m', 'm']];

function words(s) {
  const t = String(s || '').replace(/_/g, ' ').trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

function measure(key) {
  for (const [suffix, unit] of UNITS) if (key.endsWith(suffix)) return { label: words(key.slice(0, -suffix.length)), unit };
  return { label: words(key), unit: key === 'residents' ? 'residents' : '' };
}

function flatten(feature, out) {
  const g = feature.geometry;
  if (!g) return;
  const p = feature.properties || {};
  const site = { p, type: g.type };
  if (g.type === 'Point') out.points.push({ ...site, position: g.coordinates });
  else if (g.type === 'MultiPoint') for (const c of g.coordinates) out.points.push({ ...site, position: c });
  else if (g.type === 'LineString') out.lines.push({ ...site, path: g.coordinates });
  else if (g.type === 'MultiLineString') for (const c of g.coordinates) out.lines.push({ ...site, path: c });
  else if (g.type === 'Polygon') out.areas.push({ ...site, polygon: g.coordinates });
  else if (g.type === 'MultiPolygon') for (const c of g.coordinates) out.areas.push({ ...site, polygon: c });
}

export default {
  id: 'systems',

  // group 'layer': the key 0 (all worst cases) leaves this switch alone.
  controls: [
    { id: 'systems', key: '6', label: 'City systems', note: 'power, transit, shade, shelters', color: PALETTE.shade, duration_s: 2, fade_s: 1, group: 'layer' }
  ],

  async load(ctx) {
    const base = (ctx.params.get('systems') || 'systems').replace(/\/$/, '');
    this.base = base;
    let features = [];
    this.files = [];
    const merged = await ctx.optionalJson(`${base}/sites.geojson`, null);
    if (merged && merged.features) {
      features = merged.features;
      this.files.push(`${base}/sites.geojson`);
    } else {
      for (const [file, system] of Object.entries(PER_SYSTEM_FILES)) {
        const fc = await ctx.optionalJson(`${base}/${file}`, null);
        if (!fc || !fc.features) continue;
        this.files.push(`${base}/${file}`);
        for (const f of fc.features) {
          f.properties = { system, ...(f.properties || {}) };
          f.properties.__file = `${base}/${file}`;
          features.push(f);
        }
      }
    }
    this.sites = { points: [], lines: [], areas: [] };
    this.count = {};
    for (const f of features) {
      const system = (f.properties && f.properties.system) || 'other';
      this.count[system] = (this.count[system] || 0) + 1;
      flatten(f, this.sites);
    }
    this.empty = features.length === 0;
  },

  layers(state, ctx) {
    if (this.empty) return [];
    const q = state.progress.systems ?? 0;
    if (q <= 0) return [];
    const { deck } = ctx;
    const colour = (d, a) => rgb((SYSTEMS[d.p.system] || {}).color || PALETTE.text, a);
    return [
      new deck.SolidPolygonLayer({
        id: 'systems-areas',
        data: this.sites.areas,
        getPolygon: (d) => d.polygon,
        getFillColor: (d) => colour(d, AREA_ALPHA),
        opacity: q,
        pickable: true
      }),
      new deck.PathLayer({
        id: 'systems-lines',
        data: this.sites.lines,
        getPath: (d) => d.path,
        getColor: (d) => colour(d, 235),
        getWidth: LINE_WIDTH_M,
        widthUnits: 'meters',
        widthMinPixels: 2,
        capRounded: true,
        jointRounded: true,
        opacity: q,
        pickable: true
      }),
      new deck.ScatterplotLayer({
        id: 'systems-points',
        data: this.sites.points,
        getPosition: (d) => d.position,
        getFillColor: (d) => colour(d, 235),
        getLineColor: [255, 255, 255, 220],
        getRadius: POINT_RADIUS_M,
        radiusUnits: 'meters',
        radiusMinPixels: 2.5,
        stroked: true,
        getLineWidth: 4,
        lineWidthUnits: 'meters',
        lineWidthMinPixels: 0.5,
        opacity: q,
        pickable: true
      })
    ];
  },

  onClick(info, ctx) {
    const d = info.object;
    if (!d || !d.p) return null;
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
      else rows.push({ label: m.label, value: String(value) });
    }
    return {
      kicker: `City system · ${system.label}`,
      title: p.name || p.title || `${words(p.kind)} ${p.id || ''}`.trim(),
      rows,
      note: p.why || p.text || p.note || '',
      source: p.__file || `${this.base}/sites.geojson`
    };
  },

  legend(state) {
    if (!state.on.systems) return '';
    if (this.empty) return '<b>City systems</b> No file in systems/ is in this checkout yet.';
    const parts = Object.entries(this.count).map(([s, n]) => {
      const sys = SYSTEMS[s] || { label: words(s), color: PALETTE.text };
      return `<span class="sw" style="background:${sys.color}"></span>${sys.label}: ${n} sites`;
    });
    return `<b>City systems</b> A click on a site shows its figures and the receipt. ${parts.join(' ')}<br>Read from ${this.files.join(', ')}.`;
  }
};
