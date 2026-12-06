// Package 3: the worst cases (river flood with depth, coastal flood, wildfire zone, heat).
// This is the walking skeleton: cells of the 100 m grid, water at its modelled depth.
// Contract: twin/README.md. Layer ids must start with "hazards-".

import { PALETTE, rgb, mix, MATERIAL } from '../core/style.js';
import { SOURCES } from '../core/sources.js';

const DEPTH_SCALE = 1; // vertical exaggeration of water depth; 1 = true scale. Say so in the legend if you change it.

export default {
  id: 'hazards',

  // duration_s: how long the worst case takes to play from 0 to 1.
  controls: [
    { id: 'river', key: '1', label: 'River flood', note: '1 in 500 years', color: PALETTE.river, duration_s: 10 },
    { id: 'coast', key: '2', label: 'Coastal flood', note: '1 in 1000 years on the sea level of 2100', color: PALETTE.coast, duration_s: 6 },
    { id: 'fire', key: '3', label: 'Wildfire zone', note: 'wildland-urban interface or burned since 2017', color: PALETTE.fire, duration_s: 5 },
    { id: 'heat', key: '4', label: 'Extreme heat', note: 'city-wide, 2041 to 2060', color: PALETTE.heat, duration_s: 4 }
  ],

  async load(ctx) {
    const g = await ctx.grid(SOURCES.grid100.path);
    this.grid = g;
    const depth = g.band('flood_river');
    const coast = g.band('flood_coast');
    const fire = g.band('wildfire:in_zone');
    this.river = g.cells('flood_river').map((i) => ({ i, ring: g.rect(i), depth: depth[i] }));
    this.coast = g.cells('flood_coast').map((i) => ({ i, ring: g.rect(i), share: coast[i] }));
    this.fire = g.cells('wildfire:in_zone').map((i) => ({ i, ring: g.rect(i), share: fire[i] }));
    this.maxDepth = this.river.reduce((m, c) => Math.max(m, c.depth), 0);
    const rec = await ctx.calllog.get(ctx.city.find_place_call_id);
    const cand = rec && rec.response && rec.response.payload && (rec.response.payload.candidates || []).find((c) => c.ref === ctx.city.boundary_ref);
    this.boundary = cand && cand.preview ? { type: 'Feature', properties: {}, geometry: cand.preview } : null;
  },

  layers(state, ctx) {
    const { deck } = ctx;
    const p = state.progress;
    const shallow = rgb(PALETTE.river);
    const deep = rgb(PALETTE.riverDeep);
    const maxDepth = this.maxDepth || 1;
    return [
      p.heat > 0 && this.boundary &&
        new deck.GeoJsonLayer({
          id: 'hazards-heat',
          data: this.boundary,
          filled: true,
          stroked: false,
          getFillColor: rgb(PALETTE.heat),
          opacity: 0.16 * p.heat
        }),
      p.coast > 0 &&
        new deck.SolidPolygonLayer({
          id: 'hazards-coast',
          data: this.coast,
          getPolygon: (c) => c.ring,
          getFillColor: (c) => rgb(PALETTE.coast, 60 + 150 * c.share),
          opacity: p.coast,
          pickable: true
        }),
      p.fire > 0 &&
        new deck.SolidPolygonLayer({
          id: 'hazards-fire',
          data: this.fire,
          getPolygon: (c) => c.ring,
          getFillColor: (c) => rgb(PALETTE.fire, 60 + 150 * c.share),
          opacity: p.fire,
          pickable: true
        }),
      p.river > 0 &&
        new deck.SolidPolygonLayer({
          id: 'hazards-river',
          data: this.river,
          getPolygon: (c) => c.ring,
          extruded: true,
          getElevation: (c) => c.depth,
          elevationScale: DEPTH_SCALE * p.river,
          getFillColor: (c) => mix(shallow, deep, Math.min(1, c.depth / maxDepth)),
          opacity: 0.78,
          material: MATERIAL,
          pickable: true
        })
    ];
  },

  onClick(info, ctx) {
    const c = info.object;
    if (!c || !this.grid) return null;
    const g = this.grid;
    const receipt = SOURCES.grid100.call_id;
    const pop = g.band('population')[c.i];
    const [lon, lat] = g.center(c.i);
    const rows = [];
    if (info.layer.id === 'hazards-river') rows.push({ label: 'Water depth, 1-in-500-year river flood', value: c.depth, unit: 'm', receipt });
    if (info.layer.id === 'hazards-coast') rows.push({ label: 'Share of the cell in the coastal flood zone', value: c.share, receipt });
    if (info.layer.id === 'hazards-fire') rows.push({ label: 'Share of the cell in the wildfire zone', value: c.share, receipt });
    rows.push({ label: 'Residents in this cell today', value: Math.round(pop), unit: 'residents', receipt });
    return {
      kicker: 'Worst case · 100 m cell',
      title: `${lat.toFixed(4)}° N, ${Math.abs(lon).toFixed(4)}° W`,
      rows,
      source: SOURCES.grid100.path
    };
  },

  legend(state) {
    const out = [];
    if (state.on.river) out.push(`<span class="sw" style="background:${PALETTE.river}"></span><b>River flood</b> depth from band flood_river, drawn at ${DEPTH_SCALE === 1 ? 'true scale' : DEPTH_SCALE + '× height'}.`);
    if (state.on.coast) out.push(`<span class="sw" style="background:${PALETTE.coast}"></span><b>Coastal flood</b> zone only. The toolkit gives no depth and models no defences.`);
    if (state.on.fire) out.push(`<span class="sw" style="background:${PALETTE.fire}"></span><b>Wildfire</b> zone share per 100 m cell.`);
    if (state.on.heat) out.push(`<span class="sw" style="background:${PALETTE.heat}"></span><b>Heat</b> applies to the whole city, in cells of about 28 km.`);
    return out.join('<br>');
  }
};
