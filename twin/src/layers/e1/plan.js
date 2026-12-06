// E1 "Area and edge" for the plan. layers/plan.js keeps its data, its playback and its cards. When E1 is
// on it passes the layers it built through plan() below, which drops what E1 does not show and adds the
// green roofs.
//
// The freed land itself is drawn by e1/hazards.js, below the worst cases, because the modules draw in a
// fixed order and the plan comes after the worst cases.

import { PALETTE, rgb, mix, clamp01, smooth } from '../../core/style.js';
import { SOURCES } from '../../core/sources.js';
import { CODE, shortCard, sentences } from './code.js';

const PICK_ONLY = [0, 0, 0, 1]; // drawn with one step of alpha: invisible, still takes clicks
const ROOF_LIFT_M = 0.3; // roof plate above the roof, below the solar plates of layers/systems.js
const ramp = (p, a, b) => smooth(clamp01((p - a) / (b - a)));
const QUIET_UNDER = ['network', 'growth', 'power', 'transit', 'shade', 'shelters']; // switches of the network and the city systems
const QUIET_SHARE = 0.8; // share of their colour the green roofs give up while one of them is on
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
  // The green roofs step back while the network or a city system is shown, so those read first.
  const busy = Math.max(0, ...QUIET_UNDER.map((id) => clamp01((state.progress && state.progress[id]) || 0)));
  const show = ramp(state.plan, 0.3, 0.8) * (1 - QUIET_SHARE * busy);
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

const sw = (hex) => `<span class="sw" style="background:${hex}"></span>`;

/** One line per thing the plan shows. The figures stay behind the button "Plan figures and receipts". */
export function legend(mod) {
  const out = [
    `${sw(CODE.plan.freed)}<b>Freed land</b> One area with a green edge. Grey outlines mark the buildings the plan removes.`,
    `${sw(CODE.plan.roof[1])}<b>Green roofs</b> Buildings that take residents in, darker with more residents.`
  ];
  if (mod.flows && mod.flows.length) out.push(`${sw(PALETTE.plan)}<b>Arcs</b> The largest moves, from the freed land to their district.`);
  if (mod.missing && mod.missing.length) out.push(`<span style="color:${PALETTE.warn}">The twin could not load these plan files: ${mod.missing.join(', ')}.</span>`);
  return out.join('</div><div class="legend-block">');
}

// ---- cards on click, in the brevity of the legends (see shortCard in code.js)

// A housing district. The surface builds its sentence and its comparison of today and plan from the
// rows "Residents in the plan", "Residents here today" and "Residents moving in" (core/surface/detail.js):
// those three keep their words.
const DISTRICT_LABELS = {
  'Check with read_sites': 'Check',
  'Area read by read_sites': 'Area, read_sites',
  'Density on that area': 'Density, read_sites',
  'Data gaps in the check': 'Data gaps',
  'Area of the grid cells': 'Area, 100 m cells',
  'Density on the grid cells': 'Density, 100 m cells'
};
const DISTRICT_FIRST = ['Residents here today', 'Residents moving in', 'Residents in the plan', 'Check', 'Built footprint, unchanged'];
const PLACED = 'Outside every counted hazard zone, on land built today.';
function districtNote(note) {
  if (note.includes('read_sites has read this district back')) return `${PLACED} read_sites confirms it: inside the city, no residents and no built surface in a zone it models here.`;
  if (note.includes('A read_sites call for this district is logged')) return `${PLACED} A read_sites call is logged, but the plan file does not mark the district as verified.`;
  if (note.includes('with read_sites is pending')) return `${PLACED} Not checked with read_sites yet.`;
  return note;
}
const districtKicker = (k) => k.replace(' · checked with read_sites', '').replace(' · declared, not verified', ' · not verified yet');

// Freed land. E1 draws no planting, so the sentence about the planting on the map goes.
const freedLabel = (l) =>
  ({ 'Land cover the use aims for': 'Target land cover', 'Counted zones on this land': 'Zones on this land' })[l] ||
  (l.startsWith('Sources named in ') ? 'Sources' : undefined);
const FREED_FIRST = ['New use', 'Zones on this land', 'Residents today', 'Residents in the plan', 'Area'];
function freedNote(note) {
  const m = /^(?:Reason given in [^:]+: (.*?)\s*)?In the plan, the residents of this land move to housing districts/.exec(note);
  if (!m) return note;
  return [m[1] ? sentences(m[1])[0] : '', 'Its residents move to housing districts.'].filter(Boolean).join(' ');
}

// A move: the arc between the two blocks is drawn by the twin, a display choice the card keeps.
function moveNote(note) {
  const m = /^A block is (\d+) × \d+ cells of the 100 m grid\. (\S+) names only the two blocks\./.exec(note);
  return m ? `${m[2]} names two blocks of ${m[1]} × ${m[1]} cells. The arc runs from a piece of freed land in the first to a piece of the district in the second.` : note;
}

// The key figures behind the button "Plan figures and receipts". The card is titled as the plan's, and the
// one row of today says so, so "with the plan" can go from the other rows.
const FIGURE_LABELS = (l) =>
  ({ 'Green area gained with the plan': 'Green area gained', 'Green area with the plan': 'Green area in the plan' })[l] ||
  (l.endsWith(' with the plan') ? l.slice(0, -' with the plan'.length) : undefined);
function figuresNote(note) {
  const m = /A row marked "([^"]+)" is declared by the plan in (\S+) and has no verified entry/.exec(note);
  return m ? `A row marked "${m[1]}" is declared in ${m[2]}.` : note;
}

/** A card of the plan module in E1: shorter labels and notes, the telling rows first. */
export function card(c) {
  const k = (c && c.kicker) || '';
  if (k.startsWith('Plan · housing district')) return shortCard(c, DISTRICT_LABELS, districtNote, { first: DISTRICT_FIRST, kicker: districtKicker });
  if (k.startsWith('Plan · freed land')) return shortCard(c, freedLabel, freedNote, { first: FREED_FIRST });
  if (k.startsWith('Plan · move')) return shortCard(c, {}, moveNote);
  if (k.startsWith('Plan · key figures')) return shortCard(c, FIGURE_LABELS, figuresNote);
  return c;
}
