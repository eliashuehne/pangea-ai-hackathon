// Package 2: the city today (buildings, streets, boundary, water, ground).
// This is the walking skeleton: boundary and buildings with a first height rule.
// Contract: twin/README.md. Layer ids must start with "city-".

import { PALETTE, rgb, MATERIAL } from '../core/style.js';

const FLOOR_M = 3; // display assumption: storey height when only num_floors is known
const DEFAULT_M = 9; // display assumption: height when nothing is known

function heightOf(f) {
  const p = f.properties || {};
  if (p.height_m > 0) return p.height_m;
  if (p.num_floors > 0) return p.num_floors * FLOOR_M;
  return DEFAULT_M;
}

export default {
  id: 'city',

  async load(ctx) {
    const rec = await ctx.calllog.get(ctx.city.find_place_call_id);
    const cand = rec && rec.response && rec.response.payload && (rec.response.payload.candidates || []).find((c) => c.ref === ctx.city.boundary_ref);
    this.boundary = cand && cand.preview ? { type: 'Feature', properties: {}, geometry: cand.preview } : null;
    this.buildings = await ctx.json(ctx.sources.buildings.path);
  },

  layers(state, ctx) {
    const { deck } = ctx;
    return [
      this.boundary &&
        new deck.GeoJsonLayer({
          id: 'city-boundary',
          data: this.boundary,
          filled: true,
          stroked: true,
          getFillColor: rgb(PALETTE.ground),
          getLineColor: rgb(PALETTE.boundary),
          lineWidthMinPixels: 1.5
        }),
      new deck.GeoJsonLayer({
        id: 'city-buildings',
        data: this.buildings,
        filled: true,
        stroked: false,
        extruded: true,
        getElevation: heightOf,
        getFillColor: rgb(PALETTE.building),
        material: MATERIAL
      })
    ];
  },

  legend() {
    return `<b>Buildings</b> Overture footprints. Height: height_m, else storeys × ${FLOOR_M} m, else ${DEFAULT_M} m (display assumption).`;
  }
};
