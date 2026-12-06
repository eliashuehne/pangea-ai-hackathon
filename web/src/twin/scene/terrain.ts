import type { CityMeta, Grid } from "../api";

// Ground elevation and water levels for hazards on real terrain. Pure functions without three.js,
// so `node web/checks/terrain.check.ts` can test them without a browser and without tiles.
// Every height comes from the city grids of the API (elevation and flood depth of the PangeAI flood
// export). Nothing is measured on the photoreal tiles: Google's Map Tiles policies forbid deriving
// geodata from them.

/**
 * Ground elevation in metres above sea level per cell; NaN outside the city boundary.
 * Reads the `elevation` grid of the API: value = offset + scale x cell. One byte per cell as in
 * PR #99 (cells outside the boundary hold the lowest step, 0), or `bytes_per_cell: 2` little
 * endian with a `nodata` cell value.
 */
export function decodeElevation(grid: Grid): Float32Array {
  const enc = grid.encoding as { scale?: number; offset?: number; nodata?: number; bytes_per_cell?: number };
  const { scale = 1, offset = 0 } = enc;
  const wide = enc.bytes_per_cell === 2;
  const nodata = enc.nodata ?? (wide ? 65535 : 0);
  const n = grid.width * grid.height;
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const cell = wide ? grid.values[2 * i] | (grid.values[2 * i + 1] << 8) : grid.values[i];
    out[i] = cell === nodata ? NaN : offset + scale * cell;
  }
  return out;
}

export interface WaterLevel {
  width: number;
  height: number;
  /** Water surface in metres above sea level per cell; NaN where the surface is not drawn. */
  level: Float32Array;
  /** Ground under the surface, same unit; NaN where unknown. */
  ground: Float32Array;
  /** 1 where the depth grid has water. */
  wet: Uint8Array;
}

const NEIGHBOURS = [[-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [-1, 1], [1, -1], [1, 1]] as const;

/**
 * Water surface of a flood on real terrain: ground elevation plus water depth per wet cell.
 *
 * Display assumptions, none of which changes a number:
 * - `smooth` passes average the level over wet neighbours (3 x 3 cells), because the sum of two
 *   50 m means is rougher than standing water. The level never drops below the cell's own ground.
 * - `rim` rings of dry cells take the mean level of their wet neighbours, so the surface reaches the
 *   zone edge; there the terrain or the zone mask cuts it.
 */
export function waterLevel(depth: Grid, ground: Float32Array, { smooth = 1, rim = 2 } = {}): WaterLevel {
  const { width, height } = depth;
  const scale = depth.encoding.scale ?? 1;
  const n = width * height;
  const wet = new Uint8Array(n);
  let level = new Float32Array(n).fill(NaN);
  for (let i = 0; i < n; i++) {
    if (depth.values[i] > 0 && !Number.isNaN(ground[i])) {
      wet[i] = 1;
      level[i] = ground[i] + depth.values[i] * scale;
    }
  }
  const pass = (accept: (i: number) => boolean, self: boolean, floor: boolean) => {
    const next = level.slice();
    for (let r = 0; r < height; r++) {
      for (let c = 0; c < width; c++) {
        const i = r * width + c;
        if (!accept(i)) continue;
        let sum = self ? level[i] : 0;
        let count = self ? 1 : 0;
        for (const [dr, dc] of NEIGHBOURS) {
          const rr = r + dr, cc = c + dc;
          if (rr < 0 || rr >= height || cc < 0 || cc >= width) continue;
          const v = level[rr * width + cc];
          if (!Number.isNaN(v)) {
            sum += v;
            count++;
          }
        }
        if (!count) continue;
        next[i] = floor ? Math.max(sum / count, ground[i]) : sum / count;
      }
    }
    level = next;
  };
  for (let k = 0; k < smooth; k++) pass((i) => wet[i] === 1, true, true);
  for (let k = 0; k < rim; k++) pass((i) => Number.isNaN(level[i]), false, false);
  return { width, height, level, ground, wet };
}

/**
 * Smoothing of a 0/1 mask with the kernel of the E1 data (1 2 1 over 4, along rows and columns),
 * as bytes 0 to 255. Zone edges are drawn at 0.4, so a single isolated cell drops out.
 */
export function smoothMask(mask: ArrayLike<number>, width: number, height: number, passes = 1): Uint8Array {
  const a = new Float32Array(width * height);
  for (let i = 0; i < a.length; i++) a[i] = mask[i] ? 1 : 0;
  const b = new Float32Array(width * height);
  for (let k = 0; k < passes; k++) {
    for (let r = 0; r < height; r++) {
      for (let c = 0; c < width; c++) {
        const i = r * width + c;
        b[i] = ((c > 0 ? a[i - 1] : a[i]) + 2 * a[i] + (c < width - 1 ? a[i + 1] : a[i])) / 4;
      }
    }
    for (let r = 0; r < height; r++) {
      for (let c = 0; c < width; c++) {
        const i = r * width + c;
        a[i] = ((r > 0 ? b[i - width] : b[i]) + 2 * b[i] + (r < height - 1 ? b[i + width] : b[i])) / 4;
      }
    }
  }
  const out = new Uint8Array(width * height);
  for (let i = 0; i < out.length; i++) out[i] = Math.round(a[i] * 255);
  return out;
}

// --- where the photoreal tiles put a point -----------------------------------------------------

const WGS84_A = 6378137;
const WGS84_E2 = 0.00669437999014;
const RAD = Math.PI / 180;

function ecef(lon: number, lat: number, h: number): [number, number, number] {
  const sl = Math.sin(lat * RAD), cl = Math.cos(lat * RAD);
  const nu = WGS84_A / Math.sqrt(1 - WGS84_E2 * sl * sl);
  return [(nu + h) * cl * Math.cos(lon * RAD), (nu + h) * cl * Math.sin(lon * RAD), (nu * (1 - WGS84_E2) + h) * sl];
}

/** East, north, up in metres of a point seen from the tangent plane at lon0, lat0, h0 (WGS84). */
export function enu(lon: number, lat: number, h: number, lon0: number, lat0: number, h0: number): [number, number, number] {
  const [x, y, z] = ecef(lon, lat, h);
  const [x0, y0, z0] = ecef(lon0, lat0, h0);
  const dx = x - x0, dy = y - y0, dz = z - z0;
  const sl = Math.sin(lat0 * RAD), cl = Math.cos(lat0 * RAD);
  const so = Math.sin(lon0 * RAD), co = Math.cos(lon0 * RAD);
  return [-so * dx + co * dy, -sl * co * dx - sl * so * dy + cl * dz, cl * co * dx + cl * so * dy + sl * dz];
}

export interface TilesFrame {
  /** Anchor of the tiles: the centre of the city extent, as in GoogleTiles. */
  lon: number;
  lat: number;
  /** Scene position of the anchor. */
  x: number;
  z: number;
  /**
   * Scale that maps true metres east and north onto the twin's frame. The twin's frame counts
   * `m_per_deg_lon` and `m_per_deg_lat` metres per degree; on the WGS84 ellipsoid a degree at
   * Valencia is 0.14 % longer east and 0.41 % longer north. Without this scale a hazard cell and
   * the photoreal city drift apart by 21 m at the old town and 65 m at the northern edge.
   */
  sx: number;
  sz: number;
}

export function tilesFrame(meta: CityMeta): TilesFrame {
  const o = meta.frame.origin;
  const [x0, y0, x1, y1] = meta.extent;
  const lx = (x0 + x1) / 2, ly = (y0 + y1) / 2;
  const lon = o.lon + lx / o.m_per_deg_lon;
  const lat = o.lat + ly / o.m_per_deg_lat;
  const sl = Math.sin(lat * RAD);
  const w = Math.sqrt(1 - WGS84_E2 * sl * sl);
  const trueLon = RAD * (WGS84_A / w) * Math.cos(lat * RAD);
  const trueLat = RAD * (WGS84_A * (1 - WGS84_E2)) / (w * w * w);
  return { lon, lat, x: lx, z: -ly, sx: o.m_per_deg_lon / trueLon, sz: o.m_per_deg_lat / trueLat };
}

/**
 * Scene position at which the photoreal tiles show the point with twin coordinates (x east,
 * y north, metres) at `msl` metres above sea level. The tiles lie on a tangent plane at the
 * anchor, so the globe falls away from it: 2.5 m at the old town, 20 m at the northern edge.
 * `shift` moves the datum (geoid height used in GoogleTiles against the true one).
 */
export function tilesPosition(meta: CityMeta, frame: TilesFrame, x: number, y: number, msl: number, shift = 0): [number, number, number] {
  const o = meta.frame.origin;
  const lon = o.lon + x / o.m_per_deg_lon;
  const lat = o.lat + y / o.m_per_deg_lat;
  const [e, n, u] = enu(lon, lat, msl, frame.lon, frame.lat, 0);
  return [frame.x + e * frame.sx, u + shift, frame.z - n * frame.sz];
}

/**
 * Scene height at which the photoreal tiles show the ground at world (x, z), given its height
 * above sea level. This is what overlays need as surfaceY on the photoreal world.
 */
export function tilesSurface(meta: CityMeta, msl: (x: number, z: number) => number, shift = 0): (x: number, z: number) => number {
  const frame = tilesFrame(meta);
  return (x, z) => tilesPosition(meta, frame, x, -z, msl(x, z), shift)[1];
}

/** Scene position on the flat generated city: no curvature, sea level at y = 0. */
export function flatPosition(x: number, y: number, msl: number): [number, number, number] {
  return [x, msl, -y];
}
