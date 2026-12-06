// E1 "Area and edge" for the living network and the grown network. layers/network.js and layers/growth.js
// keep their data, their playback and their cards. When E1 is on they pass the layers they built through
// network() or growth() below.

import { PALETTE } from '../../core/style.js';
import { CODE, tone, shortCard } from './code.js';

const WHITE = tone(CODE.network.casing.color, CODE.network.casing.alpha);
const CROSSING = tone(CODE.network.crossing);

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

const sw = (hex) => `<span class="sw" style="background:${hex}"></span>`;

/** One line for the living network. */
export function legendNetwork(mod) {
  const fixture = mod.meta && mod.meta.fixture ? ' <b>These are synthetic test data, not the network model.</b>' : '';
  return `${sw(PALETTE.network)}<b>Living network</b> Line width follows the share of trips. Darker lines with a white casing are crossings through a zone.${fixture}`;
}

/** One line for the grown network. */
export function legendGrowth(mod) {
  const phase = mod.phase ? `, phase ${mod.phase}` : '';
  return `${sw(PALETTE.network)}<b>Growing network</b> Model of Tero et al. 2010${phase}, model time ${mod.tAt.toFixed(1)}. Width follows the tube radius. Red tubes pass a counted zone.`;
}

const CARD_LABELS = {
  'Deepest water on the route, 1-in-500-year river flood': 'Deepest water on the route',
  'Length inside counted zones': 'Length inside zones',
  'Share of resident-weighted trips that use it': 'Share of trips',
  'Needed to connect every district': 'Needed for every district'
};

/** The card of a clicked crossing, with short labels. */
export const card = (c) => shortCard(c, CARD_LABELS);
