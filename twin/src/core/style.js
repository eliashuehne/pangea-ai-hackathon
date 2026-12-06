// One look for all layers. Modules take colours from here, never define their own base palette.

import { WORLD } from './world.js';

// Two looks of the world. `night` is the first look of the twin. `day` is the light world of the design
// study in twin/study/layers: paper ground, light buildings, daylight, and one hue per subject. The six
// hues of the day look were checked with a palette validator on a light surface: every pair stays apart
// under colour vision deficiency. ?look=day selects the day look; without it the twin opens as before.
export const LOOK = (() => {
  try {
    return new URLSearchParams(location.search).get('look') === 'day' ? 'day' : 'night';
  } catch {
    return 'night';
  }
})();
if (typeof document !== 'undefined') document.documentElement.dataset.look = LOOK; // style.css switches the page and the panels on this

const NIGHT = {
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

const DAY = {
  bg: '#f1efea', // paper
  ground: '#eceae5',
  boundary: '#b5b0a6',
  building: '#f6f4ef',
  buildingLit: '#ffffff',
  road: '#ffffff',
  roadMajor: '#ffffff',
  rail: '#c4bdcc',
  waterBody: '#bcd8ec',
  green: '#c9dfbd',

  river: '#1f66c9', // river flood, 1 in 500 years
  riverDeep: '#143f8c',
  coast: '#56b4e9', // coastal flood, 1 in 1000 years on 2100 sea level
  fire: '#d24a1e', // wildfire zone
  heat: '#eaa41a', // hot days, city-wide
  quake: '#8a6fc0',

  plan: '#009e73', // planned housing districts
  freed: '#7cc8a4', // freed land
  network: '#7d3c98', // the living network

  // city systems: not part of the validated six hues yet, darkened from the night look so they read on paper
  energy: '#b7791f',
  transit: '#7d3c98',
  shade: '#3f9e5a',
  shelters: '#2f7fb5',

  text: '#1c2530',
  muted: '#5b6573',
  warn: '#b86e00',
  bad: '#c0392b'
};

export const PALETTE = LOOK === 'day' ? DAY : NIGHT;

// Design study (branch design-ui, not for merge). ?theme=light and ?theme=photo give two stand-in
// backgrounds for the surface study: a light map ground and the PNOA orthophoto. The world itself is
// designed by the session "Welt"; these values are placeholders.
export const THEME = typeof location !== 'undefined' ? new URLSearchParams(location.search).get('theme') : null;
if (THEME === 'light' || THEME === 'photo') {
  Object.assign(PALETTE, {
    bg: '#dfe7ef',
    ground: '#eef0ec',
    boundary: '#8f9cab',
    building: '#fbfaf7',
    buildingLit: '#ffffff',
    road: '#d5d9de',
    roadMajor: '#c6ccd4',
    rail: '#b9b0cb',
    waterBody: '#a9d1ef',
    green: '#c4e2b6',
    river: '#2f7fe0',
    riverDeep: '#1553b5',
    coast: '#17b3a6',
    fire: '#f0703a',
    heat: '#e8557f',
    plan: '#2fae6a',
    freed: '#58c486',
    text: '#1d2733',
    muted: '#aab4c0'
  });
}

// A world look (?world=w1 | w2 | w3) replaces the base colours before any layer module reads them.
if (WORLD) Object.assign(PALETTE, WORLD.palette);

// E1 "Area and edge" is the layer language chosen on 5 December 2026 (design study twin/study/layers,
// forms in layers/e1/). It is on in the day look and in every world look, and it owns the hues of the
// worst cases, the plan, the network and the city systems, whatever ground lies below. The systems add
// no hue of their own: power is a neutral slate, what the plan plants or builds is the plan green,
// transit is the network.
// ?e1=1 switches E1 on in the night look as well, to check it on a dark ground.
const E1_PARAMS = typeof location !== 'undefined' ? new URLSearchParams(location.search) : new URLSearchParams('');
export const E1 = LOOK === 'day' || !!WORLD || E1_PARAMS.get('e1') === '1';
// The ground is dark in the night look, and in a world look at night (?time=night, built by the
// integration study). E1 then takes its hues for a dark ground.
export const E1_DARK = E1 && (E1_PARAMS.get('time') === 'night' || (!WORLD && LOOK !== 'day'));
if (E1 && typeof document !== 'undefined') document.documentElement.dataset.e1 = '1'; // style.css: the title keeps the text colour
if (E1) {
  Object.assign(
    PALETTE,
    E1_DARK
      ? {
          // Checked with a palette validator on a dark surface, all pairs: separation 8.4 or more under
          // colour vision deficiency, 15.8 or more for normal vision. Coast, heat and network are lighter
          // than the validator's band for series colours; their forms (hatch, outline, line) carry them.
          river: '#4a90e8',
          riverDeep: '#2a5fb8',
          coast: '#a8dcf8',
          fire: '#e2562a',
          heat: '#f4c044',
          plan: '#19b383',
          freed: '#1f6b55',
          network: '#d9a0ee',
          energy: '#aab6c8',
          transit: '#d9a0ee',
          shade: '#19b383',
          shelters: '#19b383'
        }
      : {
          // Checked the same way on a light surface: 8.1 or more, and 16 or more for normal vision.
          river: '#1f66c9',
          riverDeep: '#143f8c',
          coast: '#56b4e9',
          fire: '#d24a1e',
          heat: '#eaa41a',
          plan: '#009e73',
          freed: '#7cc8a4',
          network: '#7d3c98',
          energy: '#3e4e68',
          transit: '#7d3c98',
          shade: '#009e73',
          shelters: '#009e73'
        }
  );
}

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

/** Material for extruded geometry (buildings, water columns). A world look brings its own; the day material reaches the full colour on a roof under the day lights. */
export const MATERIAL = WORLD
  ? WORLD.material
  : LOOK === 'day'
    ? { ambient: 0.26, diffuse: 0.34, shininess: 12, specularColor: [20, 22, 26] }
    : { ambient: 0.35, diffuse: 0.6, shininess: 24, specularColor: [70, 80, 100] };

/**
 * Lighting of the scene. Checked in this order: ?world, ?theme, ?look.
 * World look (?world=w1 | w2 | w3): daylight with one sun that casts shadows.
 * Night: cool ambient, warm key light, blue fill.
 * Day: a high white ambient and one sun from the south-west. With the building material of layers/city.js
 * (ambient 0.26, diffuse 0.34) a roof and a wall in the sun show the full colour and a wall in the shade
 * about eight tenths, so the city reads as light blocks with soft sides. The surplus on the roofs evens
 * out the darker half of the per-building shade jitter of layers/city.js.
 */
export function makeLighting(deck) {
  if (WORLD) {
    const L = WORLD.light;
    const ambientLight = new deck.AmbientLight({ color: L.ambient, intensity: L.ambientIntensity });
    const sun = new deck.DirectionalLight({ color: L.sun, intensity: L.sunIntensity, direction: L.direction, _shadow: !!L.shadow });
    const effect = new deck.LightingEffect({ ambientLight, sun });
    if (L.shadow) effect.shadowColor = L.shadow;
    return effect;
  }
  if (THEME === 'light' || THEME === 'photo') {
    // Daylight for the study backgrounds: white ambient, warm sun from the south-west, soft sky fill.
    const a = new deck.AmbientLight({ color: [255, 255, 255], intensity: 2.05 });
    const sun = new deck.DirectionalLight({ color: [255, 246, 232], intensity: 1.25, direction: [-3, -5, -8] });
    const sky = new deck.DirectionalLight({ color: [214, 228, 255], intensity: 0.5, direction: [6, 4, -3] });
    return new deck.LightingEffect({ a, sun, sky });
  }
  if (LOOK === 'day') {
    const ambient = new deck.AmbientLight({ color: [255, 255, 255], intensity: 3.0 });
    const sun = new deck.DirectionalLight({ color: [255, 250, 240], intensity: 1.1, direction: [-2.2, -3.6, -6] });
    return new deck.LightingEffect({ ambient, sun });
  }
  const ambient = new deck.AmbientLight({ color: [200, 215, 255], intensity: 1.5 });
  const key = new deck.DirectionalLight({ color: [255, 236, 210], intensity: 1.8, direction: [-3, -5, -8] });
  const fill = new deck.DirectionalLight({ color: [120, 160, 255], intensity: 0.7, direction: [6, 4, -3] });
  return new deck.LightingEffect({ ambient, key, fill });
}
