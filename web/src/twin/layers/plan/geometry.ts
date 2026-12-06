// Geometry helpers of the plan layer. Everything is in the scene's local metres: x east, north = -z.

import type { CityMeta, Feature } from "../../api";
import { lonLatToLocal } from "../../frame";

export type Pt = [number, number]; // x east, north, in metres
export type Poly = Pt[][]; // outer ring, then holes

/** Polygon and MultiPolygon alike, in local metres. */
export function polygonsOf(meta: CityMeta, feature: Feature): Poly[] {
  const g = feature.geometry;
  const raw =
    g.type === "Polygon" ? [g.coordinates as number[][][]] : g.type === "MultiPolygon" ? (g.coordinates as number[][][][]) : [];
  return raw.map((poly) => poly.map((ring) => ring.map(([lon, lat]) => lonLatToLocal(meta, lon, lat))));
}

/** Deterministic 0..1 from two integers and a salt. */
export function hash(x: number, y: number, salt = 0): number {
  let h = (Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(salt | 0, 2147483647)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

function inRing(x: number, y: number, ring: Pt[]): boolean {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export const inPolygon = (x: number, y: number, poly: Poly) => inRing(x, y, poly[0]) && !poly.slice(1).some((h) => inRing(x, y, h));

export function bounds(poly: Poly): [number, number, number, number] {
  let w = Infinity;
  let s = Infinity;
  let e = -Infinity;
  let n = -Infinity;
  for (const [x, y] of poly[0]) {
    if (x < w) w = x;
    if (x > e) e = x;
    if (y < s) s = y;
    if (y > n) n = y;
  }
  return [w, s, e, n];
}

/** Finds the item whose polygon holds a point. Polygons are put into buckets once. */
export function createLookup<T>(items: { poly: Poly; item: T }[], bucket = 400) {
  const map = new Map<string, { poly: Poly; item: T }[]>();
  for (const it of items) {
    const [w, s, e, n] = bounds(it.poly);
    for (let i = Math.floor(w / bucket); i <= Math.floor(e / bucket); i++) {
      for (let j = Math.floor(s / bucket); j <= Math.floor(n / bucket); j++) {
        const key = `${i}:${j}`;
        const list = map.get(key);
        if (list) list.push(it);
        else map.set(key, [it]);
      }
    }
  }
  return (x: number, y: number): T | null => {
    const list = map.get(`${Math.floor(x / bucket)}:${Math.floor(y / bucket)}`);
    if (!list) return null;
    for (const it of list) if (inPolygon(x, y, it.poly)) return it.item;
    return null;
  };
}

// The plan's polygons are rectangles of cells of the toolkit's 100 m grid. Its cell is 100 m at the
// equator in degrees of longitude and latitude alike.
const GRID_CELL_DEG = 100 / 111319.49079327357;
const SNAP = 0.03; // share of a cell within which a corner counts as on the grid

/** The offset of the grid lines inside one cell, found as the most common remainder of the coordinates. */
function gridPhase(values: number[], cell: number): number {
  const BINS = 100;
  const hist = new Array<number>(BINS).fill(0);
  for (const v of values) hist[Math.floor((((v / cell) % 1) + 1) % 1 * BINS) % BINS]++;
  let best = 0;
  for (let i = 1; i < BINS; i++) if (hist[i] > hist[best]) best = i;
  // mean remainder inside the winning bin and its neighbours
  let sum = 0;
  let count = 0;
  for (const v of values) {
    const r = (((v / cell) % 1) + 1) % 1;
    let d = r - (best + 0.5) / BINS;
    if (d > 0.5) d -= 1;
    if (d < -0.5) d += 1;
    if (Math.abs(d) <= 1.5 / BINS) {
      sum += d;
      count++;
    }
  }
  return (best + 0.5) / BINS + (count ? sum / count : 0);
}

export interface OutlineGrid {
  cx: number;
  cy: number;
  px: number;
  py: number;
}

/** The grid that a set of polygons lies on, from the scene frame and the polygons themselves. */
export function outlineGrid(meta: CityMeta, polys: Poly[]): OutlineGrid {
  const o = meta.frame.origin;
  const cx = GRID_CELL_DEG * o.m_per_deg_lon;
  const cy = GRID_CELL_DEG * o.m_per_deg_lat;
  const xs: number[] = [];
  const ys: number[] = [];
  for (const poly of polys) for (const [x, y] of poly[0]) {
    xs.push(x);
    ys.push(y);
  }
  return { cx, cy, px: gridPhase(xs, cx), py: gridPhase(ys, cy) };
}

/**
 * Outline of polygons that lie on the grid: edges shared by two polygons cancel, the rest is chained
 * into closed paths. Polygons that do not lie on the grid (sides set back from the city boundary) keep
 * their own rings.
 */
export function outlineOf(polys: Poly[], grid: OutlineGrid): Pt[][] {
  const paths: Pt[][] = [];
  const edges = new Map<string, [string, string]>();
  const corner = ([x, y]: Pt): Pt => [x / grid.cx - grid.px, y / grid.cy - grid.py];
  const snapped = (v: number) => Math.abs(v - Math.round(v)) <= SNAP;
  for (const poly of polys) {
    const onGrid = poly.every((ring) =>
      ring.every((pt, i) => {
        const [u, v] = corner(pt);
        if (!snapped(u) || !snapped(v)) return false;
        if (i === 0) return true;
        const [pu, pv] = corner(ring[i - 1]);
        return Math.round(u) === Math.round(pu) || Math.round(v) === Math.round(pv);
      }),
    );
    if (!onGrid) {
      for (const ring of poly) paths.push(ring);
      continue;
    }
    for (const ring of poly) {
      for (let i = 0; i < ring.length - 1; i++) {
        const [u0, v0] = corner(ring[i]).map(Math.round);
        const [u1, v1] = corner(ring[i + 1]).map(Math.round);
        const steps = Math.abs(u1 - u0) + Math.abs(v1 - v0);
        const du = Math.sign(u1 - u0);
        const dv = Math.sign(v1 - v0);
        for (let s = 0; s < steps; s++) {
          const a = `${u0 + du * s},${v0 + dv * s}`;
          const b = `${u0 + du * (s + 1)},${v0 + dv * (s + 1)}`;
          if (edges.has(`${b}>${a}`)) edges.delete(`${b}>${a}`);
          else edges.set(`${a}>${b}`, [a, b]);
        }
      }
    }
  }
  const out = new Map<string, string[]>();
  for (const [key, [a]] of edges) {
    const list = out.get(a);
    if (list) list.push(key);
    else out.set(a, [key]);
  }
  const toMetres = (c: string): Pt => {
    const [u, v] = c.split(",").map(Number);
    return [(u + grid.px) * grid.cx, (v + grid.py) * grid.cy];
  };
  for (const startKey of [...edges.keys()]) {
    if (!edges.has(startKey)) continue;
    const path: string[] = [];
    let key: string | undefined = startKey;
    let guard = edges.size + 2;
    while (key && edges.has(key) && guard-- > 0) {
      const edge: [string, string] = edges.get(key)!;
      const a = edge[0];
      const b: string = edge[1];
      edges.delete(key);
      const prev = path.length >= 2 ? path[path.length - 2] : null;
      if (prev && (prev.split(",")[0] === b.split(",")[0] || prev.split(",")[1] === b.split(",")[1])) path.pop();
      if (!path.length) path.push(a);
      path.push(b);
      const next: string | undefined = (out.get(b) ?? []).find((k) => edges.has(k));
      key = next;
    }
    if (path.length > 2) paths.push(path.map(toMetres));
  }
  return paths;
}
