import type { CityMeta } from "./api";

// API coordinates are metres east (x) and north (y) of the city origin.
// The scene uses three.js axes: X east, Y up, Z south (so north is -Z).

export function lonLatToLocal(meta: CityMeta, lon: number, lat: number): [number, number] {
  const o = meta.frame.origin;
  return [(lon - o.lon) * o.m_per_deg_lon, (lat - o.lat) * o.m_per_deg_lat];
}

/** World position (X, Z) of a lon/lat point. */
export function lonLatToWorld(meta: CityMeta, lon: number, lat: number): [number, number] {
  const [x, y] = lonLatToLocal(meta, lon, lat);
  return [x, -y];
}

export function hash01(n: number): number {
  const s = Math.sin(n * 127.1 + 311.7) * 43758.5453;
  return s - Math.floor(s);
}

/**
 * Point where the photoreal tiles are re-oriented and anchored: the centre of the city extent.
 * Returns lon/lat and the world position (X, Z).
 */
export function tilesAnchor(meta: CityMeta): { lon: number; lat: number; x: number; z: number } {
  const o = meta.frame.origin;
  const [x0, y0, x1, y1] = meta.extent;
  const lon = o.lon + (x0 + x1) / 2 / o.m_per_deg_lon;
  const lat = o.lat + (y0 + y1) / 2 / o.m_per_deg_lat;
  const [x, z] = lonLatToWorld(meta, lon, lat);
  return { lon, lat, x, z };
}

const EARTH_RADIUS_M = 6_371_000;

/**
 * How far the globe surface falls below the anchor's tangent plane at horizontal distance (dx, dz).
 * The photoreal tiles sit on the globe: 5 km from the anchor the ground is 2 m lower, 10 km away 8 m.
 */
export function curvatureDrop(dx: number, dz: number): number {
  return (dx * dx + dz * dz) / (2 * EARTH_RADIUS_M);
}
