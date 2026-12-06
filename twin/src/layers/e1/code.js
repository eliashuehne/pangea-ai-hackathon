// E1 "Area and edge": the layer language Johannes chose on 5 December 2026 (design study twin/study/layers).
// Calm flat areas with a clear edge, one hue per subject, and the form says what the data holds:
//   steps    a depth is known (river flood)
//   hatch    a zone without depth (coastal flood)
//   stipple  the wildfire zone
//   outline around the whole city: heat
// The hues live in core/style.js (block "E1"), so the panel, the building tints of layers/city.js and
// these files show the same colours. This file holds the forms: opacities, line widths, class limits.
//
// The six hues were checked with a palette validator on a light surface: every pair stays apart under
// colour vision deficiency (separation 8.1 or more) and for normal vision (16 or more).

import { PALETTE, rgb, E1_DARK } from '../../core/style.js';

/** [r, g, b, a] of a palette entry or a '#rrggbb' value, alpha 0..1. */
export const tone = (hex, alpha = 1) => rgb(hex.startsWith('#') ? hex : PALETTE[hex], Math.round(alpha * 255));

const ON_LIGHT = {
  river: {
    steps: ['#c4dbf5', '#92bbeb', '#5c93dc'], // light tints of the river hue
    breaks_m: [1, 3], // display assumption: class limits of the water depth
    fill: 0.85,
    depthLine: { color: '#ffffff', alpha: 0.67, px: 1.4 },
    edge_px: 3.2
  },
  coast: {
    line: '#268bcc', // the coast hue, darker, for lines on a light ground
    fill: 0.2,
    hatch: { alpha: 0.92, px: 2.8 },
    edge_px: 3
  },
  fire: {
    fill: 0.17,
    dot: { alpha: 0.92, px: 2.6 },
    edge_px: 3
  },
  heat: { fill: 0.12, edge_px: 5 },
  plan: {
    freed: '#bde6db',
    freedFill: 0.84,
    edge: { alpha: 0.9, px: 2.4 },
    ghost: { color: '#808890', alpha: 0.59, px: 1 },
    roof: ['#c0e5d7', '#22ab85'] // roofs of buildings that take residents in, least to most
  },
  network: {
    casing: { color: '#ffffff', alpha: 0.94, extra_m: 10, min_px: 4 },
    crossing: '#65367e',
    crossingCasing_m: 18
  }
};

// On a dark ground the same forms, with lines in the light hues of core/style.js. Areas that are large
// and light by day (the freed land, the roofs) turn dark and green, so the night stays a night.
const ON_DARK = {
  river: {
    steps: ['#6ea4ea', '#3f7fdc', '#2a5fb8'], // mid to deep blue: light steps would glare on a dark ground
    breaks_m: [1, 3],
    fill: 0.82,
    depthLine: { color: '#ffffff', alpha: 0.5, px: 1.4 },
    edge: '#a9cdf8', // lighter than the fill, so the edge shows
    edge_px: 3.2
  },
  coast: {
    line: '#a8dcf8', // the coast hue itself: it is light enough on a dark ground
    fill: 0.18,
    hatch: { alpha: 0.9, px: 2.8 },
    edge_px: 3
  },
  fire: {
    fill: 0.2,
    dot: { alpha: 0.95, px: 2.6 },
    edge_px: 3
  },
  heat: { fill: 0.1, edge_px: 5 },
  plan: {
    freed: '#1d5c4c',
    freedFill: 0.72,
    edge: { alpha: 0.95, px: 2.4 },
    ghost: { color: '#8a94a0', alpha: 0.6, px: 1 },
    roof: ['#2a7a65', '#3fd9aa']
  },
  network: {
    casing: { color: '#0b1017', alpha: 0.85, extra_m: 10, min_px: 4 },
    crossing: '#f0ccff',
    crossingCasing_m: 18
  }
};

export const CODE = E1_DARK ? ON_DARK : ON_LIGHT;

// At golden hour the city turns orange, and the warm lines of heat and wildfire sink into it (seen on
// 5 December 2026 over the three.js model city). Their hues stay as by day, so the legend holds over the
// day; a dark casing like the network's white one sets them off: the heat outline, the wildfire edge and
// the wildfire stipple.
export const GOLDEN = { casing: '#1d1a17', alpha: 0.6, line_extra_px: 1.5, dot_extra_px: 1 };

const TIME_PARAM = typeof location !== 'undefined' ? new URLSearchParams(location.search).get('time') : null;
/** The time of day: what a part of the twin publishes in ctx.shared.time, else ?time= in the address. */
export const timeOfDay = (ctx) => {
  const t = ctx && ctx.shared && ctx.shared.time;
  return t && typeof t.get === 'function' ? t.get() : TIME_PARAM;
};

// Hatch and stipple keep about the same size on screen: one set per zoom step, each twice as wide as the
// next. Spacing in metres on the ground; at the zoom of its step a set is 8 to 16 pixels apart.
export const SPACINGS_M = [480, 240, 120, 60, 30];
export const spacingIndex = (zoom) => Math.max(0, Math.min(SPACINGS_M.length - 1, Math.floor(zoom) - 10));

/** The sentences of a text. A full stop inside a number or a file name does not end a sentence. */
export const sentences = (text) =>
  String(text || '')
    .split(/(?<=[.!?])\s+(?=[A-Z])/)
    .map((s) => s.trim())
    .filter(Boolean);

/**
 * A card on click in the brevity of the legends: shorter row labels and notes, the telling rows first.
 * Values, units, receipts, the source and every other field (such as `lead`) stay as the module gave them,
 * so the panel and the detail of the surface show the same text.
 *   labels   a long label -> short label map, or a function (label, row) => short label or undefined
 *   notes    a list of [long, short] replacements (string or RegExp), or a function (note) => note
 *   first    short labels that move to the top, in this order; the other rows keep their order
 *   kicker   a function (kicker) => kicker
 * A sentence of the note that the card's `lead` already says is dropped.
 */
export function shortCard(card, labels = {}, notes = [], { first = [], kicker } = {}) {
  if (!card) return card;
  const short = typeof labels === 'function' ? labels : (l) => labels[l];
  let rows = (card.rows || []).filter(Boolean).map((r) => {
    const l = short(r.label, r);
    return l && l !== r.label ? { ...r, label: l } : r;
  });
  if (first.length) {
    const rank = (r) => (first.includes(r.label) ? first.indexOf(r.label) : first.length);
    rows = rows
      .map((r, i) => [r, i])
      .sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1])
      .map(([r]) => r);
  }
  let note = card.note || '';
  if (typeof notes === 'function') note = notes(note);
  else for (const [long, s] of notes) note = note.replace(long, s);
  if (card.lead) note = sentences(note).filter((s) => !card.lead.includes(s)).join(' ');
  return { ...card, kicker: kicker ? kicker(card.kicker || '') : card.kicker, rows, note: note.replace(/\s+/g, ' ').trim() };
}
