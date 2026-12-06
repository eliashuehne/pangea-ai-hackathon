// E1 "Area and edge" for the city systems. layers/systems.js keeps its data, its forms and its cards.
// When E1 is on it passes the layers it built through systems() below.

import { tone } from './code.js';

// ---- city systems. They add no hue (core/style.js): power is a neutral slate, what the plan plants or
// builds is the plan green, transit is the network. layers/systems.js keeps its forms; E1 changes two:
// solar on a roof is a panel field with the usable share of the footprint, not a plate over the whole
// roof (a plate on nearly every roof turned the city grey), and the rows of solar canopies are paths.
const USABLE_SHARE_ID = 'valencia.energy.rooftop.usable_share';
const PANEL = tone('energy', 0.94);
const panels = new WeakMap();
const panelOf = (d, k) => {
  let p = panels.get(d);
  if (!p) {
    const ring = d.polygon[0];
    let cx = 0;
    let cy = 0;
    for (const pt of ring) {
      cx += pt[0];
      cy += pt[1];
    }
    cx /= ring.length;
    cy /= ring.length;
    p = [ring.map((pt) => [cx + (pt[0] - cx) * k, cy + (pt[1] - cy) * k, pt[2] || 0])];
    panels.set(d, p);
  }
  return p;
};
const ROW = (d) => [d.from, d.to];

export function systems(mod, state, ctx, layers) {
  const share = ctx.numbers.verified ? ctx.numbers.verified(USABLE_SHARE_ID) : null;
  const k = Math.sqrt(share && share.value > 0 && share.value <= 1 ? share.value : 0.3);
  const out = [];
  for (const l of layers) {
    if (!l) continue;
    const id = l.id;
    if (id.endsWith('-roof-edge')) continue;
    if (id.endsWith('-roof')) {
      out.push(l.clone({ getPolygon: (d) => panelOf(d, k), getFillColor: PANEL, shadowEnabled: false, updateTriggers: { getPolygon: 'e1', getFillColor: 'e1' } }));
      continue;
    }
    if (id.endsWith('-canopy')) {
      // a LineLayer is not drawn while a world look casts shadows
      const p = l.props;
      out.push(new ctx.deck.PathLayer({ id, data: p.data, getPath: ROW, getColor: p.getColor, getWidth: p.getWidth, widthUnits: 'meters', widthMinPixels: 1, opacity: p.opacity, pickable: true, shadowEnabled: false }));
      continue;
    }
    out.push(l);
  }
  return out;
}

const sw = (hex) => `<span class="sw" style="background:${hex}"></span>`;

/**
 * One line per city system that is switched on: its kinds with their icon and count. `parts` are the
 * tables of layers/systems.js (SYSTEMS, SYSTEM_IDS, kindLabel, FIND_CLASSES).
 */
export function legend(mod, state, parts) {
  const { SYSTEMS, SYSTEM_IDS, kindLabel, FIND_CLASSES } = parts;
  const out = [];
  const anyOn = SYSTEM_IDS.some((s) => state.on[SYSTEMS[s].control]);
  if (anyOn && !mod.files.length) out.push('<b>City systems</b> No file in systems/ is in this checkout yet.');
  for (const s of SYSTEM_IDS) {
    if (!state.on[SYSTEMS[s].control]) continue;
    const sys = SYSTEMS[s];
    const kinds = (mod.kinds && mod.kinds[s]) || {};
    const items = Object.entries(kinds).map(([k, n]) => `<span style="white-space:nowrap;margin-right:8px">${mod.key(k, s)}${n} ${kindLabel(k, n)}</span>`);
    out.push(`${sw(sys.color)}<b>${sys.label}</b> ${items.length ? items.join(' ') : `No ${sys.label.toLowerCase()} file in ${mod.base}/ yet.`}`);
  }
  if (state.on.finds) {
    if (!mod.findCount) out.push(`<b>Satellite finds</b> ${mod.findFile} is not in this checkout.`);
    else out.push(`<b>Satellite finds</b> ${mod.juryCount} for the jury and ${mod.findCount - mod.juryCount} reserves, each inside a hazard zone. ${Object.values(FIND_CLASSES).map((c) => `${sw(c.color)}${c.label}`).join(' ')}`);
  }
  return out.join('<br>');
}
