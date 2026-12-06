// E1 "Area and edge" for the plan, the living network and the grown network. These modules keep their
// data, their playback and their cards. When E1 is on they pass the layers they built through one of the
// functions below, which drops what E1 does not show and recolours the rest.
//
// The freed land itself is drawn by e1/hazards.js, below the worst cases, because the modules draw in a
// fixed order and the plan comes after the worst cases.

import { rgb, mix, clamp01, smooth } from '../../core/style.js';
import { SOURCES } from '../../core/sources.js';
import { CODE, tone } from './code.js';

const PICK_ONLY = [0, 0, 0, 1]; // drawn with one step of alpha: invisible, still takes clicks
const WHITE = tone(CODE.network.casing.color, CODE.network.casing.alpha);
const CROSSING = tone(CODE.network.crossing);
const ROOF_LIFT_M = 0.3; // roof plate above the roof, below the solar plates of layers/systems.js
const ramp = (p, a, b) => smooth(clamp01((p - a) / (b - a)));
const ROOF_POLYGON = (d) => d.polygon;
const ROOF_COLOR = (d) => d.color;

/** Residents moving in per building, from the districts and the 100 m grid of the plan module. */
async function prepareRoofs(mod, ctx) {
  const grid = mod.grid;
  const districts = await ctx.optionalJson(SOURCES.districts.path, null);
  await ctx.ready('city').catch(() => null);
  const city = ctx.shared.city;
  if (!grid || !districts || !city) return;
  const W = grid.width;
  const H = grid.height;
  const intake = new Float32Array(W * H);
  let max = 0;
  for (const f of districts.features || []) {
    const moved = Number(f.properties && f.properties.residents_moved_in) || 0;
    if (!(moved > 0) || !f.geometry) continue;
    const polys = f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : [f.geometry.coordinates];
    const cells = [];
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
      const x0 = Math.max(0, Math.round((w - grid.west) / grid.dx));
      const x1 = Math.min(W - 1, Math.round((e - grid.west) / grid.dx) - 1);
      const y0 = Math.max(0, Math.round((grid.north - n) / grid.dy));
      const y1 = Math.min(H - 1, Math.round((grid.north - s) / grid.dy) - 1);
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) cells.push(y * W + x);
    }
    for (const c of cells) intake[c] = moved / cells.length;
    max = Math.max(max, moved / cells.length);
  }
  const lo = rgb(CODE.plan.roof[0]);
  const hi = rgb(CODE.plan.roof[1]);
  mod.e1.roofs = city.receiving
    .filter((b) => b.cell >= 0 && intake[b.cell] > 0)
    .map((b) => ({
      polygon: [b.polygon[0].map(([x, y]) => [x, y, b.h + ROOF_LIFT_M])],
      color: mix(lo, hi, Math.sqrt(intake[b.cell] / (max || 1))).slice(0, 3)
    }));
  ctx.requestRender();
}

/**
 * The plan in E1: the buildings that take residents in get a green roof, darker with more residents;
 * the largest moves stay as arcs. Planting, intake stems and the wash over the districts are left out;
 * districts and freed land stay as invisible layers, so a click still opens their card.
 */
export function plan(mod, state, ctx, layers) {
  if (!mod.e1) {
    mod.e1 = { roofs: null };
    prepareRoofs(mod, ctx).catch((e) => console.error('[twin] e1 plan roofs', e));
  }
  const out = [];
  for (const l of layers) {
    if (!l) continue;
    const id = l.id;
    if (id === 'plan-freed' || id === 'plan-districts') out.push(l.clone({ getFillColor: PICK_ONLY, opacity: 1, shadowEnabled: false, updateTriggers: { getFillColor: 'e1' } }));
    else if (id.startsWith('plan-plants') || id.startsWith('plan-intake') || id === 'plan-flow-minor' || id === 'plan-district-outlines') continue;
    else out.push(l);
  }
  const show = ramp(state.plan, 0.3, 0.8);
  if (mod.e1.roofs && show > 0) {
    out.push(new ctx.deck.SolidPolygonLayer({
      id: 'plan-roofs',
      data: mod.e1.roofs,
      extruded: false, // a flat plate takes no light, so the colour is the same in every look
      getPolygon: ROOF_POLYGON,
      getFillColor: ROOF_COLOR,
      opacity: show,
      shadowEnabled: false
    }));
  }
  return out;
}

const cased = (l, id, extra, minPx) => {
  const width = l.props.getWidth;
  return l.clone({
    id,
    getColor: WHITE,
    getWidth: typeof width === 'function' ? (d) => width(d) + extra : width + extra,
    widthMinPixels: minPx,
    pickable: false,
    updateTriggers: { ...(l.props.updateTriggers || {}), getColor: 'e1' }
  });
};

/** The living network in E1: a line in the network hue with a white casing, no glow; crossings darker and wider. */
export function network(layers) {
  const out = [];
  for (const l of layers) {
    if (!l) continue;
    const id = l.id;
    if (id === 'network-glow') continue;
    if (id === 'network-edges') out.push(cased(l, 'network-casing', CODE.network.casing.extra_m, CODE.network.casing.min_px));
    if (id === 'network-tip') {
      out.push(l.clone({ getColor: CROSSING, updateTriggers: { getColor: 'e1' } }));
      continue;
    }
    if (id === 'network-crossings') {
      out.push(cased(l, 'network-crossings-casing', CODE.network.crossingCasing_m, 6));
      out.push(l.clone({ getColor: CROSSING, updateTriggers: { ...(l.props.updateTriggers || {}), getColor: 'e1' } }));
      continue;
    }
    out.push(l);
  }
  return out;
}

/** The grown network in E1: its crossings take the crossing colour with a white casing. */
export function growth(layers) {
  const out = [];
  for (const l of layers) {
    if (!l) continue;
    if (l.id === 'growth-crossings') {
      out.push(cased(l, 'growth-crossings-casing', CODE.network.crossingCasing_m, 5));
      out.push(l.clone({ getColor: CROSSING, updateTriggers: { getColor: 'e1' } }));
      continue;
    }
    out.push(l);
  }
  return out;
}
