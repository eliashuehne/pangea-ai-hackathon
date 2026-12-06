import * as THREE from 'three';
import { createPhotoTiles } from './tiles.js';

// ---------- data ----------
export async function loadData(needSat, needSharp = false) {
  const j = (u) => fetch(u).then((r) => { if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); });
  const [meta, buildings, roads, trees, grids, ortho] = await Promise.all([
    j('/city/meta.json'), j('/city/buildings.json'), j('/city/roads.json'), j('/city/trees.json'), j('/city/grids.json'), j('/ortho/ortho.json')
  ]);
  const data = { meta, buildings, roads, trees, grids, ortho, tex: {} };
  const names = needSat || needSharp ? [...WIDE_PHOTOS, ...SHARP_PHOTOS] : WIDE_PHOTOS;
  await Promise.all(names.map((n) => loadOrtho(data, n)));
  return data;
}

// Wide satellite images (surroundings, always loaded) and sharper aerial photos (aerial ground only).
export const WIDE_PHOTOS = ['far', 'context'];
export const SHARP_PHOTOS = ['city', 'core', 'oldtown'];

export function loadOrtho(data, name) {
  if (data.tex[name]) return Promise.resolve(data.tex[name]);
  return new THREE.TextureLoader().loadAsync('/ortho/' + name + '.jpg').then((t) => {
    t.colorSpace = THREE.SRGBColorSpace;
    t.anisotropy = 8;
    data.tex[name] = t;
    return t;
  });
}

/** The map view state {longitude, latitude, zoom, pitch, bearing} of a camera that looks at `target` (inverse of viewToCamera). */
export function cameraToView(position, target, frame, H) {
  const o = frame.origin;
  const dx = position.x - target.x, dy = position.y - target.y, dz = position.z - target.z;
  const d = Math.hypot(dx, dy, dz);
  const latitude = o.lat + -target.z / o.m_per_deg_lat;
  const longitude = o.lon + target.x / o.m_per_deg_lon;
  const pitch = Math.acos(Math.max(-1, Math.min(1, dy / d))) * 180 / Math.PI;
  const bearing = Math.atan2(-dx, dz) * 180 / Math.PI;
  const mpp = d / (1.5 * H);
  const zoom = Math.log2(40075016.686 * Math.cos(latitude * Math.PI / 180) / (512 * mpp));
  return { longitude, latitude, zoom, pitch, bearing };
}

export function viewToCamera(v, frame, H) {
  const o = frame.origin;
  const tx = (v.longitude - o.lon) * o.m_per_deg_lon;
  const ty = (v.latitude - o.lat) * o.m_per_deg_lat;
  const mpp = 40075016.686 * Math.cos(v.latitude * Math.PI / 180) / (512 * Math.pow(2, v.zoom));
  const d = 1.5 * H * mpp;
  const p = v.pitch * Math.PI / 180, b = v.bearing * Math.PI / 180;
  const T = [tx, 0, -ty];
  const pos = [T[0] - d * Math.sin(p) * Math.sin(b), d * Math.cos(p), T[2] + d * Math.sin(p) * Math.cos(b)];
  return { T, pos, d };
}

const hash = (i) => (Math.imul(i + 1, 2654435761) >>> 8);
const lin = (hex) => { const c = new THREE.Color(hex); return [c.r, c.g, c.b]; };
const b8 = (v) => Math.max(0, Math.min(255, Math.round(v * 255)));

// ---------- roof colours from the aerial photo ----------
/**
 * Returns (x, y) -> [r, g, b] (0..255) of the sharpest saved aerial photo at a point of the local
 * frame, or null where no photo is loaded. The photos are read at up to 2048 pixels per side.
 */
function roofSampler(data, frame) {
  const sources = [];
  for (const name of ['oldtown', 'core', 'city']) {
    const tex = data.tex[name];
    const info = data.ortho.images.find((i) => i.file === name + '.jpg');
    if (!tex || !info) continue;
    const img = tex.image;
    const scale = Math.min(1, 2048 / Math.max(img.naturalWidth || img.width, img.naturalHeight || img.height));
    const c = document.createElement('canvas');
    c.width = Math.round((img.naturalWidth || img.width) * scale);
    c.height = Math.round((img.naturalHeight || img.height) * scale);
    const ctx = c.getContext('2d', { willReadFrequently: true });
    ctx.drawImage(img, 0, 0, c.width, c.height);
    const [w, s, e, n] = info.bounds_lonlat;
    sources.push({
      d: ctx.getImageData(0, 0, c.width, c.height).data, W: c.width, H: c.height,
      x0: (w - frame.lon) * frame.m_per_deg_lon, x1: (e - frame.lon) * frame.m_per_deg_lon,
      y0: (s - frame.lat) * frame.m_per_deg_lat, y1: (n - frame.lat) * frame.m_per_deg_lat
    });
  }
  if (!sources.length) return null;
  return (x, y) => {
    for (const s of sources) {
      if (x < s.x0 || x > s.x1 || y < s.y0 || y > s.y1) continue;
      const px = Math.min(s.W - 1, Math.max(0, Math.floor(((x - s.x0) / (s.x1 - s.x0)) * s.W)));
      const py = Math.min(s.H - 1, Math.max(0, Math.floor(((s.y1 - y) / (s.y1 - s.y0)) * s.H)));
      const k = (py * s.W + px) * 4;
      return [s.d[k], s.d[k + 1], s.d[k + 2]];
    }
    return null;
  };
}

/**
 * Which roof group the photo shows at a building: 'tile' (warm red-brown), 'light' (bright, little
 * colour) or 'plain'. Dark pixels (shadow, trees) give null, then the height rule decides.
 * A display rule on the photo's colours; the thresholds are in looks.js (buildings.photo).
 */
function roofGroup(c, P) {
  const [r, g, b] = c;
  const luma = 0.3 * r + 0.59 * g + 0.11 * b;
  if (luma < P.minLuma) return null;
  if (r - b >= P.tileRedOverBlue && r - g >= P.tileRedOverGreen) return 'tile';
  if (luma >= P.lightLuma && Math.max(r, g, b) - Math.min(r, g, b) <= P.lightSpread) return 'light';
  return 'plain';
}

// ---------- buildings ----------
function buildBuildings(list, L, roofAt) {
  const B = L.buildings;
  const N = list.length;
  const lens = new Int32Array(N);
  let nV = 0, nI = 0;
  for (let i = 0; i < N; i++) {
    const b = list[i];
    let n = (b.length - 1) >> 1;
    if (n > 1 && b[1] === b[1 + 2 * (n - 1)] && b[2] === b[2 + 2 * (n - 1)]) n--;
    if (n < 3) { lens[i] = 0; continue; }
    lens[i] = n;
    nV += 5 * n;
    nI += 6 * n + 3 * (n - 2);
  }
  const pos = new Float32Array(nV * 3);
  const nor = new Int8Array(nV * 3);
  const col = new Uint8Array(nV * 3);
  const idx = new Uint32Array(nI);
  const wall = lin(B.wall).map(b8);
  const wallBase = lin(B.wall).map((v) => b8(v * (1 - B.wallBaseDarken)));
  const low = B.roofLow.map((h) => lin(h).map(b8));
  const mid = B.roofMid.map((h) => lin(h).map(b8));
  const high = lin(B.roofHigh).map(b8);
  const pool = [];
  let v = 0, k = 0;
  for (let i = 0; i < N; i++) {
    const n = lens[i];
    if (!n) continue;
    const b = list[i];
    const h = b[0];
    // signed area (x east, y north): positive = counter clockwise
    let area = 0;
    for (let a = 0; a < n; a++) {
      const c = (a + 1) % n;
      area += b[1 + 2 * a] * b[2 + 2 * c] - b[1 + 2 * c] * b[2 + 2 * a];
    }
    const ccw = area > 0;
    // walls
    for (let a = 0; a < n; a++) {
      const i0 = ccw ? a : n - 1 - a;
      const i1 = ccw ? (a + 1) % n : (n - 1 - a + n - 1) % n;
      const x0 = b[1 + 2 * i0], y0 = b[2 + 2 * i0], x1 = b[1 + 2 * i1], y1 = b[2 + 2 * i1];
      const dx = x1 - x0, dy = y1 - y0;
      const len = Math.hypot(dx, dy) || 1;
      const nx = Math.round(dy / len * 127), nz = Math.round(dx / len * 127);
      const p = v * 3;
      pos[p] = x0; pos[p + 1] = 0; pos[p + 2] = -y0;
      pos[p + 3] = x1; pos[p + 4] = 0; pos[p + 5] = -y1;
      pos[p + 6] = x1; pos[p + 7] = h; pos[p + 8] = -y1;
      pos[p + 9] = x0; pos[p + 10] = h; pos[p + 11] = -y0;
      for (let q = 0; q < 4; q++) {
        nor[p + q * 3] = nx; nor[p + q * 3 + 2] = nz;
        const c = q < 2 ? wallBase : wall;
        col[p + q * 3] = c[0]; col[p + q * 3 + 1] = c[1]; col[p + q * 3 + 2] = c[2];
      }
      idx[k++] = v; idx[k++] = v + 1; idx[k++] = v + 2;
      idx[k++] = v; idx[k++] = v + 2; idx[k++] = v + 3;
      v += 4;
    }
    // roof
    const hs = hash(i);
    let rc = h < B.lowMax ? low[hs % low.length] : h <= B.midMax ? mid[hs % mid.length] : high;
    if (roofAt) {
      // Roof group from the aerial photo at the footprint's centre, drawn in the colours of the look.
      let cx = 0, cy = 0;
      for (let a = 0; a < n; a++) { cx += b[1 + 2 * a]; cy += b[2 + 2 * a]; }
      const c = roofAt(cx / n, cy / n);
      const group = c ? roofGroup(c, B.photo) : null;
      if (group === 'tile') rc = low[hs % low.length];
      else if (group === 'light') rc = high;
      else if (group === 'plain') rc = mid[hs % mid.length];
    }
    const contour = new Array(n);
    for (let a = 0; a < n; a++) {
      const pt = pool[a] || (pool[a] = new THREE.Vector2());
      pt.set(b[1 + 2 * a], b[2 + 2 * a]);
      contour[a] = pt;
      const p = (v + a) * 3;
      pos[p] = pt.x; pos[p + 1] = h; pos[p + 2] = -pt.y;
      nor[p + 1] = 127;
      col[p] = rc[0]; col[p + 1] = rc[1]; col[p + 2] = rc[2];
    }
    let tris;
    if (n === 3) tris = [[0, 1, 2]];
    else { try { tris = THREE.ShapeUtils.triangulateShape(contour, []); } catch (e) { tris = []; } }
    for (let t = 0; t < tris.length; t++) {
      const f = tris[t];
      const ax = b[1 + 2 * f[0]], ay = b[2 + 2 * f[0]];
      const cr = (b[1 + 2 * f[1]] - ax) * (b[2 + 2 * f[2]] - ay) - (b[2 + 2 * f[1]] - ay) * (b[1 + 2 * f[2]] - ax);
      if (cr >= 0) { idx[k++] = v + f[0]; idx[k++] = v + f[1]; idx[k++] = v + f[2]; }
      else { idx[k++] = v + f[0]; idx[k++] = v + f[2]; idx[k++] = v + f[1]; }
    }
    v += n;
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  g.setAttribute('normal', new THREE.BufferAttribute(nor, 3, true));
  g.setAttribute('color', new THREE.BufferAttribute(col, 3, true));
  g.setIndex(new THREE.BufferAttribute(idx.subarray(0, k), 1));
  g.computeBoundingSphere();
  const m = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: B.roughness, metalness: 0 });
  const mesh = new THREE.Mesh(g, m);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

// ---------- ribbons (roads, waterways) ----------
// items: [{ pts, off, width, color:[r,g,b] linear }]
function buildRibbons(items, ext) {
  let segs = 0;
  for (const it of items) segs += Math.max(0, ((it.pts.length - it.off) >> 1) - 1);
  const pos = new Float32Array(segs * 12);
  const nor = new Float32Array(segs * 12);
  const col = new Float32Array(segs * 12);
  const idx = new Uint32Array(segs * 6);
  let v = 0, k = 0;
  for (const it of items) {
    const a = it.pts, o = it.off, n = (a.length - o) >> 1, hw = it.width / 2, e = it.width * ext, c = it.color;
    for (let s = 0; s < n - 1; s++) {
      const x0 = a[o + 2 * s], y0 = a[o + 2 * s + 1], x1 = a[o + 2 * s + 2], y1 = a[o + 2 * s + 3];
      let dx = x1 - x0, dy = y1 - y0;
      const len = Math.hypot(dx, dy);
      if (len < 1e-4 || (it.maxSeg && len > it.maxSeg)) continue;
      dx /= len; dy /= len;
      const nx = -dy * hw, ny = dx * hw;
      const sx = x0 - dx * e, sy = y0 - dy * e, ex = x1 + dx * e, ey = y1 + dy * e;
      const p = v * 3;
      pos[p] = sx + nx; pos[p + 2] = -(sy + ny);
      pos[p + 3] = sx - nx; pos[p + 5] = -(sy - ny);
      pos[p + 6] = ex - nx; pos[p + 8] = -(ey - ny);
      pos[p + 9] = ex + nx; pos[p + 11] = -(ey + ny);
      for (let q = 0; q < 4; q++) {
        nor[p + q * 3 + 1] = 1;
        col[p + q * 3] = c[0]; col[p + q * 3 + 1] = c[1]; col[p + q * 3 + 2] = c[2];
      }
      idx[k++] = v; idx[k++] = v + 1; idx[k++] = v + 2;
      idx[k++] = v; idx[k++] = v + 2; idx[k++] = v + 3;
      v += 4;
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(pos.subarray(0, v * 3), 3));
  g.setAttribute('normal', new THREE.BufferAttribute(nor.subarray(0, v * 3), 3));
  g.setAttribute('color', new THREE.BufferAttribute(col.subarray(0, v * 3), 3));
  g.setIndex(new THREE.BufferAttribute(idx.subarray(0, k), 1));
  g.computeBoundingSphere();
  return g;
}

// ---------- grids ----------
function decodeGrid(g) {
  const bin = atob(g.data);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function upscaleCanvas(w, h, rgba, scale, edgeFade) {
  const small = document.createElement('canvas');
  small.width = w; small.height = h;
  small.getContext('2d').putImageData(new ImageData(rgba, w, h), 0, 0);
  const big = document.createElement('canvas');
  big.width = w * scale; big.height = h * scale;
  const ctx = big.getContext('2d');
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(small, 0, 0, big.width, big.height);
  if (edgeFade) {
    // soft border so the painted ground has no hard rectangular edge
    ctx.globalCompositeOperation = 'destination-in';
    const f = edgeFade * big.width;
    for (const horizontal of [true, false]) {
      const len = horizontal ? big.width : big.height;
      const gr = horizontal ? ctx.createLinearGradient(0, 0, len, 0) : ctx.createLinearGradient(0, 0, 0, len);
      gr.addColorStop(0, 'rgba(0,0,0,0)');
      gr.addColorStop(f / len, 'rgba(0,0,0,1)');
      gr.addColorStop(1 - f / len, 'rgba(0,0,0,1)');
      gr.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = gr;
      ctx.fillRect(0, 0, big.width, big.height);
    }
    ctx.globalCompositeOperation = 'source-over';
  }
  const t = new THREE.CanvasTexture(big);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

const srgb = (hex) => { const n = parseInt(hex.slice(1), 16); return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; };

function coverTexture(grids, L) {
  const cover = grids.find((g) => g.key === 'cover');
  const water = grids.find((g) => g.key === 'water');
  const cd = decodeGrid(cover), wd = water ? decodeGrid(water) : null;
  const classes = cover.encoding.classes;
  const pal = classes.map((name) => (L.ground.cover[name] ? srgb(L.ground.cover[name]) : null));
  const wc = srgb(L.ground.water);
  const n = cover.width * cover.height;
  const rgba = new Uint8ClampedArray(n * 4);
  // The two halves of the export meet in the middle of the grid. A single row without a class
  // there showed as a thin pale line across the sea, so such a cell takes the class to its north.
  const W = cover.width;
  for (let i = W; i < n - W; i++) {
    if (!pal[cd[i]] && pal[cd[i - W]] && pal[cd[i + W]]) cd[i] = cd[i - W];
  }
  for (let i = 0; i < n; i++) {
    const p = pal[cd[i]];
    if (!p) continue;
    const s = wd ? wd[i] / 255 : 0;
    rgba[i * 4] = p[0] + (wc[0] - p[0]) * s;
    rgba[i * 4 + 1] = p[1] + (wc[1] - p[1]) * s;
    rgba[i * 4 + 2] = p[2] + (wc[2] - p[2]) * s;
    rgba[i * 4 + 3] = 255;
  }
  return { tex: upscaleCanvas(cover.width, cover.height, rgba, L.ground.upscale, L.ground.edgeFade), extent: cover.extent };
}

function floodTexture(grids, key, F, scale) {
  const g = grids.find((x) => x.key === key);
  if (!g) return null;
  const d = decodeGrid(g);
  const c = srgb(F.color);
  const n = g.width * g.height;
  const rgba = new Uint8ClampedArray(n * 4);
  const sc = (g.encoding && g.encoding.scale) || 0.05;
  for (let i = 0; i < n; i++) {
    rgba[i * 4] = c[0]; rgba[i * 4 + 1] = c[1]; rgba[i * 4 + 2] = c[2];
    if (d[i] > 0) rgba[i * 4 + 3] = 255 * Math.min(F.alphaMax, F.alphaMin + d[i] * sc * F.alphaPerM);
  }
  return { tex: upscaleCanvas(g.width, g.height, rgba, scale), extent: g.extent };
}

// ---------- open sea in the wide satellite images ----------
// The wide images show the sea only near the coast (dark, nearly grey). Farther out they hold no
// data: white, and flat grey at the east edge of the widest image. Open sea is every pixel that is
// water or "no data" and connected to the east edge. This is a display rule on the photo's colours.
const SEA = { lumaMax: 125, spreadMax: 22, redOverGreen: 6, emptySpread: 10 };
function seaKind(r, g, b) {
  const hi = Math.max(r, g, b), lo = Math.min(r, g, b);
  const luma = 0.3 * r + 0.59 * g + 0.11 * b;
  if (luma < SEA.lumaMax) return hi - lo <= SEA.spreadMax && r <= g + SEA.redOverGreen ? 1 : 0; // water near the coast
  return hi - lo <= SEA.emptySpread ? 2 : 0; // no data (white or flat grey) and the blurred rim around it
}

/** Open-sea mask of a wide image and the mean colour of its real sea pixels. */
function openSea(d, W, H) {
  const kind = new Uint8Array(W * H);
  for (let i = 0, k = 0; k < W * H; i += 4, k++) kind[k] = seaKind(d[i], d[i + 1], d[i + 2]);
  const open = new Uint8Array(W * H);
  const stack = [];
  for (let y = 0; y < H; y++) {
    const k = y * W + W - 1;
    if (kind[k]) { open[k] = 1; stack.push(k); }
  }
  while (stack.length) {
    const k = stack.pop();
    const x = k % W;
    if (x > 0 && !open[k - 1] && kind[k - 1]) { open[k - 1] = 1; stack.push(k - 1); }
    if (x < W - 1 && !open[k + 1] && kind[k + 1]) { open[k + 1] = 1; stack.push(k + 1); }
    if (k >= W && !open[k - W] && kind[k - W]) { open[k - W] = 1; stack.push(k - W); }
    if (k < W * (H - 1) && !open[k + W] && kind[k + W]) { open[k + W] = 1; stack.push(k + W); }
  }
  let r = 0, g = 0, b = 0, c = 0;
  for (let k = 0; k < W * H; k++) {
    if (open[k] && kind[k] === 1) { r += d[k * 4]; g += d[k * 4 + 1]; b += d[k * 4 + 2]; c++; }
  }
  return { open, kind, mean: c ? [r / c, g / c, b / c] : [86, 92, 88] };
}

/**
 * A wide image prepared for one ground.
 *   'map'     land faded toward the wash colour, open sea in the water colour of the look
 *   'aerial'  land as photographed, open sea in one dark sea colour (the wide images show the sea
 *             only near the coast, and there in a flat grey-green)
 */
function widePhotoTexture(image, mode, L) {
  const W = image.naturalWidth || image.width, H = image.naturalHeight || image.height;
  const c = document.createElement('canvas');
  c.width = W; c.height = H;
  const ctx = c.getContext('2d', { willReadFrequently: true });
  ctx.drawImage(image, 0, 0);
  const data = ctx.getImageData(0, 0, W, H);
  const d = data.data;
  const { open, mean } = openSea(d, W, H);
  const a = L.ground.wash.amount;
  const wash = srgb(L.ground.wash.color);
  const water = srgb(L.ground.water);
  const deep = L.ground.aerialSea ? srgb(L.ground.aerialSea) : mean;
  for (let k = 0, i = 0; k < W * H; k++, i += 4) {
    if (mode === 'map') {
      if (open[k]) { d[i] = water[0]; d[i + 1] = water[1]; d[i + 2] = water[2]; }
      else { d[i] += (wash[0] - d[i]) * a; d[i + 1] += (wash[1] - d[i + 1]) * a; d[i + 2] += (wash[2] - d[i + 2]) * a; }
    } else if (open[k]) {
      d[i] = deep[0]; d[i + 1] = deep[1]; d[i + 2] = deep[2];
    }
  }
  ctx.putImageData(data, 0, 0);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function groundPlane(extent, material, order, y = 0) {
  const [x0, y0, x1, y1] = extent;
  const g = new THREE.PlaneGeometry(x1 - x0, y1 - y0);
  g.rotateX(-Math.PI / 2);
  const m = new THREE.Mesh(g, material);
  m.position.set((x0 + x1) / 2, y, -(y0 + y1) / 2);
  m.renderOrder = order;
  m.receiveShadow = true;
  return m;
}

// All ground layers are drawn in a fixed order without writing depth, then one
// invisible plane writes the ground depth. That rules out z-fighting at any distance.
const groundMat = (opts) => new THREE.MeshStandardMaterial({ roughness: 1, metalness: 0, transparent: true, depthWrite: false, ...opts });

// ---------- world ----------
export function createWorld(data, L, sources = {}) {
  const t0 = performance.now();
  const group = new THREE.Group();
  const frame = data.meta.frame.origin;
  // A photo on the ground: soft borders, and for the sharper photos the white "no photo" sea east of
  // seaU made transparent (the aerial survey ends a little offshore), so the wide image below shows the sea.
  // The test is "bright and without colour", with a soft threshold, so the blurred rim of the white area goes too.
  const photoMat = (tex, fade, seaU) => {
    const m = groundMat({ map: tex });
    m.onBeforeCompile = (sh) => {
      sh.uniforms.uFade = { value: Math.max(1e-5, fade || 0) };
      sh.uniforms.uSeaU = { value: seaU == null ? 2 : seaU };
      sh.fragmentShader = sh.fragmentShader
        .replace('void main() {', 'uniform float uFade;\nuniform float uSeaU;\nvoid main() {')
        .replace('#include <map_fragment>', '#include <map_fragment>\n\tif ( vMapUv.x > uSeaU ) {\n\t\tfloat lo = min( min( diffuseColor.r, diffuseColor.g ), diffuseColor.b );\n\t\tfloat hi = max( max( diffuseColor.r, diffuseColor.g ), diffuseColor.b );\n\t\tdiffuseColor.a *= 1.0 - smoothstep( 0.30, 0.62, lo ) * ( 1.0 - smoothstep( 0.05, 0.10, hi - lo ) );\n\t}\n\tdiffuseColor.a *= smoothstep( 0.0, uFade, vMapUv.x ) * smoothstep( 0.0, uFade, 1.0 - vMapUv.x ) * smoothstep( 0.0, uFade, vMapUv.y ) * smoothstep( 0.0, uFade, 1.0 - vMapUv.y );');
    };
    return m;
  };
  const photoInfo = (name) => data.ortho.images.find((i) => i.file === name + '.jpg');
  const photoExtent = (name) => {
    const [w, s, e, n] = photoInfo(name).bounds_lonlat;
    return [(w - frame.lon) * frame.m_per_deg_lon, (s - frame.lat) * frame.m_per_deg_lat, (e - frame.lon) * frame.m_per_deg_lon, (n - frame.lat) * frame.m_per_deg_lat];
  };

  // base far below every layer in draw order: no empty edge anywhere
  const base = groundPlane([-4e6, -4e6, 4e6, 4e6], groundMat({ color: L.ground.base }), -31);
  base.receiveShadow = false;
  group.add(base);

  const photos = {};
  const order = { far: -30, context: -29, city: -28, core: -27, oldtown: -26 };
  // Wide images: one texture per ground ('map' with the painted sea, 'aerial' as photographed), made when first needed.
  const wide = {};
  for (const name of WIDE_PHOTOS) {
    if (!data.tex[name] || !photoInfo(name)) continue;
    wide[name] = { map: widePhotoTexture(data.tex[name].image, 'map', L), aerial: null };
    photos[name] = groundPlane(photoExtent(name), photoMat(wide[name].map, L.ground.photoFade[name]), order[name]);
    photos[name].receiveShadow = false;
    group.add(photos[name]);
  }
  // Sharper photos: only on the aerial ground.
  const addPhoto = (name) => {
    if (photos[name] || !data.tex[name] || !photoInfo(name)) return;
    const [w, , e] = photoInfo(name).bounds_lonlat;
    photos[name] = groundPlane(photoExtent(name), photoMat(data.tex[name], L.ground.photoFade[name], (L.ground.seaLon - w) / (e - w)), order[name]);
    group.add(photos[name]);
  };

  const cov = coverTexture(data.grids.grids, L);
  const cover = groundPlane(cov.extent, groundMat({ map: cov.tex }), -20);
  group.add(cover);

  const R = L.roads;
  const wwCol = lin(L.ground.water);
  const waterways = new THREE.Mesh(
    buildRibbons(data.roads.waterways.map((pts) => ({ pts, off: 0, width: R.waterwayWidth, color: wwCol })), R.endExtend),
    groundMat({ vertexColors: true })
  );
  waterways.renderOrder = -19;
  waterways.receiveShadow = true;
  group.add(waterways);

  const minor = lin(R.minor), major = lin(R.major);
  const items = [];
  const classes = data.roads.classes;
  for (let pass = 0; pass < 2; pass++) {
    for (const r of data.roads.roads) {
      const c = r[0];
      if (R.skip.includes(c)) continue;
      const isMajor = c <= R.majorMaxClass;
      if ((pass === 1) !== isMajor) continue;
      items.push({ pts: r, off: 1, width: classes[c].width_m, color: isMajor ? major : minor, maxSeg: isMajor ? 0 : R.maxSegment });
    }
  }
  const roads = new THREE.Mesh(buildRibbons(items, R.endExtend), groundMat({ vertexColors: true }));
  roads.renderOrder = -18;
  roads.receiveShadow = true;
  group.add(roads);

  // invisible plane that writes the ground depth (for occlusion, AO and the flood surface)
  const depthMat = new THREE.MeshBasicMaterial({ colorWrite: false, transparent: true, depthWrite: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 2 });
  const depthPlane = groundPlane([-4e6, -4e6, 4e6, 4e6], depthMat, -10);
  depthPlane.receiveShadow = false;
  group.add(depthPlane);

  const tB = performance.now();
  const roofAt = L.buildings.roofFrom === 'photo' ? roofSampler(data, frame) : null;
  const buildings = buildBuildings(data.buildings.buildings, L, roofAt);
  group.add(buildings);
  const buildMs = performance.now() - tB;

  // trees
  // One instanced mesh per ground cell of T.chunk_m metres, so three.js draws only the cells in view.
  // Inside a cell the trees are in a fixed shuffled order: drawing the first part of a cell thins it
  // evenly. Cells far from the camera draw only a share of their trees (see world.update).
  const T = L.trees;
  const src = data.trees.trees;
  const ico = new THREE.IcosahedronGeometry(1, 0);
  const treeMat = new THREE.MeshStandardMaterial({ roughness: 1, metalness: 0, flatShading: true });
  const greens = T.colors.map(lin);
  const cells = new Map();
  for (let i = 0; i < src.length; i += T.every) {
    const t = src[i];
    const key = Math.floor(t[0] / T.chunk_m) + ',' + Math.floor(t[1] / T.chunk_m);
    let list = cells.get(key);
    if (!list) cells.set(key, (list = []));
    list.push(i);
  }
  const trees = new THREE.Group();
  const treeChunks = [];
  for (const list of cells.values()) {
    list.sort((a, b) => hash(a * 7 + 3) - hash(b * 7 + 3));
    const n = list.length;
    const mesh = new THREE.InstancedMesh(ico, treeMat, n);
    const tm = mesh.instanceMatrix.array;
    const tcol = new Float32Array(n * 3);
    let cx = 0, cz = 0;
    for (let j = 0; j < n; j++) {
      const i = list[j];
      const t = src[i], h = t[2] || 6, r = h * T.radius, hs = hash(i);
      const a = (hs % 628) / 100, c = Math.cos(a), s = Math.sin(a);
      const o = j * 16;
      tm[o] = c * r; tm[o + 2] = -s * r; tm[o + 5] = r * 1.12; tm[o + 8] = s * r; tm[o + 10] = c * r;
      tm[o + 12] = t[0]; tm[o + 13] = h * T.center; tm[o + 14] = -t[1]; tm[o + 15] = 1;
      const g = greens[(hs >> 10) % greens.length];
      tcol[j * 3] = g[0]; tcol[j * 3 + 1] = g[1]; tcol[j * 3 + 2] = g[2];
      cx += t[0]; cz -= t[1];
    }
    mesh.instanceColor = new THREE.InstancedBufferAttribute(tcol, 3);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.computeBoundingSphere(); // from all instances, before any thinning
    trees.add(mesh);
    treeChunks.push({ mesh, n, center: new THREE.Vector3(cx / n, 0, cz / n) });
  }
  group.add(trees);

  // flood
  const floods = {};
  for (const [mode, key] of [['river', 'flood_river'], ['coast', 'flood_coast']]) {
    const f = floodTexture(data.grids.grids, key, L.flood[mode], L.flood.upscale);
    if (!f) continue;
    const m = new THREE.MeshStandardMaterial({ map: f.tex, transparent: true, depthWrite: false, roughness: 0.55, metalness: 0 });
    const mesh = groundPlane(f.extent, m, 5, L.flood.height);
    mesh.visible = false;
    floods[mode] = mesh;
    group.add(mesh);
  }

  // sky dome with vertex colours
  const sg = new THREE.SphereGeometry(1, 24, 180);
  const sp = sg.attributes.position;
  const sc = new Float32Array(sp.count * 3);
  const hz = new THREE.Color(L.sky.horizon), zn = new THREE.Color(L.sky.zenith), tmp = new THREE.Color();
  for (let i = 0; i < sp.count; i++) {
    const y = sp.getY(i);
    const f = y <= 0 ? 0 : 1 - Math.exp(-y * 9);
    tmp.copy(hz).lerp(zn, f);
    sc[i * 3] = tmp.r; sc[i * 3 + 1] = tmp.g; sc[i * 3 + 2] = tmp.b;
  }
  sg.setAttribute('color', new THREE.BufferAttribute(sc, 3));
  const sky = new THREE.Mesh(sg, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.BackSide, fog: false, depthWrite: false, depthTest: false, toneMapped: false }));
  sky.renderOrder = -100;
  sky.frustumCulled = false;
  group.add(sky);

  // light
  const S = L.light;
  const az = S.sun.azimuthDeg * Math.PI / 180, el = S.sun.elevationDeg * Math.PI / 180;
  const sunDir = new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), -Math.cos(az) * Math.cos(el));
  const sun = new THREE.DirectionalLight(S.sun.color, S.sun.intensity);
  sun.castShadow = true;
  sun.shadow.mapSize.set(S.shadow.mapSize, S.shadow.mapSize);
  sun.shadow.radius = S.shadow.radius;
  sun.shadow.bias = S.shadow.bias;
  sun.shadow.autoUpdate = false;
  group.add(sun);
  group.add(sun.target);
  const hemi = new THREE.HemisphereLight(S.hemi.sky, S.hemi.ground, S.hemi.intensity);
  group.add(hemi);

  // Aerial photo tiles for close views on the aerial ground (optional, needs a network).
  const tiles = sources.photoTiles ? createPhotoTiles({ origin: frame, source: sources.photoTiles, seaLon: L.ground.seaLon }) : null;
  if (tiles) group.add(tiles.group);

  let lastKey = '';
  const world = {
    group, buildMs, totalMs: performance.now() - t0, sat: false,
    setSat(on) {
      world.sat = on;
      for (const name of WIDE_PHOTOS) {
        if (!wide[name]) continue;
        if (on && !wide[name].aerial) wide[name].aerial = widePhotoTexture(data.tex[name].image, 'aerial', L);
        photos[name].material.map = on ? wide[name].aerial : wide[name].map;
        photos[name].material.needsUpdate = true;
      }
      for (const name of SHARP_PHOTOS) {
        if (on) addPhoto(name);
        if (photos[name]) photos[name].visible = on;
      }
      cover.visible = !on;
      roads.visible = !on;
      waterways.visible = !on;
    },
    setFlood(mode) {
      for (const k in floods) floods[k].visible = k === mode;
    },
    tiles,
    trees: { chunks: treeChunks, total: treeChunks.reduce((a, c) => a + c.n, 0) },
    update(camera, target, d, viewportHeight = 1080, dt = 0.016) {
      if (tiles) tiles.update({ target, distance: d, fovDeg: camera.fov, viewportHeight, on: world.sat, dt });
      // Far cells draw a share of their trees: all up to T.thinNear_m from the camera, T.farShare from T.thinFar_m on.
      for (const c of treeChunks) {
        const dist = camera.position.distanceTo(c.center);
        const k = THREE.MathUtils.smoothstep(dist, T.thinNear_m, T.thinFar_m);
        const count = Math.max(1, Math.round(c.n * (1 - (1 - T.farShare) * k)));
        if (c.mesh.count !== count) c.mesh.count = count;
      }
      sky.position.copy(camera.position);
      sky.scale.setScalar(camera.far * 0.5);
      const side = Math.min(S.shadow.max, Math.max(S.shadow.min, S.shadow.sideFactor * d));
      const texel = side / S.shadow.mapSize;
      // snap the centre to shadow texels so the shadow does not crawl while panning
      const snap = texel * 8;
      const cx = Math.round(target.x / snap) * snap, cz = Math.round(target.z / snap) * snap;
      const key = cx + '|' + cz + '|' + side.toFixed(1);
      if (key === lastKey) return;
      lastKey = key;
      const dl = 0.75 * side + 400;
      sun.target.position.set(cx, 0, cz);
      sun.position.set(cx, 0, cz).addScaledVector(sunDir, dl);
      sun.target.updateMatrixWorld();
      const c = sun.shadow.camera;
      c.left = -side / 2; c.right = side / 2; c.top = side / 2; c.bottom = -side / 2;
      c.near = 1; c.far = 1.5 * side + 500;
      c.updateProjectionMatrix();
      sun.shadow.normalBias = texel * S.shadow.normalBiasTexels;
      sun.shadow.needsUpdate = true;
    }
  };
  return world;
}
