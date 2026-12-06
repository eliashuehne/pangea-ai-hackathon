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

import { PALETTE, rgb } from '../../core/style.js';

/** [r, g, b, a] of a palette entry or a '#rrggbb' value, alpha 0..1. */
export const tone = (hex, alpha = 1) => rgb(hex.startsWith('#') ? hex : PALETTE[hex], Math.round(alpha * 255));

export const CODE = {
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

// Hatch and stipple keep about the same size on screen: one set per zoom step, each twice as wide as the
// next. Spacing in metres on the ground; at the zoom of its step a set is 8 to 16 pixels apart.
export const SPACINGS_M = [480, 240, 120, 60, 30];
export const spacingIndex = (zoom) => Math.max(0, Math.min(SPACINGS_M.length - 1, Math.floor(zoom) - 10));
