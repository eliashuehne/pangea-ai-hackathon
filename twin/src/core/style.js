// One look for all layers. Modules take colours from here, never define their own base palette.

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

// Design study (branch design-ui, not for merge). ?theme=light and ?theme=photo give two stand-in
// backgrounds for the surface study: a light map ground and the PNOA orthophoto. The world itself is
// designed by the session "Welt"; these values are placeholders.
// ?skin=o2 selects the surface "one bar" (surface.js). It is made for a light world, so it takes the
// light ground unless ?theme= says otherwise.
const QUERY = typeof location !== 'undefined' ? new URLSearchParams(location.search) : new URLSearchParams();
export const SKIN = QUERY.get('skin');
export const THEME = QUERY.get('theme') || (SKIN === 'o2' ? 'light' : null);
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
export const MATERIAL = { ambient: 0.35, diffuse: 0.6, shininess: 24, specularColor: [70, 80, 100] };

/** Night-ish lighting: cool ambient, warm key light, blue fill. */
export function makeLighting(deck) {
  if (THEME === 'light' || THEME === 'photo') {
    // Daylight for the study backgrounds: white ambient, warm sun from the south-west, soft sky fill.
    const a = new deck.AmbientLight({ color: [255, 255, 255], intensity: 2.05 });
    const sun = new deck.DirectionalLight({ color: [255, 246, 232], intensity: 1.25, direction: [-3, -5, -8] });
    const sky = new deck.DirectionalLight({ color: [214, 228, 255], intensity: 0.5, direction: [6, 4, -3] });
    return new deck.LightingEffect({ a, sun, sky });
  }
  const ambient = new deck.AmbientLight({ color: [200, 215, 255], intensity: 1.5 });
  const key = new deck.DirectionalLight({ color: [255, 236, 210], intensity: 1.8, direction: [-3, -5, -8] });
  const fill = new deck.DirectionalLight({ color: [120, 160, 255], intensity: 0.7, direction: [6, 4, -3] });
  return new deck.LightingEffect({ ambient, key, fill });
}
