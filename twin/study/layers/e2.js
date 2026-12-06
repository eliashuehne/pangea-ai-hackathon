/* global deck */
// E2 "Material": every layer looks like what it is. River water is a water surface that darkens with
// depth and stands against the buildings. The coastal zone is sea that has come ashore, drawn with
// water lines and without a depth. The wildfire zone is charred ground with a glowing rim. Heat is a
// warm veil over the whole city. The plan plants the freed land and adds storeys where residents move in.

import { hash } from './data.js';
import { C, art, bitmap, lines, paint, sampler, scaleOf, inside, withAlpha, mix, css, noise, footprints, FLAT, MATERIAL } from './common.js';
import { hazardWords, planWords, networkWords } from './words.js';

const DEPTH_SCALE = 1; // the water stands against the buildings at its modelled depth, true scale
const DEEP_M = 4; // depth at which the water colour is darkest
const SHALLOW = [164, 211, 224];
const DEEP = [22, 86, 156];
const SEA = [150, 196, 230];
const CHAR = [60, 49, 44];
const ASH = [112, 100, 92];
const VEIL = [255, 138, 40];
const USE_GROUND = [null, [228, 220, 180], [180, 215, 154], [212, 214, 162]]; // dune and shore, river meadow, orchard soil
const TREE = [null, [150, 172, 112], [70, 148, 82], [118, 170, 84]];
const CAP = [142, 206, 168];
const clamp01 = (v) => Math.max(0, Math.min(1, v));

function waterArt(D) {
  const f = D.fields.river;
  const g = f.g;
  const m = sampler(f.mask, g.width, g.height);
  const d = sampler(f.depth, g.width, g.height);
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const v = m(fx, fy);
    const a = inside(v);
    if (a <= 0) return;
    const t = Math.pow(clamp01(d(fx, fy) / DEEP_M), 0.7);
    let r = SHALLOW[0] + (DEEP[0] - SHALLOW[0]) * t;
    let gr = SHALLOW[1] + (DEEP[1] - SHALLOW[1]) * t;
    let b = SHALLOW[2] + (DEEP[2] - SHALLOW[2]) * t;
    // ripples: short light streaks that follow a slow noise
    const n = noise(px, py, 24, 1);
    const s = Math.sin((px * 0.5 + py * 0.95) * 0.42 + n * 9);
    const streak = clamp01((s - 0.84) / 0.16) * (0.3 + 0.7 * noise(px, py, 70, 2)) * 0.5;
    // a light rim just inside the shoreline
    const rim = clamp01(1 - (v - 0.4) / 0.2) * 0.55;
    const w = Math.max(streak, rim);
    r += (255 - r) * w;
    gr += (255 - gr) * w;
    b += (255 - b) * w;
    out[0] = r;
    out[1] = gr;
    out[2] = b;
    out[3] = (168 + 78 * t) * a;
  });
}

function seaArt(D) {
  const f = D.fields.coast;
  const g = f.g;
  const m = sampler(f.mask, g.width, g.height);
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const n = noise(px, py, 40, 6) * 10 - 5;
    out[0] = SEA[0] + n;
    out[1] = SEA[1] + n;
    out[2] = SEA[2] + n;
    out[3] = 212 * a;
  });
}

function charArt(D) {
  const f = D.fields.fire;
  const g = f.g;
  const m = sampler(f.mask, g.width, g.height);
  const soft = sampler(f.soft, g.width, g.height);
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const glow = clamp01(1 - (soft(fx, fy) - 0.4) / 0.3);
    const n1 = noise(px, py, 7, 3);
    const n2 = noise(px, py, 36, 4);
    const k = n1 * 0.55 + n2 * 0.45;
    let r = CHAR[0] + (ASH[0] - CHAR[0]) * k;
    let gr = CHAR[1] + (ASH[1] - CHAR[1]) * k;
    let b = CHAR[2] + (ASH[2] - CHAR[2]) * k;
    const e = glow * 0.9;
    r += (232 - r) * e;
    gr += (92 - gr) * e;
    b += (30 - b) * e;
    out[0] = r;
    out[1] = gr;
    out[2] = b;
    out[3] = (176 + 50 * n2 + 30 * glow) * a;
  });
}

function plantedArt(D) {
  const f = D.fields.freed;
  const g = f.g;
  const any = sampler(f.mask, g.width, g.height);
  const use = [null, sampler(f.use[1], g.width, g.height), sampler(f.use[2], g.width, g.height), sampler(f.use[3], g.width, g.height)];
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const a = inside(any(fx, fy));
    if (a <= 0) return;
    const u1 = use[1](fx, fy);
    const u2 = use[2](fx, fy);
    const u3 = use[3](fx, fy);
    const col = USE_GROUND[u1 >= u2 && u1 >= u3 ? 1 : u2 >= u3 ? 2 : 3];
    const n = noise(px, py, 18, 8) * 14 - 7;
    out[0] = col[0] + n;
    out[1] = col[1] + n;
    out[2] = col[2] + n;
    out[3] = 238 * a;
  });
}

/** A low-poly tree crown: two cones base to base. Unit size: radius 1, height 1. */
function crownMesh(sides = 6) {
  const pos = [];
  const nor = [];
  const ring = 0.42;
  for (let i = 0; i < sides; i++) {
    const a0 = (i / sides) * 2 * Math.PI;
    const a1 = ((i + 1) / sides) * 2 * Math.PI;
    const am = (a0 + a1) / 2;
    const p0 = [Math.cos(a0), Math.sin(a0), ring];
    const p1 = [Math.cos(a1), Math.sin(a1), ring];
    pos.push(...p0, ...p1, 0, 0, 1);
    for (let k = 0; k < 3; k++) nor.push(Math.cos(am) * 0.6, Math.sin(am) * 0.6, 0.8);
    pos.push(...p1, ...p0, 0, 0, 0.06);
    for (let k = 0; k < 3; k++) nor.push(Math.cos(am) * 0.75, Math.sin(am) * 0.75, -0.66);
  }
  const n = pos.length / 3;
  return {
    topology: 'triangle-list',
    attributes: { POSITION: { value: new Float32Array(pos), size: 3 }, NORMAL: { value: new Float32Array(nor), size: 3 } },
    indices: { value: Uint32Array.from({ length: n }, (_, i) => i), size: 1 }
  };
}

/** Planting sites on the freed land: scattered trees on river meadow, shrubs on dunes, rows on the fire break. */
function plantSites(D) {
  const g = D.g100;
  const land = D.land;
  const water = land.has('land_cover:permanent water bodies') ? land.band('land_cover:permanent water bodies') : null;
  const out = [];
  for (let i = 0; i < D.freedUse.length; i++) {
    const use = D.freedUse[i];
    if (!use) continue;
    const [lon, lat] = g.center(i);
    if (water) {
      const j = land.index(lon, lat);
      if (j >= 0 && water[j] > 0.4) continue;
    }
    const add = (u, v, r, h, tone) => {
      const c = TREE[use];
      const k = 0.86 + 0.28 * tone;
      out.push({ pos: [lon + (u - 0.5) * g.dx, lat + (v - 0.5) * g.dy, 0], scale: [r, r, h], color: [c[0] * k, c[1] * k, c[2] * k] });
    };
    if (use === 3) {
      // orchard rows: a regular lattice
      for (let a = 0; a < 3; a++) for (let b = 0; b < 3; b++) add((a + 0.5) / 3, (b + 0.5) / 3, 6.5, 9, hash(i * 9 + a * 3 + b, 31));
    } else if (use === 2) {
      // river meadow: loose groups
      const n = 1 + Math.floor(hash(i, 32) * 3);
      for (let k = 0; k < n; k++) add(hash(i * 7 + k, 33), hash(i * 7 + k, 34), 6 + 5 * hash(i * 7 + k, 35), 11 + 8 * hash(i * 7 + k, 36), hash(i * 7 + k, 37));
    } else {
      // dunes: a few low shrubs
      const n = 1 + Math.floor(hash(i, 38) * 3);
      for (let k = 0; k < n; k++) add(hash(i * 5 + k, 39), hash(i * 5 + k, 40), 6 + 3 * hash(i * 5 + k, 41), 4 + 3 * hash(i * 5 + k, 42), hash(i * 5 + k, 43));
    }
  }
  return out;
}

const scaled = (b, k) => b.polygon.map((ring) => ring.map(([x, y]) => [b.lon + (x - b.lon) * k, b.lat + (y - b.lat) * k]));
const raised = (b) => b.polygon.map((ring) => ring.map(([x, y]) => [x, y, b.h]));

export default {
  id: 'E2',
  name: 'Material',

  under(D, S) {
    const out = [];
    const aerial = S.base === 'aerial';
    if (S.mode === 'plan') {
      out.push(bitmap('e2-planted', art('e2-planted', () => plantedArt(D))));
      out.push(footprints('e2-ghosts', D.buildingsZoned, withAlpha(mix(C.ghost, C.white, 0.2), 120), 1));
    }
    if (S.on.heat) {
      out.push(new deck.GeoJsonLayer({ id: 'e2-heat', data: D.boundary, filled: true, stroked: false, getFillColor: withAlpha(VEIL, aerial ? 58 : 44), parameters: FLAT }));
    }
    if (S.on.fire) out.push(bitmap('e2-char', art('e2-char', () => charArt(D))));
    if (S.on.coast) {
      out.push(bitmap('e2-sea', art('e2-sea', () => seaArt(D))));
      D.outlines.coastLines.forEach((segs, i) => out.push(lines(`e2-sea-line-${i}`, segs, [255, 255, 255, 225 - i * 45], 1.5)));
      out.push(lines('e2-sea-edge', D.outlines.coast, [58, 140, 198, 255], 1.8));
    }
    if (S.on.river) {
      out.push(bitmap('e2-water', art('e2-water', () => waterArt(D))));
      out.push(lines('e2-water-edge', D.outlines.river, withAlpha(mix(DEEP, SHALLOW, 0.25), 255), 1.6));
    }
    return out;
  },

  building(b, S) {
    if (S.mode === 'plan') return null;
    const aerial = S.base === 'aerial';
    if (S.on.fire && b.hz & 4) return mix(CHAR, ASH, 0.35 + 0.4 * b.k);
    if (S.on.river && b.hz & 1) return aerial ? [240, 241, 240] : S.on.heat ? [250, 232, 208] : null;
    if (S.on.coast && b.hz & 2) return [222, 232, 240];
    if (S.on.heat && !aerial) return [250, 232, 208]; // the veil lies on the roofs as well
    return null;
  },

  over(D, S) {
    const out = [];
    if (S.on.river && S.mode !== 'plan') {
      // the water stands against each building up to the modelled depth at its place
      const wet = art('e2-wet', () => D.buildings.filter((b) => b.hz & 1 && b.depth > 0.15).map((b) => ({ polygon: scaled(b, 1.035), depth: b.depth })));
      out.push(new deck.SolidPolygonLayer({
        id: 'e2-skirts',
        data: wet,
        extruded: true,
        getPolygon: (d) => d.polygon,
        getElevation: (d) => d.depth * DEPTH_SCALE,
        getFillColor: (d) => withAlpha(mix(SHALLOW, DEEP, Math.pow(clamp01(d.depth / DEEP_M), 0.7)), 235),
        material: false
      }));
    }
    if (S.mode === 'plan') {
      const sites = art('e2-sites', () => plantSites(D));
      out.push(new deck.SimpleMeshLayer({
        id: 'e2-trees',
        data: sites,
        mesh: art('e2-crown', () => crownMesh()),
        getPosition: (s) => s.pos,
        getScale: (s) => s.scale,
        getColor: (s) => s.color,
        material: { ambient: 0.6, diffuse: 0.55, shininess: 4, specularColor: [10, 20, 10] }
      }));
      if (S.change) {
        const grown = art('e2-grown', () => D.buildingsSafe.filter((b) => b.extra > 0.5).map((b) => ({ polygon: raised(b), extra: b.extra })));
        out.push(new deck.SolidPolygonLayer({
          id: 'e2-caps',
          data: grown,
          extruded: true,
          getPolygon: (d) => d.polygon,
          getElevation: (d) => d.extra,
          getFillColor: CAP,
          material: MATERIAL
        }));
        out.push(new deck.ArcLayer({
          id: 'e2-flows',
          data: D.majorFlows,
          getSourcePosition: (f) => [f.from[0], f.from[1], 0],
          getTargetPosition: (f) => [f.to[0], f.to[1], 0],
          getSourceColor: [255, 255, 255, 170],
          getTargetColor: withAlpha(mix(C.plan, C.ink, 0.15), 235),
          getWidth: (f) => 1 + 3.5 * Math.sqrt(f.residents / D.residentsMax),
          widthUnits: 'pixels',
          getHeight: 0.14
        }));
      }
    }
    if (S.network) {
      const w = (e) => 6 + 28 * Math.sqrt(e.rel);
      const path = (id, data, getPath, color, width, min, flat = true) =>
        new deck.PathLayer({ id, data, getPath, getColor: color, getWidth: width, widthUnits: 'meters', widthMinPixels: min, capRounded: true, jointRounded: true, parameters: flat ? FLAT : {} });
      // the network as a paved band, the crossing as a deck on piers above the water
      out.push(path('e2-net-edge', D.edges, (e) => e.path, withAlpha(mix(C.net, C.ink, 0.2), 255), (e) => w(e) + 6, 3));
      out.push(path('e2-net', D.edges, (e) => e.path, mix(C.net, C.white, 0.62), w, 1.6));
      out.push(new deck.ColumnLayer({
        id: 'e2-piers',
        data: D.crossings.flatMap((x) => x.piers),
        getPosition: (p) => p.position,
        getElevation: (p) => p.top,
        radius: 4.5,
        diskResolution: 8,
        extruded: true,
        getFillColor: [214, 208, 216],
        material: MATERIAL
      }));
      out.push(path('e2-deck-edge', D.crossings, (x) => x.raised, withAlpha(mix(C.net, C.ink, 0.2), 255), 36, 7, false));
      out.push(path('e2-deck', D.crossings, (x) => x.raised.map((p) => [p[0], p[1], p[2] + 0.6]), [250, 247, 252, 255], 26, 5, false));
    }
    return out;
  },

  legend(D, S) {
    const rows = [];
    if (S.on.river) rows.push({ sw: { kind: 'grad', colors: [css(SHALLOW), css(mix(SHALLOW, DEEP, 0.55)), css(DEEP)], edge: css(mix(DEEP, SHALLOW, 0.25)) }, ...hazardWords(D, S, 'river', 'darker water is deeper') });
    if (S.on.coast) rows.push({ sw: { kind: 'waves', color: '#ffffff', edge: 'rgb(58,140,198)', bg: css(SEA) }, ...hazardWords(D, S, 'coast', 'zone without depth') });
    if (S.on.fire) rows.push({ sw: { kind: 'fill', color: css(mix(CHAR, ASH, 0.4)), edge: 'rgb(232,92,30)', lw: 4 }, ...hazardWords(D, S, 'fire') });
    if (S.on.heat) rows.push({ sw: { kind: 'fill', color: css(VEIL, 0.3), edge: null }, ...hazardWords(D, S, 'heat') });
    if (S.change) {
      const p = planWords(D);
      rows.push({ sw: { kind: 'dots', color: css(TREE[2]), edge: null, bg: css(USE_GROUND[2]) }, label: 'Freed land, planted', note: p.freed });
      rows.push({ sw: { kind: 'box', color: css(CAP), side: css(C.white), edge: null }, label: 'Added storeys', note: 'where residents move in · the height is a display assumption' });
      rows.push({ sw: { kind: 'line', color: '#ffffff', to: css(mix(C.plan, C.ink, 0.15)), casing: 'rgba(120,130,140,0.35)', width: 4, arc: true }, label: 'Largest moves', note: p.moves });
    }
    if (S.network) {
      rows.push({ sw: { kind: 'line', color: css(mix(C.net, C.white, 0.62)), casing: css(mix(C.net, C.ink, 0.2)), width: 7 }, label: 'Living network', note: 'width follows the share of trips' });
      rows.push({ sw: { kind: 'line', color: '#faf7fc', casing: css(mix(C.net, C.ink, 0.2)), width: 11 }, label: 'Crossing on piers above the water', note: networkWords(D).crossings });
    }
    return rows;
  }
};
