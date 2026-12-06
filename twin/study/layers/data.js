// Shared data for the three looks of the layer-language study.
// It reads the same files as the twin (twin/src/core/sources.js) and prepares them once:
// buildings with their zone flags, smooth zone outlines, one dot per 100 residents, the moves of the plan,
// the network and the land the plan frees. Nothing here decides how a layer looks.

import { SOURCES } from '../../src/core/sources.js';

// ---- display assumptions (named in the legend or on click)
export const PEOPLE_PER_DOT = 100; // one dot stands for this many residents
export const DEPTH_BREAKS_M = [1, 3]; // class limits of the river depth
export const CROSSING_LIFT_M = 6; // a crossing is drawn this far above the deepest water on its route (as in layers/network.js)
const FLOOR_M = 3; // height rule of layers/city.js
const DEFAULT_M = 9;
const BLOCK_CELLS = 10; // a block of plan/moves.json is 10 x 10 cells of the 100 m grid
const ZONE_LEVEL = 0.4; // an outline follows this level of the smoothed cell mask; single isolated cells drop out
const USE_PRIORITY = ['flood_coast', 'flood_river', 'wildfire']; // plan/freed_land_uses.json, fallback_priority
export const FLOOR_AREA_PER_RESIDENT_M2 = 30; // display assumption for the added height of buildings that take residents in
export const MAJOR_FLOW_SHARE = 0.5; // the largest moves that together carry this share of the moving residents are drawn

export const HZ = { river: 1, coast: 2, fire: 4 };
export const USES = ['coast', 'river', 'fire']; // freed land: 1 tidal shoreline and dune park, 2 floodable river park, 3 irrigated fire break

/** Deterministic 0..1 from an integer (murmur3 finalizer). */
export function hash(i, salt = 0) {
  let h = ((i | 0) + Math.imul(salt + 1, 0x9e3779b1)) | 0;
  h = Math.imul(h ^ (h >>> 16), 0x85ebca6b);
  h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

/** Metres per screen pixel at a deck.gl zoom (512 px tiles) at the latitude of Valencia. */
export const metresPerPixel = (zoom, lat = 39.47) => (78271.517 * Math.cos((lat * Math.PI) / 180)) / Math.pow(2, zoom);

/** Binomial blur of a cell field. NaN counts as 0. */
export function blur(src, W, H, passes = 1) {
  const a = new Float32Array(W * H);
  for (let i = 0; i < a.length; i++) a[i] = src[i] > 0 ? src[i] : 0;
  const b = new Float32Array(W * H);
  for (let p = 0; p < passes; p++) {
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = y * W + x;
        b[i] = ((x > 0 ? a[i - 1] : a[i]) + 2 * a[i] + (x < W - 1 ? a[i + 1] : a[i])) / 4;
      }
    }
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = y * W + x;
        a[i] = ((y > 0 ? b[i - W] : b[i]) + 2 * b[i] + (y < H - 1 ? b[i + W] : b[i])) / 4;
      }
    }
  }
  return a;
}

/** Bilinear sampler of a cell field in cell coordinates (0 = centre of the first cell). 0 outside. */
export function sampler(f, W, H) {
  return (fx, fy) => {
    const x0 = Math.floor(fx);
    const y0 = Math.floor(fy);
    const tx = fx - x0;
    const ty = fy - y0;
    const v = (x, y) => (x < 0 || y < 0 || x >= W || y >= H ? 0 : f[y * W + x]);
    return (v(x0, y0) * (1 - tx) + v(x0 + 1, y0) * tx) * (1 - ty) + (v(x0, y0 + 1) * (1 - tx) + v(x0 + 1, y0 + 1) * tx) * ty;
  };
}

/** Marching squares: line segments where the field crosses `level`, as [{a: [lon, lat], b: [lon, lat]}]. */
export function contour(f, g, level) {
  const { width: W, height: H } = g;
  const out = [];
  const v = (x, y) => (x < 0 || y < 0 || x >= W || y >= H ? 0 : f[y * W + x]);
  const lon = (x) => g.west + (x + 0.5) * g.dx;
  const lat = (y) => g.north - (y + 0.5) * g.dy;
  for (let y = -1; y < H; y++) {
    for (let x = -1; x < W; x++) {
      const a = v(x, y);
      const b = v(x + 1, y);
      const c = v(x + 1, y + 1);
      const d = v(x, y + 1);
      const idx = (a >= level ? 8 : 0) | (b >= level ? 4 : 0) | (c >= level ? 2 : 0) | (d >= level ? 1 : 0);
      if (idx === 0 || idx === 15) continue;
      const t = (p, q) => (level - p) / (q - p);
      const top = () => [lon(x + t(a, b)), lat(y)];
      const right = () => [lon(x + 1), lat(y + t(b, c))];
      const bottom = () => [lon(x + t(d, c)), lat(y + 1)];
      const left = () => [lon(x), lat(y + t(a, d))];
      const seg = (p, q) => out.push({ a: p, b: q });
      switch (idx) {
        case 1: case 14: seg(left(), bottom()); break;
        case 2: case 13: seg(bottom(), right()); break;
        case 3: case 12: seg(left(), right()); break;
        case 4: case 11: seg(top(), right()); break;
        case 5: seg(left(), top()); seg(bottom(), right()); break;
        case 6: case 9: seg(top(), bottom()); break;
        case 7: case 8: seg(left(), top()); break;
        case 10: seg(left(), bottom()); seg(top(), right()); break;
        default: break;
      }
    }
  }
  return out;
}

/**
 * Paints a canvas over a grid, `scale` pixels per cell side. fn(fx, fy, px, py, out) writes
 * out[0..3] (rgba 0..255); fx, fy are cell coordinates for sampler(). Returns {image, bounds} for a BitmapLayer.
 */
export function paint(g, scale, fn) {
  const W = g.width * scale;
  const H = g.height * scale;
  const cv = document.createElement('canvas');
  cv.width = W;
  cv.height = H;
  const c2 = cv.getContext('2d');
  const img = c2.createImageData(W, H);
  const d = img.data;
  const out = [0, 0, 0, 0];
  for (let py = 0; py < H; py++) {
    const fy = (py + 0.5) / scale - 0.5;
    for (let px = 0; px < W; px++) {
      out[3] = 0;
      fn((px + 0.5) / scale - 0.5, fy, px, py, out);
      if (out[3] > 0) {
        const k = (py * W + px) * 4;
        d[k] = out[0];
        d[k + 1] = out[1];
        d[k + 2] = out[2];
        d[k + 3] = out[3];
      }
    }
  }
  c2.putImageData(img, 0, 0);
  return { image: cv, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
}

const metres = (a, b) => {
  const la = ((a[1] + b[1]) / 2) * (Math.PI / 180);
  return Math.hypot((b[0] - a[0]) * 111320 * Math.cos(la), (b[1] - a[1]) * 110574);
};
const pad2 = (n) => String(n).padStart(2, '0');

export async function loadData(io, log = () => {}) {
  const t0 = performance.now();
  const [g100, g50, land, heights, boundaryFile, numbersDoc, tour, bjson, roadsFc, districtsFc, freedFc, moves, edgesFc, crossingsFc, sitesFc] = await Promise.all([
    io.grid(SOURCES.grid100.path),
    io.grid(SOURCES.grid50.path),
    io.grid(SOURCES.gridLand.path),
    io.grid(SOURCES.gridHeight.path).catch(() => null),
    io.json(SOURCES.boundary.path),
    io.json(SOURCES.numbers.path),
    io.json('twin/tour/tour.json'),
    io.json(SOURCES.buildings.path),
    io.json(SOURCES.roads.path),
    io.json(SOURCES.districts.path),
    io.json(SOURCES.freedLand.path),
    io.json(SOURCES.moves.path),
    io.json(SOURCES.networkEdges.path),
    io.json(SOURCES.networkCrossings.path),
    io.json(SOURCES.systemSites.path)
  ]);
  log(`fetched ${Math.round(performance.now() - t0)} ms`);

  // ---- numbers: only verified registry entries reach a legend
  const registry = new Map((numbersDoc.numbers || []).map((n) => [n.id, n]));
  const number = (id) => {
    const n = registry.get(id);
    if (!n || !n.verified || !Number.isFinite(n.value)) return null;
    return n;
  };

  // ---- the 100 m grid: zones, people, plan
  const W = g100.width;
  const H = g100.height;
  const N = W * H;
  const zr = g100.band('flood_river:in_zone');
  const zc = g100.band('flood_coast');
  const zf = g100.band('wildfire:in_zone');
  const pop = g100.band('population');
  const hzOfCell = new Uint8Array(N);
  for (let i = 0; i < N; i++) hzOfCell[i] = (zr[i] > 0 ? HZ.river : 0) | (zc[i] > 0 ? HZ.coast : 0) | (zf[i] > 0 ? HZ.fire : 0);

  const cellsOfRect = (ring) => {
    let w = Infinity;
    let e = -Infinity;
    let s = Infinity;
    let n = -Infinity;
    for (const [x, y] of ring) {
      if (x < w) w = x;
      if (x > e) e = x;
      if (y < s) s = y;
      if (y > n) n = y;
    }
    const x0 = Math.max(0, Math.round((w - g100.west) / g100.dx));
    const x1 = Math.min(W - 1, Math.round((e - g100.west) / g100.dx) - 1);
    const y0 = Math.max(0, Math.round((g100.north - n) / g100.dy));
    const y1 = Math.min(H - 1, Math.round((g100.north - s) / g100.dy) - 1);
    const out = [];
    for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) out.push(y * W + x);
    return out;
  };

  // districts: residents moving in, spread over the cells of the district
  const intake = new Float32Array(N);
  let intakeMax = 0;
  for (const f of districtsFc.features) {
    const moved = Number(f.properties.residents_moved_in) || 0;
    if (!(moved > 0)) continue;
    const cells = [];
    for (const poly of f.geometry.coordinates) cells.push(...cellsOfRect(poly[0]));
    for (const c of cells) intake[c] = moved / cells.length;
    intakeMax = Math.max(intakeMax, moved / cells.length);
  }
  // freed land: one use per cell, by the priority the plan documents for areas under several hazards
  const freedUse = new Uint8Array(N);
  for (const f of freedFc.features) {
    const hz = f.properties.hazards || [];
    const first = USE_PRIORITY.findIndex((h) => hz.includes(h));
    if (first < 0) continue;
    for (const poly of f.geometry.coordinates) for (const c of cellsOfRect(poly[0])) freedUse[c] = first + 1;
  }

  // ---- city systems (systems/sites.geojson): cells and shapes by kind
  const inRing = (x, y, ring) => {
    let inside = false;
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
      const [xi, yi] = ring[i];
      const [xj, yj] = ring[j];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  };
  /** Cells of the 100 m grid whose centre lies inside a polygon. */
  const cellsOfPolygon = (poly) => {
    const ring = poly[0];
    let w = Infinity;
    let e = -Infinity;
    let so = Infinity;
    let no = -Infinity;
    for (const [x, y] of ring) {
      if (x < w) w = x;
      if (x > e) e = x;
      if (y < so) so = y;
      if (y > no) no = y;
    }
    const out = [];
    const x0 = Math.max(0, Math.floor((w - g100.west) / g100.dx));
    const x1 = Math.min(W - 1, Math.floor((e - g100.west) / g100.dx));
    const y0 = Math.max(0, Math.floor((g100.north - no) / g100.dy));
    const y1 = Math.min(H - 1, Math.floor((g100.north - so) / g100.dy));
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        const cx = g100.west + (x + 0.5) * g100.dx;
        const cy = g100.north - (y + 0.5) * g100.dy;
        if (inRing(cx, cy, ring) && !poly.slice(1).some((hole) => inRing(cx, cy, hole))) out.push(y * W + x);
      }
    }
    return out;
  };
  const pvCell = new Uint8Array(N); // cells with solar on roofs
  const spotCell = new Uint8Array(N); // cells of a heat spot
  const groundPvBin = new Float32Array(N);
  const spotBin = new Float32Array(N);
  const TREE_SPACING_M = 28; // display assumption: one tree symbol every 28 m along a tree row
  const sys = { wetlands: [], treeRows: [], treeDots: [], transit: [], demand: [], substations: [], shelters: [], counts: {} };
  for (const f of sitesFc.features || []) {
    const g = f.geometry;
    if (!g) continue;
    const p = f.properties || {};
    const kind = p.kind;
    sys.counts[kind] = (sys.counts[kind] || 0) + 1;
    const polys = g.type === 'MultiPolygon' ? g.coordinates : g.type === 'Polygon' ? [g.coordinates] : [];
    const paths = g.type === 'MultiLineString' ? g.coordinates : g.type === 'LineString' ? [g.coordinates] : [];
    if (kind === 'rooftop_pv') for (const poly of polys) for (const c of cellsOfPolygon(poly)) pvCell[c] = 1;
    else if (kind === 'ground_pv') for (const poly of polys) for (const c of cellsOfPolygon(poly)) groundPvBin[c] = 1;
    else if (kind === 'heat_spot') {
      for (const poly of polys) for (const c of cellsOfPolygon(poly)) {
        spotCell[c] = 1;
        spotBin[c] = 1;
      }
    } else if (kind === 'wetland') for (const poly of polys) sys.wetlands.push({ polygon: poly });
    else if (kind === 'tree_row') {
      for (const path of paths) {
        sys.treeRows.push(path);
        let carry = 0;
        for (let i = 1; i < path.length; i++) {
          const len = metres(path[i - 1], path[i]);
          for (let d = TREE_SPACING_M - carry; d <= len; d += TREE_SPACING_M) {
            const t = d / len;
            sys.treeDots.push([path[i - 1][0] + (path[i][0] - path[i - 1][0]) * t, path[i - 1][1] + (path[i][1] - path[i - 1][1]) * t]);
          }
          carry = (carry + len) % TREE_SPACING_M;
        }
      }
    } else if (kind === 'crossing') for (const path of paths) sys.transit.push({ path, mode: p.mode });
    else if (kind === 'demand_point' && g.type === 'Point') sys.demand.push(g.coordinates);
    else if ((kind === 'substation_new' || kind === 'substation_today') && g.type === 'Point') sys.substations.push({ position: g.coordinates, kind, inZone: !!p.in_zone });
    else if ((kind === 'new_shelter' || kind === 'existing_building') && g.type === 'Point') sys.shelters.push({ position: g.coordinates, kind, z: 12 });
  }

  // ---- buildings
  const hc = heights && heights.has('building_height_100m') ? heights.band('building_height_100m') : null;
  const built = g100.has('built_surface') ? g100.band('built_surface') : null;
  const d50 = g50.band('flood_river');
  const z50 = g50.band('flood_river:in_zone');
  const blockOf = (lon, lat) => `${pad2(Math.floor((lon - g100.west) / g100.dx / BLOCK_CELLS))}-${pad2(Math.floor((g100.north - lat) / g100.dy / BLOCK_CELLS))}`;
  const buildings = [];
  const cellBuildings = new Map();
  const blockZoned = new Map();
  const blockReceiving = new Map();
  const blockAny = new Map();
  const push = (map, key, v) => {
    const list = map.get(key);
    if (list) list.push(v);
    else map.set(key, [v]);
  };
  for (const f of bjson.features) {
    const geom = f.geometry;
    if (!geom) continue;
    const polys = geom.type === 'Polygon' ? [geom.coordinates] : geom.type === 'MultiPolygon' ? geom.coordinates : [];
    const p = f.properties || {};
    for (const polygon of polys) {
      const ring = polygon[0];
      if (!ring || ring.length < 4) continue;
      let sx = 0;
      let sy = 0;
      for (let k = 0; k < ring.length - 1; k++) {
        sx += ring[k][0];
        sy += ring[k][1];
      }
      const lon = sx / (ring.length - 1);
      const lat = sy / (ring.length - 1);
      const cell = g100.index(lon, lat);
      let h = p.height_m > 0 ? p.height_m : p.num_floors > 0 ? p.num_floors * FLOOR_M : 0;
      if (!(h > 0)) {
        const v = hc ? hc[heights.index(lon, lat)] : NaN;
        h = v > 0 ? v : DEFAULT_M;
      }
      const i5 = g50.index(lon, lat);
      const b = {
        polygon,
        h,
        lon,
        lat,
        cell,
        hz: cell >= 0 ? hzOfCell[cell] : 0,
        intake: cell >= 0 ? intake[cell] : 0,
        depth: i5 >= 0 && z50[i5] > 0 && d50[i5] > 0 ? d50[i5] : 0,
        k: hash(buildings.length, 9)
      };
      // added height where residents move in: their floor area on the built footprint of the cell, in storeys of FLOOR_M
      b.extra = b.intake > 0 ? Math.min(24, ((b.intake * FLOOR_AREA_PER_RESIDENT_M2) / Math.max(1500, built && built[cell] > 0 ? built[cell] : 1500)) * FLOOR_M) : 0;
      b.pv = cell >= 0 && pvCell[cell] === 1;
      b.spot = cell >= 0 && spotCell[cell] === 1;
      const id = buildings.length;
      buildings.push(b);
      if (cell >= 0) push(cellBuildings, cell, id);
      const block = blockOf(lon, lat);
      push(blockAny, block, id);
      if (b.hz) push(blockZoned, block, id);
      else if (b.intake > 0) push(blockReceiving, block, id);
    }
  }
  for (const sh of sys.shelters) {
    const c = g100.index(sh.position[0], sh.position[1]);
    if (c < 0) continue;
    let best = null;
    let bestD = 90; // metres
    for (let oy = -1; oy <= 1; oy++) {
      for (let ox = -1; ox <= 1; ox++) {
        const list = cellBuildings.get(c + oy * W + ox);
        if (!list) continue;
        for (const id of list) {
          const b = buildings[id];
          const d = metres(sh.position, [b.lon, b.lat]);
          if (d < bestD) {
            bestD = d;
            best = b;
          }
        }
      }
    }
    if (best) {
      best.shelter = sh.kind;
      sh.z = best.h;
      sh.position = [best.lon, best.lat];
    }
  }
  log(`buildings ${buildings.length}, ${Math.round(performance.now() - t0)} ms`);

  // ---- people: one dot per PEOPLE_PER_DOT residents, on a roof in the cell when the cell has a building.
  // A dot counts for a zone with the probability of the cell's share in that zone, so the dots of a zone
  // add up to the residents the grid counts there.
  const people = [];
  for (let i = 0; i < N; i++) {
    const p = pop[i];
    if (!(p > 0)) continue;
    const n = Math.floor(p / PEOPLE_PER_DOT + hash(i, 1));
    if (!n) continue;
    const list = cellBuildings.get(i);
    const [clon, clat] = g100.center(i);
    for (let k = 0; k < n; k++) {
      const u = hash(i * 31 + k, 2);
      let pos;
      if (list) {
        const b = buildings[list[Math.floor(hash(i * 17 + k, 3) * list.length)]];
        pos = [b.lon + (hash(i * 5 + k, 6) - 0.5) * 0.00012, b.lat + (hash(i * 3 + k, 7) - 0.5) * 0.0001, b.h + 3];
      } else {
        pos = [clon + (hash(i * 13 + k, 4) - 0.5) * g100.dx * 0.8, clat + (hash(i * 11 + k, 5) - 0.5) * g100.dy * 0.8, 3];
      }
      people.push({ pos, hz: (u < zr[i] ? HZ.river : 0) | (u < zc[i] ? HZ.coast : 0) | (u < zf[i] ? HZ.fire : 0) });
    }
  }

  // ---- moves of the plan: block to block, and one dot per PEOPLE_PER_DOT residents from a building
  // in a zone to a building in a receiving district
  const blockCentre = (key) => {
    const m = /^(\d+)-(\d+)$/.exec(String(key));
    return m ? [g100.west + (Number(m[1]) + 0.5) * BLOCK_CELLS * g100.dx, g100.north - (Number(m[2]) + 0.5) * BLOCK_CELLS * g100.dy] : null;
  };
  const pick = (list, r) => buildings[list[Math.floor(r * list.length)]];
  const meanOf = (list) => {
    if (!list || !list.length) return null;
    let x = 0;
    let y = 0;
    for (const id of list) {
      x += buildings[id].lon;
      y += buildings[id].lat;
    }
    return [x / list.length, y / list.length];
  };
  const flows = [];
  const movers = [];
  let residentsMax = 0;
  (moves || []).forEach((m, mi) => {
    const fromC = blockCentre(m.from_block);
    const toC = blockCentre(m.to_block);
    if (!fromC || !toC) return;
    const zoned = blockZoned.get(m.from_block) || blockAny.get(m.from_block);
    const recv = blockReceiving.get(m.to_block) || blockAny.get(m.to_block);
    const from = meanOf(blockZoned.get(m.from_block)) || fromC;
    const to = meanOf(blockReceiving.get(m.to_block)) || toC;
    let hz = 0;
    if (blockZoned.get(m.from_block)) for (const id of blockZoned.get(m.from_block)) hz |= buildings[id].hz;
    flows.push({ from, to, residents: m.residents, hz, same: m.from_block === m.to_block, dist: metres(from, to) });
    residentsMax = Math.max(residentsMax, m.residents);
    const n = Math.floor(m.residents / PEOPLE_PER_DOT + hash(mi, 21));
    for (let k = 0; k < n; k++) {
      const a = zoned ? pick(zoned, hash(mi * 37 + k, 22)) : null;
      const b = recv ? pick(recv, hash(mi * 41 + k, 23)) : null;
      const j = (s) => (hash(mi * 7 + k, s) - 0.5) * 0.0002;
      movers.push({
        from: a ? [a.lon + j(24), a.lat + j(25), 3] : [fromC[0] + j(24) * 20, fromC[1] + j(25) * 20, 3],
        to: b ? [b.lon + j(26), b.lat + j(27), b.h + 3] : [toC[0] + j(26) * 20, toC[1] + j(27) * 20, 3],
        hz: a ? a.hz : hz
      });
    }
  });

  // the largest moves between different places that together carry MAJOR_FLOW_SHARE of the moving residents
  const far = flows.filter((f) => f.dist > 250).sort((a, b) => b.residents - a.residents);
  const farTotal = far.reduce((n, f) => n + f.residents, 0);
  const majorFlows = [];
  let acc = 0;
  for (const f of far) {
    if (acc >= farTotal * MAJOR_FLOW_SHARE) break;
    majorFlows.push(f);
    acc += f.residents;
  }

  // ---- zone fields and outlines
  const n50 = g50.width * g50.height;
  const riverBin = new Float32Array(n50);
  const riverDepthRaw = new Float32Array(n50);
  const c50 = g50.band('flood_coast');
  const coastBin = new Float32Array(n50);
  let depthMax = 0;
  for (let i = 0; i < n50; i++) {
    if (z50[i] > 0 && d50[i] > 0) {
      riverBin[i] = 1;
      riverDepthRaw[i] = d50[i];
      if (d50[i] > depthMax) depthMax = d50[i];
    }
    if (c50[i] > 0) coastBin[i] = 1;
  }
  const fireBin = new Float32Array(N);
  const freedBin = [new Float32Array(N), new Float32Array(N), new Float32Array(N), new Float32Array(N)]; // any, coast, river, fire
  const intakeBin = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    if (zf[i] > 0) fireBin[i] = 1;
    if (freedUse[i]) {
      freedBin[0][i] = 1;
      freedBin[freedUse[i]][i] = 1;
    }
    if (intake[i] > 0) intakeBin[i] = 1;
  }
  const fields = {
    river: { g: g50, mask: blur(riverBin, g50.width, g50.height), depth: blur(riverDepthRaw, g50.width, g50.height), depthMax },
    coast: { g: g50, mask: blur(coastBin, g50.width, g50.height), soft: blur(coastBin, g50.width, g50.height, 6) },
    fire: { g: g100, mask: blur(fireBin, W, H), soft: blur(fireBin, W, H, 3) },
    freed: { g: g100, mask: blur(freedBin[0], W, H), use: [null, blur(freedBin[1], W, H), blur(freedBin[2], W, H), blur(freedBin[3], W, H)], cellUse: freedUse },
    intake: { g: g100, mask: blur(intakeBin, W, H), value: blur(intake, W, H), max: intakeMax }
  };
  const outlines = {
    river: contour(fields.river.mask, g50, ZONE_LEVEL),
    riverDepth: DEPTH_BREAKS_M.map((m) => contour(fields.river.depth, g50, m)),
    coast: contour(fields.coast.mask, g50, ZONE_LEVEL),
    coastLines: [0.62, 0.78, 0.9].map((l) => contour(fields.coast.soft, g50, l)),
    fire: contour(fields.fire.mask, g100, ZONE_LEVEL),
    freed: contour(fields.freed.mask, g100, ZONE_LEVEL),
    intake: contour(fields.intake.mask, g100, ZONE_LEVEL)
  };
  fields.groundPv = { g: g100, mask: blur(groundPvBin, W, H) };
  fields.heatSpot = { g: g100, mask: blur(spotBin, W, H) };
  outlines.groundPv = contour(fields.groundPv.mask, g100, ZONE_LEVEL);
  outlines.heatSpot = contour(fields.heatSpot.mask, g100, ZONE_LEVEL);
  log(`fields ${Math.round(performance.now() - t0)} ms`);

  // ---- streets of the stand-in ground
  const MAJOR = new Set(['motorway', 'trunk', 'primary', 'secondary']);
  const MINOR = new Set(['residential', 'unclassified', 'living_street', 'tertiary']);
  const roads = { major: [], minor: [] };
  for (const f of roadsFc.features) {
    if (!f.geometry || f.geometry.type !== 'LineString') continue;
    const cls = f.properties && f.properties.class;
    if (MAJOR.has(cls)) roads.major.push(f.geometry.coordinates);
    else if (MINOR.has(cls)) roads.minor.push(f.geometry.coordinates);
  }

  // ---- sea of the stand-in ground: east of the easternmost city cell of each row (the coast faces east).
  // The toolkit exports no coastline, so this is a stand-in until the world session supplies the real ground.
  const east = new Float32Array(H).fill(-1);
  for (let y = 0; y < H; y++) for (let x = W - 1; x >= 0; x--) if (!Number.isNaN(pop[y * W + x])) { east[y] = x + 1; break; }
  const env = new Float32Array(H);
  for (let y = 0; y < H; y++) {
    let m = -1;
    for (let k = Math.max(0, y - 14); k <= Math.min(H - 1, y + 14); k++) if (east[k] > m) m = east[k];
    env[y] = m;
  }
  const sea = [];
  const lonAt = (x) => g100.west + x * g100.dx;
  const latAt = (y) => g100.north - y * g100.dy;
  sea.push([lonAt(env[0]) - 0.05, latAt(0) + 0.5]);
  for (let y = 0; y < H; y += 2) {
    let s = 0;
    let n = 0;
    for (let k = Math.max(0, y - 6); k <= Math.min(H - 1, y + 6); k++) {
      s += env[k];
      n++;
    }
    sea.push([lonAt(s / n), latAt(y)]);
  }
  sea.push([lonAt(env[H - 1]) + 0.05, latAt(H) - 0.5], [0.6, latAt(H) - 0.5], [0.6, latAt(0) + 0.5]);

  // ---- network
  let flowMax = 0;
  const edges = edgesFc.features
    .filter((f) => f.geometry && f.geometry.type === 'LineString')
    .map((f) => {
      const flow = Math.max(0, Math.min(1, f.properties.flow || 0));
      if (flow > flowMax) flowMax = flow;
      return { path: f.geometry.coordinates, flow, crossing: f.properties.crossing || null };
    });
  for (const e of edges) e.rel = e.flow / (flowMax || 1);
  const crossings = crossingsFc.features
    .filter((f) => f.geometry && f.geometry.type === 'LineString')
    .map((f) => {
      const c = f.geometry.coordinates;
      const p = f.properties || {};
      const top = (p.depth_max_m || 0) + CROSSING_LIFT_M;
      const cum = [0];
      for (let i = 1; i < c.length; i++) cum.push(cum[i - 1] + metres(c[i - 1], c[i]));
      const total = cum[cum.length - 1] || 1;
      const raised = c.map((pt, i) => {
        const u = cum[i] / total;
        const ramp = u <= 0.15 ? u / 0.15 : u >= 0.85 ? (1 - u) / 0.15 : 1;
        return [pt[0], pt[1], top * Math.sin((Math.PI / 2) * ramp)];
      });
      // piers every 60 m along the level part
      const piers = [];
      for (let i = 1; i < c.length; i++) {
        const u = cum[i] / total;
        if (u > 0.15 && u < 0.85 && Math.floor(cum[i] / 60) !== Math.floor(cum[i - 1] / 60)) piers.push({ position: [c[i][0], c[i][1]], top });
      }
      return { path: c, raised, piers, props: p, top };
    });

  const boundary = boundaryFile.features ? boundaryFile.features[0] : boundaryFile;
  const scenes = Object.fromEntries(tour.scenes.map((s) => [s.id, s]));
  log(`data ready ${Math.round(performance.now() - t0)} ms: ${people.length} dots, ${movers.length} movers, ${flows.length} flows`);

  return {
    g100, g50, land, boundary, number, scenes,
    buildings, people, flows, majorFlows, movers, residentsMax,
    fields, outlines, roads, sea, edges, crossings, systems: sys,
    intakeMax, freedUse
  };
}
