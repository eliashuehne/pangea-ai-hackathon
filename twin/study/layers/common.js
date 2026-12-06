/* global deck */
// What the three looks share: the colour code, the two stand-in grounds, the buildings and small layer helpers.
// The stand-in grounds are not a proposal for the world (that is the world session's study). They only give
// the layer language something light and something photographic to be read on.

import { paint, sampler, hash } from './data.js';

// One hue per subject. Checked with the dataviz palette validator on a light surface, all pairs:
// colour-vision-deficiency separation 8.1 or more, normal-vision separation 16 or more.
export const HEX = { river: '#1f66c9', coast: '#56b4e9', fire: '#d24a1e', heat: '#eaa41a', plan: '#009e73', net: '#7d3c98' };

export const rgb = (hex, a) => {
  const h = hex.replace('#', '');
  const c = [parseInt(h.slice(0, 2), 16), parseInt(h.slice(2, 4), 16), parseInt(h.slice(4, 6), 16)];
  if (a != null) c.push(a);
  return c;
};
export const mix = (a, b, t) => [Math.round(a[0] + (b[0] - a[0]) * t), Math.round(a[1] + (b[1] - a[1]) * t), Math.round(a[2] + (b[2] - a[2]) * t)];
export const withAlpha = (c, a) => [c[0], c[1], c[2], a];
export const css = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

const WHITE = [255, 255, 255];
export const C = {
  white: WHITE,
  ink: [28, 37, 48],
  paper: [241, 239, 234],
  sea: [203, 223, 238],
  ghost: [128, 136, 144],
  river: rgb(HEX.river),
  riverSteps: [[196, 219, 245], [146, 187, 235], [92, 147, 220]], // light tints of the river hue: under 1 m, 1 to 3 m, over 3 m
  coast: rgb(HEX.coast),
  coastLine: [38, 139, 204], // the coast hue, darker, for lines on a light ground
  fire: rgb(HEX.fire),
  heat: rgb(HEX.heat),
  plan: rgb(HEX.plan),
  net: rgb(HEX.net)
};

export const FLAT = { depthWriteEnabled: false }; // flat ground layers paint in list order and never fight each other
export const MATERIAL = { ambient: 0.55, diffuse: 0.5, shininess: 6, specularColor: [20, 20, 20] };

const cache = new Map();
/** Painted canvases are cached by key, so a look paints each zone once per zoom step. */
export const art = (key, make) => {
  if (!cache.has(key)) cache.set(key, make());
  return cache.get(key);
};

export const bitmap = (id, a, opts = {}) => new deck.BitmapLayer({ id, image: a.image, bounds: a.bounds, parameters: FLAT, ...opts });

export const lines = (id, segs, color, width, opts = {}) =>
  new deck.LineLayer({
    id,
    data: segs,
    getSourcePosition: (s) => s.a,
    getTargetPosition: (s) => s.b,
    getColor: color,
    getWidth: width,
    widthUnits: 'pixels',
    parameters: FLAT,
    ...opts
  });

/** Scale for painted zones: about 8 m per pixel for both grids. */
export const scaleOf = (g) => (g.width > 300 ? 6 : 12);

/** Smooth 0..1 step around the outline level of a blurred cell mask. */
export const inside = (v, level = 0.4, soft = 0.06) => (v <= level - soft ? 0 : v >= level + soft ? 1 : (v - (level - soft)) / (2 * soft));

/** Value noise 0..1 on a lattice of `cell` pixels. */
export function noise(px, py, cell, salt = 0) {
  const x = px / cell;
  const y = py / cell;
  const x0 = Math.floor(x);
  const y0 = Math.floor(y);
  const tx = x - x0;
  const ty = y - y0;
  const sx = tx * tx * (3 - 2 * tx);
  const sy = ty * ty * (3 - 2 * ty);
  const h = (a, b) => hash(a * 7919 + b * 104729, salt);
  return (h(x0, y0) * (1 - sx) + h(x0 + 1, y0) * sx) * (1 - sy) + (h(x0, y0 + 1) * (1 - sx) + h(x0 + 1, y0 + 1) * sx) * sy;
}

// ------------------------------------------------------------------ stand-in grounds
const LIGHT_COVER = {
  'tree cover': [205, 225, 195],
  shrubland: [217, 229, 205],
  grassland: [218, 232, 206],
  cropland: [229, 234, 213],
  'herbaceous wetland': [204, 227, 219],
  wetland: [204, 227, 219],
  mangroves: [204, 227, 219],
  'moss and lichen': [222, 230, 212],
  'bare / sparse vegetation': [238, 232, 219],
  'bare or sparse vegetation': [238, 232, 219],
  'built-up': [236, 234, 229],
  'permanent water bodies': [198, 220, 236],
  'snow and ice': [241, 239, 234]
};

function landArt(g) {
  const covers = g.names.filter((n) => n.startsWith('land_cover:')).map((n) => ({ band: g.band(n), color: LIGHT_COVER[n.slice('land_cover:'.length)] || C.paper }));
  const small = document.createElement('canvas');
  small.width = g.width;
  small.height = g.height;
  const sctx = small.getContext('2d');
  const img = sctx.createImageData(g.width, g.height);
  const d = img.data;
  for (let i = 0; i < g.width * g.height; i++) {
    let r = 0;
    let gr = 0;
    let b = 0;
    let w = 0;
    let any = false;
    for (const c of covers) {
      const s = c.band[i];
      if (!(s >= 0)) continue;
      any = true;
      r += c.color[0] * s;
      gr += c.color[1] * s;
      b += c.color[2] * s;
      w += s;
    }
    if (!any) continue;
    if (w < 1) {
      r += C.paper[0] * (1 - w);
      gr += C.paper[1] * (1 - w);
      b += C.paper[2] * (1 - w);
    } else {
      r /= w;
      gr /= w;
      b /= w;
    }
    d[i * 4] = r;
    d[i * 4 + 1] = gr;
    d[i * 4 + 2] = b;
    d[i * 4 + 3] = 255;
  }
  sctx.putImageData(img, 0, 0);
  const big = document.createElement('canvas');
  big.width = g.width * 6;
  big.height = g.height * 6;
  const bctx = big.getContext('2d');
  bctx.imageSmoothingEnabled = true;
  bctx.imageSmoothingQuality = 'high';
  bctx.drawImage(small, 0, 0, big.width, big.height);
  return { image: big, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
}

const MERC = 20037508.342789244;
const mercX = (lon) => (lon * MERC) / 180;
const mercY = (lat) => (Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * MERC) / Math.PI;
export const PNOA_CREDIT = 'Obra derivada de PNOA 2024 CC-BY 4.0 scne.es';

const SEA_OF_PHOTO = [27, 50, 64]; // colour of the open sea in the photo, used where the service has no picture

/**
 * The service paints plain white where it has no photo (open sea). Those pixels take the sea colour:
 * blocks that are white throughout, white pixels in the outer band of a tile, and from there white
 * pixels in neighbouring blocks. A white roof inside the city has no such neighbour and stays.
 */
function clearNoData(bmp) {
  const cv = document.createElement('canvas');
  cv.width = bmp.width;
  cv.height = bmp.height;
  const c = cv.getContext('2d', { willReadFrequently: true });
  c.drawImage(bmp, 0, 0);
  const W = cv.width;
  const H = cv.height;
  const img = c.getImageData(0, 0, W, H);
  const d = img.data;
  const B = 16;
  const bw = Math.ceil(W / B);
  const bh = Math.ceil(H / B);
  const cleared = new Uint8Array(bw * bh);
  const white = (k, min) => d[k] >= min && d[k + 1] >= min && d[k + 2] >= min;
  const paintSea = (k) => {
    d[k] = SEA_OF_PHOTO[0];
    d[k + 1] = SEA_OF_PHOTO[1];
    d[k + 2] = SEA_OF_PHOTO[2];
  };
  /** Clears the white pixels of one block; returns whether it cleared any. */
  const clearBlock = (bx, by, min) => {
    let any = false;
    for (let y = by * B; y < Math.min(H, by * B + B); y++) {
      for (let x = bx * B; x < Math.min(W, bx * B + B); x++) {
        const k = (y * W + x) * 4;
        if (white(k, min)) {
          paintSea(k);
          any = true;
        }
      }
    }
    return any;
  };
  let changed = false;
  for (let by = 0; by < bh; by++) {
    for (let bx = 0; bx < bw; bx++) {
      let all = true;
      for (let sy = 0; sy < B && all; sy += 5) {
        for (let sx = 0; sx < B; sx += 5) {
          const y = Math.min(H - 1, by * B + sy);
          const x = Math.min(W - 1, bx * B + sx);
          if (!white((y * W + x) * 4, 250)) {
            all = false;
            break;
          }
        }
      }
      const edge = bx === 0 || by === 0 || bx === bw - 1 || by === bh - 1;
      if (all || edge) {
        if (clearBlock(bx, by, all ? 0 : 238)) {
          cleared[by * bw + bx] = 1;
          changed = true;
        }
      }
    }
  }
  if (!changed) return bmp;
  for (let pass = 0; pass < 6; pass++) {
    const next = [];
    for (let by = 0; by < bh; by++) {
      for (let bx = 0; bx < bw; bx++) {
        if (cleared[by * bw + bx]) continue;
        let near = false;
        for (let oy = -1; oy <= 1 && !near; oy++) {
          for (let ox = -1; ox <= 1; ox++) {
            const nx = bx + ox;
            const ny = by + oy;
            if (nx >= 0 && ny >= 0 && nx < bw && ny < bh && cleared[ny * bw + nx]) {
              near = true;
              break;
            }
          }
        }
        if (near && clearBlock(bx, by, 238)) next.push(by * bw + bx);
      }
    }
    if (!next.length) break;
    for (const i of next) cleared[i] = 1;
  }
  c.putImageData(img, 0, 0);
  return cv;
}

/** Ground of the scene: 'light' (paper, land cover, streets, sea) or 'aerial' (PNOA orthophoto). */
export function groundLayers(D, S) {
  const paper = new deck.SolidPolygonLayer({
    id: 'base-paper',
    data: [{ polygon: [[-1.6, 38.5], [0.7, 38.5], [0.7, 40.5], [-1.6, 40.5]] }],
    getPolygon: (d) => d.polygon,
    getFillColor: S.base === 'aerial' ? SEA_OF_PHOTO : C.paper,
    material: false,
    parameters: FLAT
  });
  if (S.base === 'aerial') {
    return [
      paper,
      new deck.TileLayer({
        id: 'base-pnoa',
        minZoom: 9,
        maxZoom: 17,
        tileSize: 512,
        maxRequests: 8,
        extent: [-0.66, 39.16, -0.1, 39.68],
        getTileData: async ({ bbox, signal }) => {
          const m = [mercX(bbox.west), mercY(bbox.south), mercX(bbox.east), mercY(bbox.north)].map((v) => v.toFixed(2));
          const res = await fetch(`/__pnoa?bbox=${m.join(',')}&size=768`, { signal });
          if (!res.ok || res.status === 204) return null;
          return clearNoData(await createImageBitmap(await res.blob()));
        },
        renderSubLayers: (props) => {
          const { west, south, east, north } = props.tile.bbox;
          return new deck.BitmapLayer(props, { data: null, image: props.data, bounds: [west, south, east, north], parameters: FLAT, desaturate: 0.12 });
        },
        onViewportLoad: () => S.onTiles && S.onTiles()
      })
    ];
  }
  const land = art('base-land', () => landArt(D.land));
  const road = (id, data, color, width, min) =>
    new deck.PathLayer({ id, data, getPath: (d) => d, getColor: color, getWidth: width, widthUnits: 'meters', widthMinPixels: min, capRounded: true, jointRounded: true, parameters: FLAT });
  return [
    paper,
    new deck.SolidPolygonLayer({ id: 'base-sea', data: [{ polygon: D.sea }], getPolygon: (d) => d.polygon, getFillColor: C.sea, material: false, parameters: FLAT }),
    bitmap('base-land', land),
    road('base-roads-minor', D.roads.minor, [255, 255, 255, 215], 7, 0.5),
    road('base-roads-major-casing', D.roads.major, [217, 213, 205, 255], 21, 2),
    road('base-roads-major', D.roads.major, [255, 255, 255, 255], 15, 1.2)
  ];
}

/**
 * Buildings. look.building(b, S) returns the colour of a building the look wants to bring out, or null.
 * In the plan the buildings in the zones are gone. On the aerial ground only the buildings a look brings
 * out are drawn; the photo shows the others.
 */
export function buildingLayers(D, S, look) {
  const key = `${look.id}|${S.id}|${S.base}`;
  const plain = (b) => {
    const k = 0.965 + 0.07 * b.k;
    return [Math.min(255, 246 * k), Math.min(255, 244 * k), Math.min(255, 239 * k)];
  };
  let data = S.mode === 'plan' ? D.buildingsSafe : D.buildings;
  if (S.base === 'aerial') data = data.filter((b) => look.building(b, S));
  return [
    new deck.SolidPolygonLayer({
      id: S.base === 'aerial' ? `bld-aerial-${key}` : S.mode === 'plan' ? 'bld-plan' : 'bld-today',
      data,
      extruded: true,
      getPolygon: (b) => b.polygon,
      getElevation: (b) => b.h + (look.extraHeight ? look.extraHeight(b, S) : 0),
      getFillColor: (b) => look.building(b, S) || plain(b),
      material: MATERIAL,
      updateTriggers: { getFillColor: key, getElevation: key }
    })
  ];
}

export function makeLighting() {
  const ambient = new deck.AmbientLight({ color: [255, 255, 255], intensity: 1.12 });
  const sun = new deck.DirectionalLight({ color: [255, 250, 240], intensity: 1.0, direction: [-2.2, -3.6, -6] });
  return new deck.LightingEffect({ ambient, sun });
}

/** Outlines of buildings on the ground, for buildings the plan removes. */
export const footprints = (id, data, color, width = 1) =>
  new deck.PolygonLayer({
    id,
    data,
    getPolygon: (b) => b.polygon,
    filled: false,
    stroked: true,
    getLineColor: color,
    getLineWidth: width,
    lineWidthUnits: 'pixels',
    parameters: FLAT
  });

/** The hazard a building shows when several are switched on: river, then coast, then wildfire. */
export const shownHazard = (hz, on) => (on.river && hz & 1 ? 'river' : on.coast && hz & 2 ? 'coast' : on.fire && hz & 4 ? 'fire' : null);

/** A zone as one flat colour inside its outline. The layer sets how faint it is with `opacity`. */
export function flatArt(field, color) {
  const g = field.g;
  const m = sampler(field.mask, g.width, g.height);
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    out[0] = color[0];
    out[1] = color[1];
    out[2] = color[2];
    out[3] = 255 * a;
  });
}

export { sampler, paint };
