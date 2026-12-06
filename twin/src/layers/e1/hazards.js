// E1 "Area and edge" for the worst cases. layers/hazards.js loads the data, plays the stages and answers
// clicks as before; when E1 is on (core/style.js) it hands the drawing to this file.
//
//   river  three stages (1 in 10, 100, 500 years) as stepped fills that cross-fade, white depth lines,
//          a blue edge. The depth is a colour, not a height.
//   coast  a faint tint, a hatch and an edge, revealed from the sea in the order layers/hazards.js computes
//   fire   a faint tint, a stipple and an edge
//   heat   an outline around the whole city with a faint tint
// Layer ids keep the prefix "hazards-", and the pickable layers keep their ids, so cards open as before.

import { PALETTE, rgb, smooth, clamp01 } from '../../core/style.js';
import { SOURCES } from '../../core/sources.js';
import { CODE, GOLDEN, SPACINGS_M, spacingIndex, timeOfDay, tone, shortCard } from './code.js';
import { blur, contour, chain, paintFlat, paintSteps, hatch, lattice } from './zones.js';

const SCALE_50 = 4; // painted pixels per 50 m cell: about 12 m per pixel
const SCALE_100 = 8;
const T_FREED = [0, 0.42]; // the freed land appears over this part of the step from today to the plan (as in layers/plan.js)
const COAST_FRONT = 0.06; // same lead of the reveal as in layers/hazards.js
const FLAT = { depthWriteEnabled: false };
const flatOffset = ({ layerIndex }) => [0, -layerIndex * 100 - 600];
const CLEAR = [0, 0, 0, 0];
const NO_DEPTH_WRITE = { depthWriteEnabled: false };

// stable accessors: deck.gl keeps the attributes of a layer while its accessors are the same functions
const PATH = (s) => s.path;
const SELF = (d) => d;
const RING = (c) => c.ring;
const RANK = (c) => c.rank;
const POLYGON = (b) => b.polygon;

/** The land the plan frees, as cells of the 100 m grid: plan/freed_land.geojson holds rectangles of cells. */
async function freedMask(g, ctx) {
  const freed = await ctx.optionalJson(SOURCES.freedLand.path, null);
  if (!freed || !freed.features) return null;
  const W = g.width;
  const H = g.height;
  const m = new Float32Array(W * H);
  for (const f of freed.features) {
    if (!f.geometry) continue;
    const polys = f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : [f.geometry.coordinates];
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
      const x0 = Math.max(0, Math.round((w - g.west) / g.dx));
      const x1 = Math.min(W - 1, Math.round((e - g.west) / g.dx) - 1);
      const y0 = Math.max(0, Math.round((g.north - n) / g.dy));
      const y1 = Math.min(H - 1, Math.round((g.north - s) / g.dy) - 1);
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) m[y * W + x] = 1;
    }
  }
  return blur(m, W, H);
}

/** Builds the fills, outlines, hatches and stipples once, from the cells layers/hazards.js prepared. */
export async function prepare(mod, ctx) {
  const g50 = mod.g50;
  const g100 = mod.g100;
  const W = g50.width;
  const H = g50.height;
  const n50 = W * H;

  // river: one stepped fill and its lines per stage
  const steps = CODE.river.steps.map((h) => rgb(h));
  const river = [null];
  for (let st = 1; st <= 3; st++) {
    const m = new Float32Array(n50);
    const d = new Float32Array(n50);
    for (const c of mod.river) {
      if (c.d[st] > 0) {
        m[c.i] = 1;
        d[c.i] = c.d[st];
      }
    }
    const mask = blur(m, W, H);
    const depth = blur(d, W, H);
    river.push({
      mask,
      depth,
      art: paintSteps(g50, SCALE_50, mask, depth, steps, CODE.river.breaks_m),
      edge: chain(contour(mask, g50)),
      depthLines: CODE.river.breaks_m.flatMap((b) => chain(contour(depth, g50, b)))
    });
  }

  // coast: outline and hatch carry the reveal order of the cell they lie in
  const cm = new Float32Array(n50);
  const rankGrid = new Float32Array(n50).fill(NaN);
  for (const c of mod.coast) {
    cm[c.i] = 1;
    rankGrid[c.i] = c.rank;
  }
  const cmask = blur(cm, W, H);
  const around = [0, -1, 1, -W, W, -W - 1, -W + 1, W - 1, W + 1];
  // each piece stays its own short path, so the reveal runs along the outline and the hatch
  const ranked = (segs) => {
    for (const s of segs) {
      s.path = [s.a, s.b];
      const i = g50.index((s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2);
      let r = 1;
      if (i >= 0) {
        for (const o of around) {
          const v = rankGrid[i + o];
          if (v === v && v !== undefined) {
            r = v;
            break;
          }
        }
      }
      s.rank = r;
    }
    return segs;
  };
  const coast = { mask: cmask, rank: rankGrid, edge: ranked(contour(cmask, g50)), hatch: SPACINGS_M.map((sp) => ranked(hatch(g50, cmask, sp))) };

  // wildfire: outline and stipple on the 100 m grid
  const fm = new Float32Array(g100.width * g100.height);
  for (const c of mod.fire) fm[c.i] = 1;
  const fmask = blur(fm, g100.width, g100.height);
  const fire = { mask: fmask, edge: chain(contour(fmask, g100)), dots: SPACINGS_M.map((sp) => lattice(g100, fmask, sp)) };

  // the plan: freed land as one flat area with an edge. It is drawn here, below the worst cases.
  const fmFreed = await freedMask(g100, ctx);
  const freed = fmFreed ? { mask: fmFreed, art: paintFlat(g100, SCALE_100, fmFreed, rgb(CODE.plan.freed)), edge: chain(contour(fmFreed, g100)) } : null;

  mod.e1 = {
    river,
    coast,
    fire,
    freed,
    // colours as fixed arrays, so a prop keeps its identity from frame to frame
    c: {
      river: tone(CODE.river.edge || 'river'),
      depthLine: tone(CODE.river.depthLine.color, CODE.river.depthLine.alpha),
      coastFill: tone('coast', CODE.coast.fill),
      coastLine: tone(CODE.coast.line),
      coastHatch: tone(CODE.coast.line, CODE.coast.hatch.alpha),
      fireFill: tone('fire', CODE.fire.fill),
      fireDot: tone('fire', CODE.fire.dot.alpha),
      fire: tone('fire'),
      heatFill: tone('heat', CODE.heat.fill),
      heat: tone('heat'),
      standing: rgb(PALETTE.waterBody, 235),
      freedEdge: tone('plan', CODE.plan.edge.alpha),
      ghost: tone(CODE.plan.ghost.color, CODE.plan.ghost.alpha),
      casing: tone(GOLDEN.casing, GOLDEN.alpha)
    }
  };
  // hatch and stipple change their set with the zoom: draw again when the user moves the camera
  if (ctx && ctx.onInteraction) ctx.onInteraction(() => ctx.requestRender());
  // ?e1export=1 writes the same geometry as files for other renderers (see twin/e1/README.md)
  if (ctx && ctx.params && ctx.params.get('e1export')) import('./export.js').then((m) => m.run(mod, ctx)).catch((e) => console.error('[twin] e1 export', e));
}

export function layers(mod, state, ctx) {
  if (!mod.e1) return [];
  const { deck } = ctx;
  const E = mod.e1;
  const p = state.progress;
  const river = mod.trackRiver(state, ctx);
  mod.stepSurfaces(state);
  const stage = mod.stage;
  const coast = p.coast || 0;
  const fire = p.fire || 0;
  const heat = p.heat || 0;
  const front = coast * (1 + COAST_FRONT);
  const set = spacingIndex(ctx.view.get().zoom);
  const flat = { parameters: FLAT, getPolygonOffset: flatOffset, shadowEnabled: false };
  // Lines are PathLayers that lie in the ground plane. (A LineLayer and a path that faces the screen are
  // not drawn while a world look casts shadows.) Seen at a slant a line across the view gets thinner,
  // so the widths in e1/code.js are a little above the widths of the study pictures.
  const line = (id, data, color, px, more) =>
    new deck.PathLayer({ id, data, getPath: SELF, getColor: color, getWidth: px, widthUnits: 'pixels', jointRounded: true, capRounded: true, ...flat, ...more });
  const out = [];

  // ---- the plan: freed land, and the outlines of the buildings the plan removes from the zones
  const plan = clamp01(state.plan);
  const freedIn = smooth(clamp01((plan - T_FREED[0]) / (T_FREED[1] - T_FREED[0])));
  if (E.freed) {
    out.push(new deck.BitmapLayer({ id: 'hazards-plan-freed', ...flat, image: E.freed.art.image, bounds: E.freed.art.bounds, visible: freedIn > 0, opacity: CODE.plan.freedFill * freedIn }));
    out.push(line('hazards-plan-freed-edge', E.freed.edge, E.c.freedEdge, CODE.plan.edge.px, { visible: freedIn > 0, opacity: freedIn }));
  }
  const zoned = ctx.shared.city && ctx.shared.city.zoned;
  if (zoned) {
    out.push(new deck.PolygonLayer({ id: 'hazards-plan-ghosts', ...flat, data: zoned, visible: plan > 0.5, getPolygon: POLYGON, filled: false, stroked: true, getLineColor: E.c.ghost, getLineWidth: CODE.plan.ghost.px, lineWidthUnits: 'pixels', opacity: smooth(clamp01((plan - 0.5) * 2)) }));
  }

  // at golden hour heat and wildfire get a dark casing under their lines and dots (GOLDEN in e1/code.js)
  const golden = timeOfDay(ctx) === 'golden';
  const cased = GOLDEN.line_extra_px * 2;

  // ---- heat: the whole city, outlined
  if (mod.boundary) {
    out.push(new deck.GeoJsonLayer({ id: 'hazards-heat', ...flat, data: mod.boundary, visible: heat > 0, filled: true, stroked: false, getFillColor: E.c.heatFill, opacity: heat, material: false, pickable: true }));
    if (golden) out.push(new deck.GeoJsonLayer({ id: 'hazards-heat-casing', ...flat, data: mod.boundary, visible: heat > 0, filled: false, stroked: true, getLineColor: E.c.casing, getLineWidth: CODE.heat.edge_px + cased, lineWidthUnits: 'pixels', opacity: heat }));
    out.push(new deck.GeoJsonLayer({ id: 'hazards-heat-line', ...flat, data: mod.boundary, visible: heat > 0, filled: false, stroked: true, getLineColor: E.c.heat, getLineWidth: CODE.heat.edge_px, lineWidthUnits: 'pixels', opacity: heat }));
  }

  // ---- wildfire: tint, stipple, edge
  out.push(new deck.SolidPolygonLayer({ id: 'hazards-fire', material: false, ...flat, data: mod.fire, visible: fire > 0, getPolygon: RING, getFillColor: E.c.fireFill, opacity: fire, pickable: true }));
  E.fire.dots.forEach((pts, i) => {
    if (golden) out.push(new deck.ScatterplotLayer({ id: `hazards-fire-dots-casing-${i}`, ...flat, data: pts, visible: fire > 0 && i === set, getPosition: SELF, getRadius: CODE.fire.dot.px + GOLDEN.dot_extra_px, radiusUnits: 'pixels', getFillColor: E.c.casing, opacity: fire }));
    out.push(new deck.ScatterplotLayer({ id: `hazards-fire-dots-${i}`, ...flat, data: pts, visible: fire > 0 && i === set, getPosition: SELF, getRadius: CODE.fire.dot.px, radiusUnits: 'pixels', getFillColor: E.c.fireDot, opacity: fire }));
  });
  if (golden) out.push(line('hazards-fire-edge-casing', E.fire.edge, E.c.casing, CODE.fire.edge_px + cased, { visible: fire > 0, opacity: fire }));
  out.push(line('hazards-fire-edge', E.fire.edge, E.c.fire, CODE.fire.edge_px, { visible: fire > 0, opacity: fire }));

  // ---- river: standing water, then the stepped fill of each stage. They lie under the coast hatch,
  // so an area in both zones shows both.
  out.push(new deck.SolidPolygonLayer({ id: 'hazards-standing', material: false, ...flat, data: mod.standing, visible: river > 0, getPolygon: RING, getFillColor: E.c.standing, opacity: smooth(Math.min(1, river / 0.08)), pickable: true }));
  for (let st = 1; st <= 3; st++) {
    const a = mod.surf[st].a;
    const R = E.river[st];
    out.push(new deck.BitmapLayer({ id: `hazards-river-steps-${st}`, ...flat, image: R.art.image, bounds: R.art.bounds, visible: a > 0, opacity: CODE.river.fill * a }));
    out.push(line(`hazards-river-depth-${st}`, R.depthLines, E.c.depthLine, CODE.river.depthLine.px, { visible: a > 0, opacity: a }));
  }

  // ---- coast: tint, hatch and edge follow the reveal order from the sea
  const reveal = { getFilterValue: RANK, filterRange: [-1, front], extensions: [mod.filter] };
  out.push(new deck.SolidPolygonLayer({ id: 'hazards-coast', material: false, ...flat, data: mod.coast, visible: coast > 0, getPolygon: RING, getFillColor: E.c.coastFill, ...reveal, pickable: true }));
  E.coast.hatch.forEach((segs, i) => {
    out.push(line(`hazards-coast-hatch-${i}`, segs, E.c.coastHatch, CODE.coast.hatch.px, { getPath: PATH, visible: coast > 0 && i === set, ...reveal }));
  });
  out.push(line('hazards-coast-edge', E.coast.edge, E.c.coastLine, CODE.coast.edge_px, { getPath: PATH, visible: coast > 0, ...reveal }));

  // ---- river: the edge of each stage on top
  for (let st = 1; st <= 3; st++) {
    const a = mod.surf[st].a;
    out.push(line(`hazards-river-edge-${st}`, E.river[st].edge, E.c.river, CODE.river.edge_px, { visible: a > 0, opacity: a }));
  }
  // the cells themselves, invisible: they take the clicks and give the card its cell (as in layers/hazards.js)
  out.push(new deck.SolidPolygonLayer({
    id: 'hazards-river',
    data: mod.river,
    visible: river > 0 && stage > 0,
    getPolygon: RING,
    extruded: true,
    getElevation: (c) => c.d[stage],
    getFillColor: CLEAR,
    updateTriggers: { getElevation: stage },
    parameters: NO_DEPTH_WRITE,
    shadowEnabled: false,
    material: false,
    pickable: true
  }));
  return out;
}

/** One line per worst case that is switched on. */
export function legend(mod, state, ctx, stages) {
  const sw = (hex) => `<span class="sw" style="background:${hex}"></span>`;
  const [b0, b1] = CODE.river.breaks_m;
  const out = [];
  if (state.on.river) {
    const st = stages[Math.max(1, mod.stage)] || stages[1];
    out.push(`${sw(PALETTE.river)}<b>River flood · ${st.label}</b> Light to dark: water under ${b0} m, ${b0} to ${b1} m, over ${b1} m.`);
  }
  if (state.on.coast) out.push(`${sw(PALETTE.coast)}<b>Coastal flood zone</b> Hatched: the data give a zone and no water depth.`);
  if (state.on.fire) out.push(`${sw(PALETTE.fire)}<b>Wildfire zone</b> Stippled.`);
  if (state.on.heat) out.push(`${sw(PALETTE.heat)}<b>Extreme heat</b> The whole city, outlined.`);
  return out.join('</div><div class="legend-block">');
}

const CARD_LABELS = {
  'River flood: water depth, 1 in 500 years (50 m cell)': 'Water depth, 1 in 500 years',
  'Water depth, 1 in 100 years (100 m cell)': 'Water depth, 1 in 100 years',
  'Water depth, 1 in 10 years (100 m cell)': 'Water depth, 1 in 10 years',
  'Share of the cell in the river flood zone': 'Share in the river flood zone',
  'Standing water: depth in the 1-in-500 raster': 'Standing water, depth',
  'Coastal flood: share of the cell in the zone': 'Share in the coastal flood zone',
  'Elevation of the cell': 'Elevation',
  'Wildfire: share of the 100 m cell in the zone': 'Share in the wildfire zone',
  'Largest wildfire class in the cell': 'Wildfire class',
  'Residents in the 100 m cell today': 'Residents in the cell today',
  'Hot days per year, lowest cell': 'Hot days per year, lowest',
  'Hot days per year, highest cell': 'Hot days per year, highest'
};
const CARD_NOTES = [
  ['The raster gives a depth here but no zone share. The twin draws this as standing water, not as flood.', 'Depth without a zone share: drawn as standing water, not as flood.'],
  ['Coastal flood: the toolkit gives a zone, no water depth, and models no defences.', 'Coastal flood: a zone only, no water depth, no defences modelled.']
];

/** The card of a clicked cell, with short labels. A river card names the depth classes, which are a display assumption. */
export function card(c) {
  const out = shortCard(c, CARD_LABELS, CARD_NOTES);
  if (out && (out.rows || []).some((r) => String(r.label).startsWith('Water depth'))) {
    const [b0, b1] = CODE.river.breaks_m;
    out.note = `${out.note ? `${out.note} ` : ''}The colour steps at ${b0} m and ${b1} m are a display assumption.`;
  }
  return out;
}
