// E1 "Area and edge" for the living network and the grown network. layers/network.js and layers/growth.js
// keep their data, their playback and their cards. When E1 is on they pass the layers they built through
// network() or growth() below.

import { CODE, tone } from './code.js';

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
