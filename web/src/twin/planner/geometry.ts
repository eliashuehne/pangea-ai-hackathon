import * as THREE from "three";
import type { CityMeta } from "../api";
import { lonLatToWorld } from "../frame";
import type { Geom, ImpactModel, ObjectType, Ring } from "./api";

/** Lon/lat frame of the engine's 100 m cells, when the model states it. */
export interface CellFrame {
  west: number;
  north: number;
  pxLon: number;
  pxLat: number;
}

export function cellFrame(model: ImpactModel | undefined): CellFrame | null {
  const g = model?.grid;
  if (!g || g.west == null || g.north == null) return null;
  const pxLon = g.px_deg_lon ?? g.px_deg;
  const pxLat = g.px_deg_lat ?? g.px_deg;
  if (!pxLon || !pxLat) return null;
  return { west: g.west, north: g.north, pxLon, pxLat };
}

// Footprint per unit of size until the model carries ha_per_unit:
// park and wetland are sized in ha; housing at the plan's density cap of 313.5
// residents per ha (plan/plan_meta.json); ground solar at 0.0865 kWp per m2 of land
// (systems/config.json), so 1 MWp needs 1.156 ha. A shelter takes one cell.
const FALLBACK_HA_PER_UNIT: Record<string, number> = {
  park: 1,
  wetland: 1,
  housing: 1 / 313.5,
  solar_field: 1000 / 0.0865 / 10_000,
};

/** Number of cells an object of this type and size covers, at least one. */
export function footprintCells(type: ObjectType, size: number, cellHa = 1): number {
  const perUnit = type.ha_per_unit ?? FALLBACK_HA_PER_UNIT[type.key];
  if (perUnit == null) return 1;
  return Math.max(1, Math.round((perUnit * size) / cellHa));
}

function degPerM(meta: CityMeta) {
  const o = meta.frame.origin;
  return { lon: 1 / o.m_per_deg_lon, lat: 1 / o.m_per_deg_lat };
}

/**
 * A rectangle of whole cells around a point, as close to square as the count allows.
 * With a cell frame its edges lie on the cell edges, so it covers exactly `cells` cells.
 */
export function rectangleAt(meta: CityMeta, lon: number, lat: number, cells: number, frame: CellFrame | null, cellM = 100): Geom {
  const w = Math.ceil(Math.sqrt(cells));
  const h = Math.ceil(cells / w);
  const d = degPerM(meta);
  const pxLon = frame?.pxLon ?? cellM * d.lon;
  const pxLat = frame?.pxLat ?? cellM * d.lat;
  let lon0 = lon - (w * pxLon) / 2;
  let lat1 = lat + (h * pxLat) / 2;
  if (frame) {
    lon0 = frame.west + Math.round((lon0 - frame.west) / pxLon) * pxLon;
    lat1 = frame.north - Math.round((frame.north - lat1) / pxLat) * pxLat;
  }
  const lon1 = lon0 + w * pxLon;
  const lat0 = lat1 - h * pxLat;
  const r = (v: number) => Math.round(v * 1e7) / 1e7;
  return {
    type: "Polygon",
    coordinates: [[[r(lon0), r(lat0)], [r(lon1), r(lat0)], [r(lon1), r(lat1)], [r(lon0), r(lat1)], [r(lon0), r(lat0)]]],
  };
}

/** World offset (metres in X and Z) as a lon/lat offset, snapped to whole cells when a frame is known. */
export function worldDeltaToLonLat(meta: CityMeta, dx: number, dz: number, frame: CellFrame | null): [number, number] {
  const d = degPerM(meta);
  let dlon = dx * d.lon;
  let dlat = -dz * d.lat;
  if (frame) {
    dlon = Math.round(dlon / frame.pxLon) * frame.pxLon;
    dlat = Math.round(dlat / frame.pxLat) * frame.pxLat;
  }
  return [dlon, dlat];
}

export function polygons(g: Geom): Ring[][] {
  return g.type === "Polygon" ? [g.coordinates] : g.coordinates;
}

export function translate(g: Geom, dlon: number, dlat: number): Geom {
  const r = (v: number) => Math.round(v * 1e7) / 1e7;
  const move = (ring: Ring): Ring => ring.map(([lon, lat]) => [r(lon + dlon), r(lat + dlat)]);
  return g.type === "Polygon"
    ? { type: "Polygon", coordinates: g.coordinates.map(move) }
    : { type: "MultiPolygon", coordinates: g.coordinates.map((p) => p.map(move)) };
}

/** Mean of the outer ring vertices of every part, in lon/lat. */
export function centroid(g: Geom): [number, number] {
  let sx = 0, sy = 0, n = 0;
  for (const poly of polygons(g)) {
    const ring = poly[0];
    for (let i = 0; i < ring.length - 1; i++) {
      sx += ring[i][0];
      sy += ring[i][1];
      n++;
    }
  }
  return n ? [sx / n, sy / n] : [0, 0];
}

/** Outer rings as world points (X, y, Z) for outlines. */
export function outlineRings(meta: CityMeta, g: Geom, y: number): THREE.Vector3[][] {
  return polygons(g).map((poly) => poly[0].map(([lon, lat]) => {
    const [x, z] = lonLatToWorld(meta, lon, lat);
    return new THREE.Vector3(x, y, z);
  }));
}

function openRing(meta: CityMeta, ring: Ring): THREE.Vector2[] {
  const pts = ring.map(([lon, lat]) => {
    const [x, z] = lonLatToWorld(meta, lon, lat);
    return new THREE.Vector2(x, z);
  });
  if (pts.length > 1 && pts[0].equals(pts[pts.length - 1])) pts.pop();
  return pts;
}

/**
 * Flat triangles of many geometries in one buffer, lying in the XZ plane at height y.
 * `starts[i]` is the first triangle of geometry i, so a raycast face index finds its geometry.
 */
export function flatFill(meta: CityMeta, geoms: Geom[], y: number, colors?: THREE.Color[]): { geometry: THREE.BufferGeometry; starts: number[] } {
  const pos: number[] = [];
  const col: number[] = [];
  const starts: number[] = [];
  geoms.forEach((g, gi) => {
    starts.push(pos.length / 9);
    for (const poly of polygons(g)) {
      const outer = openRing(meta, poly[0]);
      const holes = poly.slice(1).map((r) => openRing(meta, r));
      if (outer.length < 3) continue;
      const all = [outer, ...holes].flat();
      for (const tri of THREE.ShapeUtils.triangulateShape(outer, holes)) {
        for (const k of tri) {
          pos.push(all[k].x, y, all[k].y);
          if (colors) col.push(colors[gi].r, colors[gi].g, colors[gi].b);
        }
      }
    }
  });
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  if (colors) geometry.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  geometry.computeVertexNormals();
  geometry.computeBoundingSphere();
  return { geometry, starts };
}

/** Index of the geometry that owns triangle `face` (binary search over `starts`). */
export function ownerOf(starts: number[], face: number): number {
  let lo = 0, hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= face) lo = mid;
    else hi = mid - 1;
  }
  return lo;
}

/** Outline segments of many geometries in one buffer (pairs of points). */
export function outlineSegments(meta: CityMeta, geoms: Geom[], y: number): THREE.BufferGeometry {
  const pos: number[] = [];
  for (const g of geoms) {
    for (const ring of outlineRings(meta, g, y)) {
      for (let i = 0; i < ring.length - 1; i++) pos.push(ring[i].x, y, ring[i].z, ring[i + 1].x, y, ring[i + 1].z);
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  return geometry;
}

/** Extruded walls of a geometry for the glow volume of a scenario object. */
export function extruded(meta: CityMeta, g: Geom, height: number): THREE.ExtrudeGeometry {
  const shapes = polygons(g).map((poly) => {
    // Shape lies in XY; rotating by -90 degrees about X maps y to -z, so use -z here.
    const s = new THREE.Shape(openRing(meta, poly[0]).map((p) => new THREE.Vector2(p.x, -p.y)));
    s.holes = poly.slice(1).map((r) => new THREE.Path(openRing(meta, r).map((p) => new THREE.Vector2(p.x, -p.y))));
    return s;
  });
  const geo = new THREE.ExtrudeGeometry(shapes, { depth: height, bevelEnabled: false });
  geo.rotateX(-Math.PI / 2);
  return geo;
}
