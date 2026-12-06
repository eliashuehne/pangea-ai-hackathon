// Design study: the ground of a world look (?world=w1 | w2 | w3). Layer ids start with "ground-".
//
// Two grounds, switched by state.sat (key S, ?sat=1):
//   cover  the repo's own 20 m land cover, painted in the colours of the world. Needs no network.
//   photo  the aerial photo (PNOA, IGN Spain, CC BY 4.0). Four images saved in twin/assets/ortho/
//          cover the surroundings, the municipality, the urban core and the old town, so the photo
//          works without a network. With a network, tiles of the same service sharpen it.
//
// deck.gl's shadow map (experimental, as large as the canvas) shows noise on large flat surfaces, so
// the ground takes no shadows; buildings shade each other.
//
// The module also publishes ctx.shared.photo.sample(lon, lat) so the city module can take roof
// colours from the photo.

import { PALETTE, rgb } from '../core/style.js';
import { WORLD, PHOTO, SAT_START } from '../core/world.js';

const WIDE = ['far', 'context']; // wide satellite images, always loaded
const SHARP = ['city', 'core', 'oldtown']; // sharper aerial photos, loaded with the aerial ground

// 20 m land cover, north and south half of the municipality (export_grid).
const COVER_20M = [
  { path: 'data/raw/f918acca8b8e9845_export-grid-land-cover-wildfire.tif', call_id: 'f918acca8b8e9845' },
  { path: 'data/raw/3196f065595ece15_export-grid-land-cover-wildfire.tif', call_id: '3196f065595ece15' }
];
const COVER_SCALE = 3; // canvas pixels per 20 m cell side (smoothing only)
const SHARE_STEPS = 200; // saved tree-cover share: pixel value / 200, so quarters and halves are exact
const FEATHER = 0.045; // share of the width over which the painted ground fades out at the edge of the export
const BACKDROP = [[-3.2, 37.4], [2.4, 37.4], [2.4, 41.4], [-3.2, 41.4]]; // far beyond the saved photos, so no view ends in empty space
const TILE_EXTENT = [-0.47, 39.25, -0.24, 39.6]; // tiles are requested for the municipality only; outside it the saved photos are enough
const TREE_MAX_PER_CELL = 2; // model trees per 20 m cell at full tree cover (world w3)
const TREE_RADIUS_M = 5.5;
const TREE_HEIGHT_M = 9; // display assumption: the 20 m export has no tree height

function loadImage(url) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`could not load ${url}`));
    img.src = url;
  });
}

/**
 * Cut an image into pieces of at most MAX_SIDE pixels per side, each with its own bounds.
 * Large single textures were drawn only in part at close zoom in this deck.gl build (seen with a
 * 2688 x 2418 canvas), so every ground image stays below about four million pixels.
 * The images are linear in longitude and latitude, so the bounds of a piece follow from its pixels.
 */
const MAX_SIDE = 2048;
function pieces(name, image, bounds) {
  const W = image.naturalWidth || image.width;
  const H = image.naturalHeight || image.height;
  const nx = Math.ceil(W / MAX_SIDE);
  const ny = Math.ceil(H / MAX_SIDE);
  if (nx === 1 && ny === 1) return [{ name, image, bounds }];
  const [w, s, e, n] = bounds;
  const out = [];
  for (let iy = 0; iy < ny; iy++) {
    for (let ix = 0; ix < nx; ix++) {
      const x0 = Math.round((ix * W) / nx);
      const x1 = Math.round(((ix + 1) * W) / nx);
      const y0 = Math.round((iy * H) / ny);
      const y1 = Math.round(((iy + 1) * H) / ny);
      const c = document.createElement('canvas');
      c.width = x1 - x0;
      c.height = y1 - y0;
      c.getContext('2d').drawImage(image, x0, y0, x1 - x0, y1 - y0, 0, 0, x1 - x0, y1 - y0);
      out.push({
        name: `${name}-${ix}-${iy}`,
        image: c,
        bounds: [w + ((e - w) * x0) / W, n - ((n - s) * y1) / H, w + ((e - w) * x1) / W, n - ((n - s) * y0) / H]
      });
    }
  }
  return out;
}

// The aerial survey ends a little offshore. Beyond it the saved photos are white and the tiles black.
// East of SEA_LON such pixels are made transparent, so the wider satellite image below shows the sea.
const SEA_LON = -0.335;
const NO_PHOTO_WHITE = 250; // every channel at or above this: no photo (saved images)
const NO_PHOTO_BLACK = 70; // every channel at or below this and nearly grey: no photo (tiles show a dark flat colour there)
const NO_PHOTO_SPREAD = 40; // largest difference between channels of such a pixel; real sea is clearly more blue and green than red

/** The image as a canvas, with "no photo" pixels east of SEA_LON made transparent. */
function withoutEmptySea(img, bounds) {
  const W = img.naturalWidth || img.width;
  const H = img.naturalHeight || img.height;
  const c = document.createElement('canvas');
  c.width = W;
  c.height = H;
  const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(img, 0, 0);
  const [w, , e] = bounds;
  const x0 = Math.max(0, Math.floor(((SEA_LON - w) / (e - w)) * W));
  if (x0 >= W) return c;
  const data = g.getImageData(x0, 0, W - x0, H);
  const d = data.data;
  for (let i = 0; i < d.length; i += 4) {
    if (d[i] >= NO_PHOTO_WHITE && d[i + 1] >= NO_PHOTO_WHITE && d[i + 2] >= NO_PHOTO_WHITE) d[i + 3] = 0;
  }
  g.putImageData(data, x0, 0);
  return c;
}

/** A tile with its black "no photo" pixels made transparent. Tiles west of SEA_LON are returned as they are. */
function tileWithoutEmptySea(image, east) {
  if (east <= SEA_LON || !image) return image;
  const c = document.createElement('canvas');
  c.width = image.width;
  c.height = image.height;
  const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(image, 0, 0);
  const data = g.getImageData(0, 0, c.width, c.height);
  const d = data.data;
  let n = 0;
  for (let i = 0; i < d.length; i += 4) {
    const hi = Math.max(d[i], d[i + 1], d[i + 2]);
    const lo = Math.min(d[i], d[i + 1], d[i + 2]);
    if (hi <= NO_PHOTO_BLACK && hi - lo <= NO_PHOTO_SPREAD && d[i + 1] - d[i] < 18) {
      d[i + 3] = 0;
      n++;
    }
  }
  if (n < 64) return image;
  g.putImageData(data, 0, 0);
  return c;
}

/**
 * The image faded toward one colour, as a canvas. Open water (dark, more blue and green than red)
 * takes the water colour of the world instead, so the sea outside the city matches the painted water.
 * The water test is a display rule on the photo's colours, not a data layer.
 */
function washed(img, wash, water, fromEastEdge = false) {
  const W = img.naturalWidth || img.width;
  const H = img.naturalHeight || img.height;
  const c = document.createElement('canvas');
  c.width = W;
  c.height = H;
  const g = c.getContext('2d', { willReadFrequently: true });
  g.drawImage(img, 0, 0);
  const data = g.getImageData(0, 0, W, H);
  const d = data.data;
  const a = wash.amount;
  const wc = rgb(wash.color);
  const sea = rgb(water);
  // Wide satellite images: the open sea is everything dark and not red that is connected to the east edge.
  let open = null;
  if (fromEastEdge) {
    open = new Uint8Array(W * H);
    const dark = (k) => {
      const r = d[k * 4];
      const gr = d[k * 4 + 1];
      const b = d[k * 4 + 2];
      return 0.3 * r + 0.59 * gr + 0.11 * b < 140 && b >= r - 6 && gr >= r - 8;
    };
    const stack = [];
    for (let y = 0; y < H; y++) {
      const k = y * W + (W - 1);
      if (dark(k)) {
        open[k] = 1;
        stack.push(k);
      }
    }
    while (stack.length) {
      const k = stack.pop();
      const x = k % W;
      const y = (k - x) / W;
      if (x > 0 && !open[k - 1] && dark(k - 1)) { open[k - 1] = 1; stack.push(k - 1); }
      if (x < W - 1 && !open[k + 1] && dark(k + 1)) { open[k + 1] = 1; stack.push(k + 1); }
      if (y > 0 && !open[k - W] && dark(k - W)) { open[k - W] = 1; stack.push(k - W); }
      if (y < H - 1 && !open[k + W] && dark(k + W)) { open[k + W] = 1; stack.push(k + W); }
    }
  }
  for (let i = 0; i < d.length; i += 4) {
    if (d[i + 3] === 0) continue;
    const r = d[i];
    const gr = d[i + 1];
    const b = d[i + 2];
    const luma = 0.3 * r + 0.59 * gr + 0.11 * b;
    if (open ? open[i >> 2] : b - r > 14 && gr - r > 4 && luma < 150) {
      d[i] = sea[0] * 0.9 + r * 0.1;
      d[i + 1] = sea[1] * 0.9 + gr * 0.1;
      d[i + 2] = sea[2] * 0.9 + b * 0.1;
    } else {
      d[i] = r * (1 - a) + wc[0] * a;
      d[i + 1] = gr * (1 - a) + wc[1] * a;
      d[i + 2] = b * (1 - a) + wc[2] * a;
    }
  }
  g.putImageData(data, 0, 0);
  return c;
}

/** Land-cover shares of a grid, painted with the colours of the world. Cells without data stay transparent. */
function coverCanvas(g, colors, sides = {}) {
  const covers = g.names
    .filter((n) => n.startsWith('land_cover:'))
    .map((n) => ({ band: g.band(n), color: rgb(colors[n.slice('land_cover:'.length)] || PALETTE.ground) }));
  if (!covers.length) return null;
  const base = rgb(PALETTE.ground);
  const small = document.createElement('canvas');
  small.width = g.width;
  small.height = g.height;
  const sctx = small.getContext('2d');
  const img = sctx.createImageData(g.width, g.height);
  const d = img.data;
  const n = g.width * g.height;
  for (let i = 0; i < n; i++) {
    let r = 0;
    let gr = 0;
    let b = 0;
    let w = 0;
    let inside = false;
    for (const c of covers) {
      const s = c.band[i];
      if (!(s >= 0)) continue;
      inside = true;
      r += c.color[0] * s;
      gr += c.color[1] * s;
      b += c.color[2] * s;
      w += s;
    }
    if (!inside) continue;
    if (w < 1) {
      r += base[0] * (1 - w);
      gr += base[1] * (1 - w);
      b += base[2] * (1 - w);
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
  big.width = g.width * COVER_SCALE;
  big.height = g.height * COVER_SCALE;
  const bctx = big.getContext('2d');
  bctx.imageSmoothingEnabled = true;
  bctx.imageSmoothingQuality = 'high';
  bctx.drawImage(small, 0, 0, big.width, big.height);
  // Fade the outer edges of the export rectangle, so the painted ground runs out into the faded photo without a hard line.
  const f = Math.round(big.width * FEATHER);
  const fade = (x0, y0, x1, y1, rect) => {
    const grad = bctx.createLinearGradient(x0, y0, x1, y1);
    grad.addColorStop(0, 'rgba(0,0,0,1)');
    grad.addColorStop(1, 'rgba(0,0,0,0)');
    bctx.fillStyle = grad;
    bctx.fillRect(...rect);
  };
  bctx.globalCompositeOperation = 'destination-out';
  if (sides.w) fade(0, 0, f, 0, [0, 0, f, big.height]);
  if (sides.e) fade(big.width, 0, big.width - f, 0, [big.width - f, 0, f, big.height]);
  if (sides.n) fade(0, 0, 0, f, [0, 0, big.width, f]);
  if (sides.s) fade(0, big.height, 0, big.height - f, [0, big.height - f, big.width, f]);
  bctx.globalCompositeOperation = 'source-over';
  return { image: big, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
}

/** Stable pseudo-random value 0..1. */
function hash(i) {
  const x = Math.sin(i * 127.1 + 311.7) * 43758.5453;
  return x - Math.floor(x);
}

export default {
  id: 'ground',

  async load(ctx) {
    const t0 = performance.now();
    const parts = {}; // milliseconds per step, for the load report
    const lap = (name, since) => { parts[name] = Math.round(performance.now() - since); };
    const index = await ctx.optionalJson(PHOTO.index, null);
    const entries = (index && index.images) || [];
    const fetchPhotos = async (names) => {
      const list = entries.filter((m) => names.includes(m.file.replace(/\.\w+$/, '')));
      const loaded = await Promise.allSettled(list.map((m) => loadImage(ctx.url ? ctx.url(PHOTO.folder + m.file) : '../' + PHOTO.folder + m.file)));
      const out = [];
      list.forEach((m, i) => {
        if (loaded[i].status !== 'fulfilled') return;
        const name = m.file.replace(/\.\w+$/, '');
        out.push({ name, wide: WIDE.includes(name), image: loaded[i].value, bounds: m.bounds_lonlat.slice(), m_per_px: m.m_per_px });
      });
      return out;
    };
    this.photos = [];
    this.washed = [];
    this.photoPieces = [];
    this.sharp = 'no'; // 'no' | 'loading' | 'ready': the sharper photos of the aerial ground

    // The two wide satellite images are always needed: faded, they are the surroundings of the painted
    // ground; as they are, they are the sea and the far land of the aerial ground.
    let t = performance.now();
    const wide = await fetchPhotos(WIDE);
    this.photos.push(...wide);
    this.photoPieces = wide.flatMap((p) => pieces(p.name, p.image, p.bounds));
    lap('wide_photos', t);
    t = performance.now();
    if (WORLD && WORLD.wash) this.washed = wide.flatMap((p) => pieces(p.name, washed(p.image, WORLD.wash, PALETTE.waterBody, true), p.bounds));
    lap('fade_and_sea', t);

    // The sharper photos (8 MB with their processing) are loaded when the aerial ground is first shown:
    // at the start with ?sat=1 or a world whose ground is the photo, else on the first switch (layers()).
    // A world that takes roof colours from the photo needs them at the start as well.
    const roofs = !!(WORLD && WORLD.buildings.roofFromPhoto);
    this.loadSharp = async () => {
      if (this.sharp !== 'no') return;
      this.sharp = 'loading';
      const sharp = await fetchPhotos(SHARP);
      // The aerial survey ends a little offshore: make the empty sea of the sharper photos transparent.
      for (const p of sharp) p.image = withoutEmptySea(p.image, p.bounds);
      sharp.sort((a, b) => b.m_per_px - a.m_per_px); // coarsest first, so the sharpest is drawn on top
      this.photos.push(...sharp);
      this.photoPieces = this.photos.flatMap((p) => pieces(p.name, p.image, p.bounds));
      this.sharp = 'ready';
      if (ctx.requestRender) ctx.requestRender();
    };
    t = performance.now();
    if (SAT_START || roofs) await this.loadSharp();
    lap('sharp_photos', t);

    // Sampler for roof colours (only for a world that asks for it): the sharpest saved photo that covers the point.
    t = performance.now();
    const samplers = !roofs
      ? []
      : this.photos
          .filter((p) => !p.wide)
          .sort((a, b) => a.m_per_px - b.m_per_px)
          .map((p) => {
            const c = document.createElement('canvas');
            const iw = p.image.naturalWidth || p.image.width;
            const ih = p.image.naturalHeight || p.image.height;
            const scale = Math.min(1, 2048 / Math.max(iw, ih));
            c.width = Math.round(iw * scale);
            c.height = Math.round(ih * scale);
            const g = c.getContext('2d', { willReadFrequently: true });
            g.drawImage(p.image, 0, 0, c.width, c.height);
            return { bounds: p.bounds, width: c.width, height: c.height, data: g.getImageData(0, 0, c.width, c.height).data };
          });
    lap('roof_sampler', t);
    ctx.shared.photo = {
      attribution: PHOTO.attribution,
      /** [r, g, b] of the saved photo at a point, or null outside the saved photos (and in worlds that do not sample roofs). */
      sample(lon, lat) {
        for (const s of samplers) {
          const [w, so, e, n] = s.bounds;
          if (lon < w || lon > e || lat < so || lat > n) continue;
          const x = Math.min(s.width - 1, Math.max(0, Math.floor(((lon - w) / (e - w)) * s.width)));
          const y = Math.min(s.height - 1, Math.max(0, Math.floor(((n - lat) / (n - so)) * s.height)));
          const k = (y * s.width + x) * 4;
          return [s.data[k], s.data[k + 1], s.data[k + 2]];
        }
        return null;
      }
    };

    t = performance.now();
    // Painted ground and model trees. For a world with saved files (twin/assets/world/<id>/, written by
    // twin/tools/bake_ground.cjs) the twin only loads two images and one small raster. Without them, or
    // when the colours of the world no longer match the saved ones, it reads the 20 m land cover itself
    // (about 1.4 s); the 100 m grid is the last fallback.
    this.cover = [];
    this.trees = [];
    this.bake = null;
    const baking = ctx.params && ctx.params.get('bake') === 'ground';
    const greens = ['#5faf4c', '#6dbb58', '#55a34a', '#7cc566'].map((h) => rgb(h));
    let treeIndex = 0;
    /** Model trees of one raster of tree-cover shares (0..1), rows from the north-west corner. */
    const addTrees = (share, width, height, west, north, dx, dy) => {
      for (let i = 0; i < width * height; i++) {
        const v = share(i);
        if (!(v > 0.25)) continue;
        const count = Math.max(1, Math.round(v * TREE_MAX_PER_CELL));
        const x = i % width;
        const y = (i - x) / width;
        const lon = west + (x + 0.5) * dx;
        const lat = north - (y + 0.5) * dy;
        for (let j = 0; j < count; j++, treeIndex++) {
          const k = treeIndex;
          this.trees.push({
            position: [lon + (hash(k) - 0.5) * dx * 0.8, lat + (hash(k + 0.5) - 0.5) * dy * 0.8],
            size: 0.75 + 0.5 * hash(k + 0.25),
            color: greens[k % greens.length]
          });
        }
      }
    };
    if (WORLD && WORLD.cover) {
      const folder = `twin/assets/world/${WORLD.id}/`;
      // Only a world that says so has saved files; asking for a missing file would put a 404 in the console.
      const saved = baking || !WORLD.savedGround ? null : await ctx.optionalJson(folder + 'ground.json', null);
      if (saved && saved.cover_colors === JSON.stringify(WORLD.cover) && saved.feather === FEATHER && saved.scale === COVER_SCALE && saved.share_steps === SHARE_STEPS) {
        const url = (f) => (ctx.url ? ctx.url(folder + f) : '../' + folder + f);
        const [covers, rasters] = await Promise.all([
          Promise.all(saved.cover.map((c) => loadImage(url(c.file)))),
          Promise.all((WORLD.trees ? saved.tree_cover : []).map((c) => loadImage(url(c.file))))
        ]);
        saved.cover.forEach((c, i) => this.cover.push(...pieces(`c${i}`, covers[i], c.bounds)));
        rasters.forEach((img, i) => {
          const r = saved.tree_cover[i];
          const c = document.createElement('canvas');
          c.width = r.width;
          c.height = r.height;
          const g = c.getContext('2d', { willReadFrequently: true });
          g.drawImage(img, 0, 0);
          const d = g.getImageData(0, 0, r.width, r.height).data;
          addTrees((k) => d[k * 4] / SHARE_STEPS, r.width, r.height, r.west, r.north, r.dx, r.dy);
        });
        parts.ground_from = 'saved files';
      } else {
        const grids = await Promise.all(COVER_20M.map((src) => ctx.grid(src.path).catch(() => null)));
        if (baking) this.bake = { cover: [], tree_cover: [] };
        grids.forEach((g, i) => {
          // The first grid is the north half, the second the south half; they meet without a fade.
          const c = g && coverCanvas(g, WORLD.cover, { w: true, e: true, n: i === 0, s: i === grids.length - 1 });
          if (!c) return;
          this.cover.push(...pieces(`c${i}`, c.image, c.bounds));
          if (this.bake) this.bake.cover.push({ canvas: c.image, bounds: c.bounds });
        });
        if (!this.cover.length) {
          const g = await ctx.grid(ctx.sources.gridLand.path).catch(() => null);
          const c = g && coverCanvas(g, WORLD.cover);
          if (c) this.cover.push(...pieces('c', c.image, c.bounds));
        }
        for (const g of grids) {
          if (!g || !g.has('land_cover:tree cover')) continue;
          const band = g.band('land_cover:tree cover');
          if (WORLD.trees) addTrees((k) => band[k], g.width, g.height, g.west, g.north, g.dx, g.dy);
          if (this.bake) {
            // Tree-cover share as an 8-bit raster, one pixel per 20 m cell, in steps of 1 / SHARE_STEPS.
            const c = document.createElement('canvas');
            c.width = g.width;
            c.height = g.height;
            const gc = c.getContext('2d');
            const img = gc.createImageData(g.width, g.height);
            for (let k = 0; k < band.length; k++) {
              const v = band[k] > 0 ? Math.round(Math.min(1, band[k]) * SHARE_STEPS) : 0;
              img.data[k * 4] = img.data[k * 4 + 1] = img.data[k * 4 + 2] = v;
              img.data[k * 4 + 3] = 255;
            }
            gc.putImageData(img, 0, 0);
            this.bake.tree_cover.push({ canvas: c, width: g.width, height: g.height, west: g.west, north: g.north, dx: g.dx, dy: g.dy });
          }
        }
        parts.ground_from = '20 m land cover';
      }
    }
    if (this.bake) {
      // ?bake=ground: the files of twin/assets/world/<id>/ as data URLs, collected by twin/tools/bake_ground.cjs.
      const bake = this.bake;
      window.__groundBake = () => ({
        folder: `twin/assets/world/${WORLD.id}/`,
        manifest: {
          world: WORLD.id,
          made_from: COVER_20M.map((src) => src.path),
          call_ids: COVER_20M.map((src) => src.call_id),
          note: 'Saved result of twin/src/layers/ground.js for this world: the painted ground and the tree-cover share of the 20 m land cover. Written by twin/tools/bake_ground.cjs. The twin ignores these files when the colours of the world, the fade or the scale differ.',
          cover_colors: JSON.stringify(WORLD.cover),
          feather: FEATHER,
          scale: COVER_SCALE,
          share_steps: SHARE_STEPS,
          cover: bake.cover.map((c, i) => ({ file: `cover-${i}.webp`, bounds: c.bounds })),
          tree_cover: bake.tree_cover.map((c, i) => ({ file: `tree-cover-${i}.png`, width: c.width, height: c.height, west: c.west, north: c.north, dx: c.dx, dy: c.dy }))
        },
        files: Object.fromEntries([
          ...bake.cover.map((c, i) => [`cover-${i}.webp`, c.canvas.toDataURL('image/webp', 0.92)]),
          ...bake.tree_cover.map((c, i) => [`tree-cover-${i}.png`, c.canvas.toDataURL('image/png')])
        ])
      });
    }
    lap('cover_and_trees', t);
    console.info('[twin] ground ready', JSON.stringify({ photos: this.photos.map((p) => p.name), cover: this.cover.length, trees: this.trees.length, ms: Math.round(performance.now() - t0), parts }));
  },

  layers(state, ctx) {
    const { deck } = ctx;
    const sat = !!state.sat;
    if (sat && this.sharp === 'no') this.loadSharp(); // first switch to the aerial ground: the wide images show until the sharper ones arrive
    const LNGLAT = deck.COORDINATE_SYSTEM.LNGLAT;
    const out = [];
    out.push(
      new deck.SolidPolygonLayer({
        id: 'ground-backdrop',
        data: [{ polygon: BACKDROP }],
        getPolygon: (d) => d.polygon,
        getFillColor: rgb(WORLD ? WORLD.outside : PALETTE.ground),
        material: false,
        shadowEnabled: false
      })
    );
    // The saved photos: faded under the painted ground, full in photo mode.
    for (const p of this.washed) {
      out.push(new deck.BitmapLayer({ id: `ground-washed-${p.name}`, image: p.image, bounds: p.bounds, _imageCoordinateSystem: LNGLAT, visible: !sat, shadowEnabled: false }));
    }
    for (const p of this.photoPieces) {
      out.push(new deck.BitmapLayer({ id: `ground-photo-${p.name}`, image: p.image, bounds: p.bounds, _imageCoordinateSystem: LNGLAT, visible: sat, shadowEnabled: false }));
    }
    if (PHOTO.useTiles) {
      out.push(
        new deck.TileLayer({
          id: 'ground-photo-tiles',
          data: PHOTO.tiles,
          visible: sat,
          minZoom: 12,
          maxZoom: 19,
          tileSize: 256,
          extent: TILE_EXTENT,
          maxRequests: 8,
          refinementStrategy: 'best-available',
          shadowEnabled: false,
          renderSubLayers: (props) => {
            const [[w, s], [e, n]] = props.tile.boundingBox;
            if (props.data && !props.tile.__image) props.tile.__image = tileWithoutEmptySea(props.data, e);
            return new deck.BitmapLayer(props, { data: null, image: props.tile.__image || props.data, bounds: [w, s, e, n], shadowEnabled: false });
          }
        })
      );
    }
    this.cover.forEach((c, i) => {
      out.push(new deck.BitmapLayer({ id: `ground-cover-${i}`, image: c.image, bounds: c.bounds, _imageCoordinateSystem: LNGLAT, visible: !sat, shadowEnabled: false }));
    });
    if (this.trees.length) {
      out.push(
        new deck.ColumnLayer({
          id: 'ground-trees',
          data: this.trees,
          visible: !sat,
          diskResolution: 7,
          radius: TREE_RADIUS_M,
          extruded: true,
          getPosition: (d) => d.position,
          getElevation: (d) => TREE_HEIGHT_M * d.size,
          getFillColor: (d) => d.color,
          material: ctx.style.MATERIAL
        })
      );
    }
    return out;
  },

  legend(state) {
    const sw = (color) => `<span class="sw" style="background:${color}"></span>`;
    if (state.sat) {
      return `${sw('#8a9a7a')}<b>Aerial photo</b> The ground is the orthophoto of the Spanish national aerial survey (PNOA, IGN Spain). ${PHOTO.attribution}. Four images are saved with the twin; with a network, tiles of the same service sharpen them.`;
    }
    return `${sw(PALETTE.green)}<b>Ground</b> The ground shows the land cover shares of each 20 m cell (export_grid ${COVER_20M.map((s) => s.call_id).join(', ')}). Outside the city the aerial photo is shown faded (${PHOTO.attribution}).`;
  }
};
