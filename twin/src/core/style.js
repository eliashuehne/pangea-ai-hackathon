// One look for all layers. Modules take colours from here, never define their own base palette.

import { WORLD } from './world.js';

export const PALETTE = {
  bg: '#06080c',
  ground: '#0b1017',
  boundary: '#4a5b70',
  building: '#232c3a',
  buildingLit: '#34415a',
  road: '#33404f',
  roadMajor: '#62748c',
  rail: '#7b6f8f',
  waterBody: '#12304f',
  green: '#1f4a35',

  river: '#2f8fff', // river flood, 1 in 500 years
  riverDeep: '#0a3a9a',
  coast: '#22d3c5', // coastal flood, 1 in 1000 years on 2100 sea level
  fire: '#ff6a2b', // wildfire zone
  heat: '#ff3d7f', // hot days, city-wide
  quake: '#b98cff',

  plan: '#5fdc8f', // planned housing districts
  freed: '#2fae6a', // freed land
  network: '#f4d646', // the living network (slime mould yellow)

  energy: '#ff9f43', // city systems: power
  transit: '#f4d646', // city systems: transit, same as the network
  shade: '#7be08a', // city systems: shade and trees
  shelters: '#8fd3ff', // city systems: shelters

  text: '#e8edf4',
  muted: '#8a97a9',
  warn: '#ffb020',
  bad: '#ff5d5d'
};

// A world look (?world=w1 | w2 | w3) replaces the base colours before any layer module reads them.
if (WORLD) Object.assign(PALETTE, WORLD.palette);

/** '#rrggbb' -> [r, g, b, a] for deck.gl. */
export function rgb(hex, alpha = 255) {
  const h = hex.replace('#', '');
  return [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16), alpha];
}

/** Linear mix of two [r,g,b,(a)] colours. */
export function mix(a, b, t) {
  const out = [];
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    const x = a[i] ?? 255;
    const y = b[i] ?? 255;
    out.push(Math.round(x + (y - x) * t));
  }
  return out;
}

export const clamp01 = (v) => Math.max(0, Math.min(1, Number(v) || 0));
export const smooth = (t) => t * t * (3 - 2 * t); // smoothstep for 0..1
export const easeInOut = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

/** Material for extruded geometry (buildings, water columns). */
export const MATERIAL = WORLD ? WORLD.material : { ambient: 0.35, diffuse: 0.6, shininess: 24, specularColor: [70, 80, 100] };

/** Night-ish lighting: cool ambient, warm key light, blue fill. A world look uses daylight: one sun that casts shadows. */
export function makeLighting(deck) {
  if (WORLD) {
    const L = WORLD.light;
    const ambientLight = new deck.AmbientLight({ color: L.ambient, intensity: L.ambientIntensity });
    const sun = new deck.DirectionalLight({ color: L.sun, intensity: L.sunIntensity, direction: L.direction, _shadow: !!L.shadow });
    const effect = new deck.LightingEffect({ ambientLight, sun });
    if (L.shadow) effect.shadowColor = L.shadow;
    return effect;
  }
  const ambient = new deck.AmbientLight({ color: [200, 215, 255], intensity: 1.5 });
  const key = new deck.DirectionalLight({ color: [255, 236, 210], intensity: 1.8, direction: [-3, -5, -8] });
  const fill = new deck.DirectionalLight({ color: [120, 160, 255], intensity: 0.7, direction: [6, 4, -3] });
  return new deck.LightingEffect({ ambient, key, fill });
}
