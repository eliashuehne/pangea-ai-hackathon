// World looks. ?world=w1 | w2 | w3 picks one. Without the parameter the twin opens in w3, the model
// city Johannes chose on 5 December 2026. ?world=none keeps the first look of the twin (night, or the
// day look and the study themes): a URL that asks for one of those with ?look= or ?theme= and names
// no world gets it as before, so earlier links show what they showed.
//
// A world sets: the palette (ground, buildings, streets, text), the land-cover colours, the material
// and sunlight of extruded geometry, the sky and haze behind and above the map, and whether the
// ground is drawn from the repo's own land cover or from the aerial photo (PNOA).
// ?sat=1 or the key S switches every world to the aerial photo.

const params = new URLSearchParams(location.search);

// Worst-case and plan colours that read on a light ground. Session E (layers) owns their final look.
const ON_LIGHT = {
  river: '#3b9cff',
  riverDeep: '#1f6fe0',
  coast: '#12b3a6',
  fire: '#f0561d',
  heat: '#e8336f',
  quake: '#8c5fe0',
  plan: '#2fae6a',
  freed: '#3fb97a',
  network: '#e0a800',
  energy: '#f08a1c',
  transit: '#e0a800',
  shade: '#3fae5a',
  shelters: '#2f8fd6',
  text: '#1d232b',
  muted: '#66707d',
  warn: '#b86e00',
  bad: '#d43c3c'
};

export const WORLDS = {
  // W1: a map by day, in the manner of the 3D city view of a maps app.
  w1: {
    id: 'w1',
    name: 'Map by day',
    palette: {
      ...ON_LIGHT,
      bg: '#eef1f2',
      ground: '#f3f0ea',
      boundary: '#d3cdc3',
      building: '#e4dfd6',
      buildingLit: '#f7f5f1',
      road: '#ffffff',
      roadMajor: '#ffffff',
      rail: '#c3bfd0',
      waterBody: '#a9d3ee',
      green: '#c4e2b4'
    },
    cover: {
      'tree cover': '#b9dca6',
      shrubland: '#d3e6bf',
      grassland: '#cfe6bd',
      cropland: '#e4ecc9',
      'herbaceous wetland': '#c6e3d6',
      wetland: '#c6e3d6',
      mangroves: '#c6e3d6',
      'moss and lichen': '#dfe6cf',
      'bare / sparse vegetation': '#efe6cf',
      'bare or sparse vegetation': '#efe6cf',
      'built-up': '#f1eee8',
      'permanent water bodies': '#a9d3ee',
      water: '#a9d3ee',
      bare: '#efe6cf',
      'snow and ice': '#ffffff'
    },
    outside: '#eceae5', // ground beyond the saved photos
    wash: { color: '#f1efea', amount: 0.74 }, // the aerial photo outside the city, faded toward this colour
    material: { ambient: 0.68, diffuse: 0.44, shininess: 4, specularColor: [10, 10, 10] },
    light: { ambient: [255, 255, 255], ambientIntensity: 1.0, sun: [255, 250, 240], sunIntensity: 1.0, azimuth: 200, elevation: 50, shadow: null, shadowTint: [0.18, 0.22, 0.32, 0.4] },
    // Roof edges instead of shadows. No world runs deck.gl's shadow pass by default: with it, deck.gl
    // 9.4.2 does not draw LineLayers and billboard PathLayers of any module (found by the layers
    // session), and with the roof-edge layer the frame rate fell from 60 to 5. ?shadow=1 switches the
    // pass on with the tint in shadowTint, for comparisons.
    buildings: { low: '#e6e1d8', high: '#fbfaf7', jitter: 0.04, outline: 0.55, edge: '#c9c1b3', roofFromPhoto: false },
    roads: { alpha: 1 },
    sky: { zenith: '#9cc7ee', horizon: '#eef2f4' },
    haze: [238, 242, 244],
    canvasFilter: 'none',
    tiltShift: false,
    ground: 'cover'
  },

  // W2: the aerial photo as ground, in the manner of a globe viewer.
  w2: {
    id: 'w2',
    name: 'Aerial photo',
    palette: {
      ...ON_LIGHT,
      river: '#46a6ff',
      riverDeep: '#1f74ea',
      coast: '#20d6c6',
      bg: '#dfe7ec',
      ground: '#d8d6cf',
      boundary: '#eef2f4',
      building: '#d9d5cc',
      buildingLit: '#f4f2ee',
      road: '#ffffff',
      roadMajor: '#ffffff',
      rail: '#d8d4e4',
      waterBody: '#3b6f8f',
      green: '#7fa56b'
    },
    cover: null, // the photo is the ground
    outside: '#c9d3d6',
    wash: null,
    material: { ambient: 0.74, diffuse: 0.36, shininess: 4, specularColor: [10, 10, 10] },
    light: { ambient: [255, 255, 255], ambientIntensity: 1.0, sun: [255, 248, 236], sunIntensity: 1.0, azimuth: 205, elevation: 52, shadow: null, shadowTint: [0.04, 0.07, 0.14, 0.42] },
    buildings: { low: '#d9d4ca', high: '#f2f0ec', jitter: 0.04, outline: 0.0, roofFromPhoto: true },
    roads: { alpha: 0 },
    sky: { zenith: '#7fb4ea', horizon: '#e3edf3' },
    haze: [227, 237, 243],
    canvasFilter: 'saturate(1.06) contrast(1.02)',
    tiltShift: false,
    ground: 'photo'
  },

  // W3: a model city, in the manner of city-building games and of a model on a table.
  w3: {
    id: 'w3',
    name: 'Model city',
    palette: {
      ...ON_LIGHT,
      bg: '#eef0f2',
      ground: '#ece6d8',
      boundary: '#c9c2b2',
      building: '#f1e7d4',
      buildingLit: '#fbf7ee',
      road: '#fbfaf6',
      roadMajor: '#fff3c4',
      rail: '#b9b3c6',
      waterBody: '#56b6ea',
      green: '#6fbf5a'
    },
    cover: {
      'tree cover': '#6fbf5a',
      shrubland: '#a9cf7e',
      grassland: '#9bd67a',
      cropland: '#c3dc86',
      'herbaceous wetland': '#8fd0c0',
      wetland: '#8fd0c0',
      mangroves: '#8fd0c0',
      'moss and lichen': '#c9dba0',
      'bare / sparse vegetation': '#f0dfb0',
      'bare or sparse vegetation': '#f0dfb0',
      'built-up': '#ece6d8',
      'permanent water bodies': '#56b6ea',
      water: '#56b6ea',
      bare: '#f0dfb0',
      'snow and ice': '#ffffff'
    },
    outside: '#e9ecee',
    wash: { color: '#eef0f2', amount: 0.8 },
    material: { ambient: 0.64, diffuse: 0.5, shininess: 4, specularColor: [10, 10, 10] },
    light: { ambient: [255, 250, 242], ambientIntensity: 1.0, sun: [255, 232, 200], sunIntensity: 1.0, azimuth: 240, elevation: 40, shadow: null, shadowTint: [0.24, 0.26, 0.42, 0.3] },
    buildings: { low: '#f0e3cc', high: '#fbf8f1', jitter: 0.06, outline: 0.4, edge: '#d9ccb4', roofFromPhoto: false, roofs: ['#d9825f', '#cf7654', '#e08e69'] }, // roof edges instead of shadows, see w1
    roads: { alpha: 1 },
    sky: { zenith: '#a9cdf0', horizon: '#f3ede2' },
    haze: [243, 237, 226],
    canvasFilter: 'saturate(1.12) contrast(1.03)',
    tiltShift: true,
    trees: true,
    savedGround: true, // twin/assets/world/w3/, written by twin/tools/bake_ground.cjs
    ground: 'cover'
  }
};

const DEFAULT_WORLD = 'w3';
const NO_WORLD = ['none', 'night', 'off', '0']; // ?world=none: no world look
const asked = (params.get('world') || '').toLowerCase();
/** The id of the world in use, or '' without a world look. */
export const WORLD_ID = (() => {
  if (WORLDS[asked]) return asked;
  if (NO_WORLD.includes(asked)) return '';
  if (!asked && (params.has('look') || params.has('theme'))) return ''; // an earlier look was asked for by name
  if (asked) console.warn(`[twin] unknown world "${asked}", showing ${DEFAULT_WORLD}. Known: ${Object.keys(WORLDS).join(', ')}, none.`);
  return DEFAULT_WORLD;
})();
export const WORLD = WORLDS[WORLD_ID] || null;
if (WORLD) {
  if (params.get('shadow') === '1') WORLD.light.shadow = WORLD.light.shadowTint; // ?shadow=1: deck.gl's shadow pass on (see the note at w1)
  const az = (WORLD.light.azimuth * Math.PI) / 180;
  const el = (WORLD.light.elevation * Math.PI) / 180;
  // The sun stands at (sin az, cos az) * cos el, sin el. Light travels the opposite way.
  WORLD.light.direction = [-Math.sin(az) * Math.cos(el), -Math.cos(az) * Math.cos(el), -Math.sin(el)];
}

/** Whether the ground starts as the aerial photo: ?sat=1, or a world whose ground is the photo. */
export const SAT_START = params.get('sat') === '1' || (params.get('sat') !== '0' && !!WORLD && WORLD.ground === 'photo');

/** Aerial photos saved in the repo, and the tile service that sharpens them when there is a network. */
export const PHOTO = {
  index: 'twin/assets/ortho/ortho.json',
  folder: 'twin/assets/ortho/',
  // IGN Spain, WMTS, layer OI.OrthoimageCoverage (PNOA, and Sentinel-2 at small scales). CC BY 4.0 scne.es.
  tiles: 'https://www.ign.es/wmts/pnoa-ma?layer=OI.OrthoimageCoverage&style=default&tilematrixset=GoogleMapsCompatible&Service=WMTS&Request=GetTile&Version=1.0.0&Format=image/jpeg&TileMatrix={z}&TileCol={x}&TileRow={y}',
  // Wording from the licence conditions of IGN (scne.es): product, flight year, licence, producers.
  // The twin fades the photo, paints over it and takes roof colours from it, so it names a derived work.
  attribution: 'Obra derivada de PNOA 2024 CC-BY 4.0 scne.es',
  useTiles: params.get('tiles') !== '0'
};
