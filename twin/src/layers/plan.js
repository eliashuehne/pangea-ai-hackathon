// Package 5: the plan (housing districts, freed land, the move from today to the plan).
// This is the walking skeleton: both files as flat areas, a click opens numbers and receipt.
// Contract: twin/README.md. Layer ids must start with "plan-".

import { PALETTE, rgb } from '../core/style.js';
import { SOURCES } from '../core/sources.js';

export default {
  id: 'plan',

  async load(ctx) {
    this.districts = await ctx.optionalJson(SOURCES.districts.path, null);
    this.freed = await ctx.optionalJson(SOURCES.freedLand.path, null);
  },

  layers(state, ctx) {
    const { deck } = ctx;
    if (state.plan <= 0) return [];
    return [
      this.freed &&
        new deck.GeoJsonLayer({
          id: 'plan-freed',
          data: this.freed,
          filled: true,
          stroked: false,
          getFillColor: rgb(PALETTE.freed, 150),
          opacity: state.plan,
          pickable: true
        }),
      this.districts &&
        new deck.GeoJsonLayer({
          id: 'plan-districts',
          data: this.districts,
          filled: true,
          stroked: true,
          getFillColor: rgb(PALETTE.plan, 60),
          getLineColor: rgb(PALETTE.plan, 230),
          lineWidthMinPixels: 1,
          opacity: state.plan,
          pickable: true
        })
    ];
  },

  onClick(info) {
    const f = info.object;
    if (!f || !f.properties) return null;
    const p = f.properties;
    if (info.layer.id === 'plan-districts') {
      // receipt is the read_sites call_id; null until the district is checked
      const receipt = p.receipt ?? null;
      const status = p.verified ? undefined : 'not verified yet';
      return {
        kicker: 'Plan · housing district',
        title: p.id,
        rows: [
          { label: 'Residents in the plan', value: p.residents, unit: 'residents', receipt, status },
          { label: 'Residents here today', value: p.residents_today, unit: 'residents', receipt, status },
          { label: 'Residents moving in', value: p.residents_moved_in, unit: 'residents', receipt, status },
          { label: 'Built footprint', value: p.built_m2, unit: 'm²', receipt, status },
          { label: 'Density in the plan', value: p.density_per_ha, unit: 'residents per ha', receipt, status }
        ],
        note: 'Housing lies outside every counted hazard zone. Numbers are declared by the plan and checked with read_sites.',
        source: SOURCES.districts.path
      };
    }
    if (info.layer.id === 'plan-freed') {
      return {
        kicker: 'Plan · freed land',
        title: p.new_use || p.id,
        rows: [
          { label: 'Hazards on this land', value: (p.hazards || []).join(', ') },
          { label: 'Residents before', value: p.residents_before, unit: 'residents', receipt: null },
          { label: 'Residents in the plan', value: p.residents, unit: 'residents', receipt: null },
          { label: 'Built footprint before', value: p.built_m2_before, unit: 'm²', receipt: null },
          { label: 'Area', value: p.area_m2, unit: 'm²', receipt: null }
        ],
        source: SOURCES.freedLand.path
      };
    }
    return null;
  }
};
