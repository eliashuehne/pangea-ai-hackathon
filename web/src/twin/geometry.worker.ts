/// <reference lib="webworker" />
// Builds the city meshes off the main thread: extruded buildings in tiles and
// road ribbons. It fetches the API parts itself so the large JSON never crosses
// the thread boundary; only typed arrays come back (transferred, not copied).
import earcut from "earcut";
import { MODEL_BUILDINGS, MODEL_ROADS, type LookId } from "./look";
import type { CityBuildings, CityRoads } from "./api";

export interface MeshArrays {
  position: Float32Array;
  normal: Float32Array;
  color: Float32Array;
  /** Buildings: wall u (m along facade), v (m above ground), building height, seed. Roads: u (m along), v (0..1 across), width, marking. */
  extra: Float32Array;
  /** Buildings only: centre of the building (metres east, metres north) per vertex. */
  anchor?: Float32Array;
  index: Uint32Array;
  center: [number, number];
  radius: number;
}

export interface Polylines {
  /** x, z pairs in world metres, all lines back to back. */
  coords: Float32Array;
  /** Start of each line in coords (in points), plus a final end entry. */
  offsets: Uint32Array;
  /** Road class index of each line. */
  classes: Uint8Array;
}

export type WorkerRequest =
  | { kind: "buildings"; url: string; tileSize: number; look?: LookId }
  | { kind: "roads"; url: string; look?: LookId };

export type WorkerResponse =
  | { kind: "buildings"; tiles: MeshArrays[]; count: number }
  | { kind: "roads"; meshes: MeshArrays[]; drivable: Polylines; walkable: Polylines; classes: CityRoads["classes"] }
  | { kind: "error"; message: string };

class Builder {
  pos: number[] = [];
  nor: number[] = [];
  col: number[] = [];
  ext: number[] = [];
  anc: number[] = [];
  idx: number[] = [];
  minX = Infinity;
  maxX = -Infinity;
  minZ = Infinity;
  maxZ = -Infinity;

  vertex(x: number, y: number, z: number, nx: number, ny: number, nz: number, c: number[], e: number[], anchor?: number[]) {
    if (anchor) this.anc.push(anchor[0], anchor[1]);
    this.pos.push(x, y, z);
    this.nor.push(nx, ny, nz);
    this.col.push(c[0], c[1], c[2]);
    this.ext.push(e[0], e[1], e[2], e[3]);
    if (x < this.minX) this.minX = x;
    if (x > this.maxX) this.maxX = x;
    if (z < this.minZ) this.minZ = z;
    if (z > this.maxZ) this.maxZ = z;
    return this.pos.length / 3 - 1;
  }

  get empty() {
    return this.idx.length === 0;
  }

  finish(): MeshArrays {
    const cx = (this.minX + this.maxX) / 2;
    const cz = (this.minZ + this.maxZ) / 2;
    return {
      position: new Float32Array(this.pos),
      normal: new Float32Array(this.nor),
      color: new Float32Array(this.col),
      extra: new Float32Array(this.ext),
      anchor: this.anc.length ? new Float32Array(this.anc) : undefined,
      index: new Uint32Array(this.idx),
      center: [cx, cz],
      radius: Math.hypot(this.maxX - this.minX, this.maxZ - this.minZ) / 2 + 80,
    };
  }
}

function srgbToLinear(hex: number): number[] {
  const f = (v: number) => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  };
  return [f((hex >> 16) & 255), f((hex >> 8) & 255), f(hex & 255)];
}

// Facade and roof colours of Valencia's older blocks and newer towers.
const WALLS = [0xe9dcc3, 0xe3cfae, 0xd9c09a, 0xefe6d6, 0xd8b38c, 0xc9a27e, 0xf2ede4, 0xdcd3c4, 0xc7b8a3, 0xe8d2b8, 0xb8a48c, 0xf0dcc0].map(srgbToLinear);
const TOWERS = [0xd7dde2, 0xc4ccd3, 0xe5e7e8, 0xb9c2c9].map(srgbToLinear);
const ROOFS = [0xb7b0a6, 0xa59d92, 0xc4bdb2, 0xd2cabd, 0x9a948b, 0xbfb6a6, 0x8f8a83, 0xa86450, 0xb8735a].map(srgbToLinear);
// Model look: one wall tone, roof colour by building height.
const M = {
  walls: MODEL_BUILDINGS.walls.map(srgbToLinear),
  towers: MODEL_BUILDINGS.towers.map(srgbToLinear),
  roofLow: MODEL_BUILDINGS.roofLow.map(srgbToLinear),
  roofMid: MODEL_BUILDINGS.roofMid.map(srgbToLinear),
  roofHigh: MODEL_BUILDINGS.roofHigh.map(srgbToLinear),
};

function rand(seed: number) {
  const s = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return s - Math.floor(s);
}

function buildBuildings(data: CityBuildings, tileSize: number, model = false) {
  const tiles = new Map<string, Builder>();
  data.buildings.forEach((row, b) => {
    const h = row[0];
    const n = (row.length - 1) / 2;
    // Footprint in world XZ (z = -north). Make it counter-clockwise in (x, north).
    const xs: number[] = [];
    const ns: number[] = [];
    for (let i = 0; i < n; i++) {
      xs.push(row[1 + i * 2]);
      ns.push(row[2 + i * 2]);
    }
    let area = 0;
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      area += xs[i] * ns[j] - xs[j] * ns[i];
    }
    if (area < 0) {
      xs.reverse();
      ns.reverse();
    }
    let cx = 0;
    let cn = 0;
    for (let i = 0; i < n; i++) {
      cx += xs[i];
      cn += ns[i];
    }
    cx /= n;
    cn /= n;
    const key = `${Math.floor(cx / tileSize)}:${Math.floor(cn / tileSize)}`;
    let t = tiles.get(key);
    if (!t) {
      t = new Builder();
      tiles.set(key, t);
    }
    const seed = rand(b + 1);
    // Centre of the building in metres east and north: the same for all its vertices, so that the city layer
    // can treat the whole building at once (zone masks in materials.ts).
    const centre = [cx, cn];
    const tall = h > 30;
    const palette = model ? (tall ? M.towers : M.walls) : tall ? TOWERS : WALLS;
    const base = palette[Math.floor(rand(b * 7 + 3) * palette.length)];
    const shade = model ? 0.97 + rand(b * 13 + 5) * 0.05 : 0.92 + rand(b * 13 + 5) * 0.12;
    const wall = [base[0] * shade, base[1] * shade, base[2] * shade];
    const roofs = model ? (h < MODEL_BUILDINGS.lowMax ? M.roofLow : h < MODEL_BUILDINGS.midMax ? M.roofMid : M.roofHigh) : ROOFS;
    const roof = roofs[Math.floor(rand(b * 5 + 1) * roofs.length)];

    // Walls: one quad per edge, u runs along the facade in metres.
    let u = 0;
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      const x0 = xs[i], z0 = -ns[i], x1 = xs[j], z1 = -ns[j];
      const len = Math.hypot(x1 - x0, z1 - z0);
      if (len < 0.05) continue;
      // Outward normal of a CCW ring (in x, north) is (dn, -dx) in (x, north) => (dn, dx) in (x, z).
      const nx = (ns[j] - ns[i]) / len;
      const nz = (xs[j] - xs[i]) / len;
      const a = t.vertex(x0, 0, z0, nx, 0, nz, wall, [u, 0, h, seed], centre);
      const bb = t.vertex(x1, 0, z1, nx, 0, nz, wall, [u + len, 0, h, seed], centre);
      const c = t.vertex(x1, h, z1, nx, 0, nz, wall, [u + len, h, h, seed], centre);
      const d = t.vertex(x0, h, z0, nx, 0, nz, wall, [u, h, h, seed], centre);
      t.idx.push(a, bb, c, a, c, d);
      u += len;
    }
    // Flat roof.
    const flat: number[] = [];
    for (let i = 0; i < n; i++) flat.push(xs[i], ns[i]);
    const tri = earcut(flat);
    const first = t.pos.length / 3;
    for (let i = 0; i < n; i++) t.vertex(xs[i], h, -ns[i], 0, 1, 0, roof, [xs[i], ns[i], h, seed], centre);
    // Wind every roof triangle so its face normal points up (+Y).
    for (let i = 0; i < tri.length; i += 3) {
      const [a, b, c] = [tri[i], tri[i + 1], tri[i + 2]];
      const ax = xs[a], az = -ns[a], bx = xs[b], bz = -ns[b], cx2 = xs[c], cz2 = -ns[c];
      const up = (bz - az) * (cx2 - ax) - (bx - ax) * (cz2 - az) > 0;
      if (up) t.idx.push(first + a, first + b, first + c);
      else t.idx.push(first + a, first + c, first + b);
    }
  });
  return [...tiles.values()].filter((t) => !t.empty).map((t) => t.finish());
}

const ROAD_COLORS: Record<string, number> = {
  motorway: 0x34373b, trunk: 0x36393d, primary: 0x393c40, secondary: 0x3b3e42, tertiary: 0x3e4145,
  unclassified: 0x43464a, residential: 0x45484c, living_street: 0x8a8378, service: 0x4b4d50,
  unknown: 0x56575a, track: 0x9d8f78, pedestrian: 0xc9c0b0, footway: 0xbdb4a4, cycleway: 0x9a5a4c,
  path: 0xb3a68e, steps: 0xc2b9aa,
};
// Draw order: paths below streets below main roads, a few centimetres apart.
const ROAD_LIFT: Record<string, number> = {
  footway: 0.06, path: 0.06, cycleway: 0.07, steps: 0.07, track: 0.06, pedestrian: 0.08,
  service: 0.1, unknown: 0.1, living_street: 0.11, residential: 0.12, unclassified: 0.12,
  tertiary: 0.14, secondary: 0.15, primary: 0.16, trunk: 0.17, motorway: 0.18,
};

function polylines(rows: number[][], keep: (c: number) => boolean): Polylines {
  const coords: number[] = [];
  const offsets: number[] = [];
  const classes: number[] = [];
  for (const row of rows) {
    if (!keep(row[0])) continue;
    offsets.push(coords.length / 2);
    classes.push(row[0]);
    for (let i = 1; i < row.length; i += 2) coords.push(row[i], -row[i + 1]);
  }
  offsets.push(coords.length / 2);
  return { coords: new Float32Array(coords), offsets: new Uint32Array(offsets), classes: new Uint8Array(classes) };
}

function ribbon(t: Builder, pts: number[][], width: number, lift: number, color: number[], marking: number) {
  const n = pts.length;
  if (n < 2) return;
  let u = 0;
  let prev = -1;
  for (let i = 0; i < n; i++) {
    const p = pts[i];
    const a = pts[Math.max(0, i - 1)];
    const b = pts[Math.min(n - 1, i + 1)];
    let dx = b[0] - a[0];
    let dz = b[1] - a[1];
    const len = Math.hypot(dx, dz) || 1;
    dx /= len;
    dz /= len;
    if (i > 0) u += Math.hypot(p[0] - pts[i - 1][0], p[1] - pts[i - 1][1]);
    // Miter: scale the offset so the ribbon keeps its width at bends, capped.
    let scale = 1;
    if (i > 0 && i < n - 1) {
      const ax = p[0] - a[0], az = p[1] - a[1];
      const al = Math.hypot(ax, az) || 1;
      const cos = (ax / al) * dx + (az / al) * dz;
      scale = Math.min(1 / Math.max(Math.sqrt((1 + cos) / 2), 0.5), 2);
    }
    const ox = -dz * (width / 2) * scale;
    const oz = dx * (width / 2) * scale;
    const l = t.vertex(p[0] + ox, lift, p[1] + oz, 0, 1, 0, color, [u, 0, width, marking]);
    t.vertex(p[0] - ox, lift, p[1] - oz, 0, 1, 0, color, [u, 1, width, marking]);
    if (prev >= 0) t.idx.push(prev, l, prev + 1, prev + 1, l, l + 1);
    prev = l;
  }
}

function buildRoads(data: CityRoads, tileSize: number, model = false) {
  const tiles = new Map<string, Builder>();
  for (const row of data.roads) {
    const cls = data.classes[row[0]];
    const pts: number[][] = [];
    for (let i = 1; i < row.length; i += 2) pts.push([row[i], -row[i + 1]]);
    const mid = pts[Math.floor(pts.length / 2)];
    const key = `${Math.floor(mid[0] / tileSize)}:${Math.floor(mid[1] / tileSize)}`;
    let t = tiles.get(key);
    if (!t) {
      t = new Builder();
      tiles.set(key, t);
    }
    const color = srgbToLinear(
      model
        ? MODEL_ROADS.majorClasses.includes(cls.name) ? MODEL_ROADS.major : cls.drivable ? MODEL_ROADS.minor : MODEL_ROADS.path
        : (ROAD_COLORS[cls.name] ?? 0x555555),
    );
    const marking = cls.drivable && cls.width_m >= 9 ? 1 : 0;
    ribbon(t, pts, cls.width_m, ROAD_LIFT[cls.name] ?? 0.1, color, marking);
  }
  const water = srgbToLinear(model ? MODEL_ROADS.water : 0x3d6b78);
  for (const line of data.waterways) {
    const pts: number[][] = [];
    for (let i = 0; i < line.length; i += 2) pts.push([line[i], -line[i + 1]]);
    const mid = pts[Math.floor(pts.length / 2)];
    const key = `${Math.floor(mid[0] / tileSize)}:${Math.floor(mid[1] / tileSize)}`;
    let t = tiles.get(key);
    if (!t) {
      t = new Builder();
      tiles.set(key, t);
    }
    ribbon(t, pts, 4, 0.04, water, 2);
  }
  return [...tiles.values()].filter((t) => !t.empty).map((t) => t.finish());
}

function transfers(meshes: MeshArrays[]): Transferable[] {
  return meshes.flatMap((m) => [m.position.buffer, m.normal.buffer, m.color.buffer, m.extra.buffer, m.index.buffer, ...(m.anchor ? [m.anchor.buffer] : [])]);
}

self.onmessage = async (event: MessageEvent<WorkerRequest>) => {
  const req = event.data;
  try {
    const response = await fetch(req.url, { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error(`${req.url} returned HTTP ${response.status}`);
    if (req.kind === "buildings") {
      const data = (await response.json()) as CityBuildings;
      const tiles = buildBuildings(data, req.tileSize, req.look === "model");
      const msg: WorkerResponse = { kind: "buildings", tiles, count: data.count };
      self.postMessage(msg, transfers(tiles));
    } else {
      const data = (await response.json()) as CityRoads;
      const meshes = buildRoads(data, 2000, req.look === "model");
      const drivable = polylines(data.roads, (c) => data.classes[c].drivable);
      const walkable = polylines(data.roads, (c) => data.classes[c].walkable);
      const msg: WorkerResponse = { kind: "roads", meshes, drivable, walkable, classes: data.classes };
      self.postMessage(msg, [
        ...transfers(meshes),
        drivable.coords.buffer, drivable.offsets.buffer, drivable.classes.buffer,
        walkable.coords.buffer, walkable.offsets.buffer, walkable.classes.buffer,
      ]);
    }
  } catch (err) {
    const msg: WorkerResponse = { kind: "error", message: err instanceof Error ? err.message : String(err) };
    self.postMessage(msg);
  }
};
