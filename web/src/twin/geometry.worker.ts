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
  /** Buildings: wall u (m along facade), v (m above ground), building height (<0 for rooftop equipment), seed. Roads: u (m along), v (0..1 across), width, marking. */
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

// Facade and roof palettes reflecting Valencia's historic stucco/stone, mid-century blocks, and modern towers.
const WALLS = [
  0xeadbc4, // warm limestone
  0xe2c79d, // Valencia ochre
  0xd8b489, // sandstone
  0xf0e7d8, // cream plaster
  0xd6a682, // terracotta wash
  0xc99c7b, // muted sienna
  0xf2ede4, // pale chalk
  0xd8d0c2, // warm stone grey
  0xc4b5a0, // weathered taupe
  0xe6ccb0, // apricot stucco
  0xba9f88, // clay earth
  0xede0cb, // ivory render
  0xd5b8a4, // dusty rose plaster
  0xc7cdd1, // cool concrete
].map(srgbToLinear);
const TOWERS = [0xcfd7df, 0xbec7d0, 0xdfe4e8, 0xa8b3bd, 0x8f9da8].map(srgbToLinear);
const ROOFS_TERRACOTTA = [0xa85d46, 0xb66b51, 0x99523d, 0xbf7659, 0x8d4c39].map(srgbToLinear);
const ROOFS_FLAT = [0x9f998f, 0x8e887f, 0xb0a99e, 0x7c7872, 0xa69e90, 0x958e84].map(srgbToLinear);
const EQUIP_COLOR = srgbToLinear(0x888f96);
const EQUIP_TOP = srgbToLinear(0x9ca3aa);

// Model look: one wall tone, roof colour by building height.
const M = {
  walls: MODEL_BUILDINGS.walls.map(srgbToLinear),
  roofLow: MODEL_BUILDINGS.roofLow.map(srgbToLinear),
  roofMid: MODEL_BUILDINGS.roofMid.map(srgbToLinear),
  roofHigh: MODEL_BUILDINGS.roofHigh.map(srgbToLinear),
};

function rand(seed: number) {
  const s = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return s - Math.floor(s);
}

function pointInPoly(x: number, n: number, xs: number[], ns: number[]): boolean {
  let inside = false;
  for (let i = 0, j = xs.length - 1; i < xs.length; j = i++) {
    const xi = xs[i], ni = ns[i];
    const xj = xs[j], nj = ns[j];
    const intersect = (ni > n) !== (nj > n) && x < ((xj - xi) * (n - ni)) / (nj - ni + 1e-9) + xi;
    if (intersect) inside = !inside;
  }
  return inside;
}

/** Emit an axis-aligned-to-building box sitting on the roof at y = baseY (extra.z = -1 tags equipment). */
function emitRoofBox(
  t: Builder,
  cx: number,
  cn: number,
  ux: number,
  un: number,
  vx: number,
  vn: number,
  hw: number,
  hd: number,
  baseY: number,
  boxH: number,
  seed: number,
  centre: number[],
) {
  const corners = [
    [cx - ux * hw - vx * hd, cn - un * hw - vn * hd],
    [cx + ux * hw - vx * hd, cn + un * hw - vn * hd],
    [cx + ux * hw + vx * hd, cn + un * hw + vn * hd],
    [cx - ux * hw + vx * hd, cn - un * hw + vn * hd],
  ];
  let u = 0;
  for (let i = 0; i < 4; i++) {
    const j = (i + 1) % 4;
    const x0 = corners[i][0], z0 = -corners[i][1];
    const x1 = corners[j][0], z1 = -corners[j][1];
    const len = Math.hypot(x1 - x0, z1 - z0);
    const nx = (corners[j][1] - corners[i][1]) / len;
    const nz = (corners[j][0] - corners[i][0]) / len;
    const a = t.vertex(x0, baseY, z0, nx, 0, nz, EQUIP_COLOR, [u, 0, -1, seed], centre);
    const bb = t.vertex(x1, baseY, z1, nx, 0, nz, EQUIP_COLOR, [u + len, 0, -1, seed], centre);
    const c = t.vertex(x1, baseY + boxH, z1, nx, 0, nz, EQUIP_COLOR, [u + len, boxH, -1, seed], centre);
    const d = t.vertex(x0, baseY + boxH, z0, nx, 0, nz, EQUIP_COLOR, [u, boxH, -1, seed], centre);
    t.idx.push(a, bb, c, a, c, d);
    u += len;
  }
  // Roof cap (CCW in x,n => outward normal +Y in x,z=-n)
  const r0 = t.vertex(corners[0][0], baseY + boxH, -corners[0][1], 0, 1, 0, EQUIP_TOP, [0, 0, -1, seed], centre);
  const r1 = t.vertex(corners[1][0], baseY + boxH, -corners[1][1], 0, 1, 0, EQUIP_TOP, [1, 0, -1, seed], centre);
  const r2 = t.vertex(corners[2][0], baseY + boxH, -corners[2][1], 0, 1, 0, EQUIP_TOP, [1, 1, -1, seed], centre);
  const r3 = t.vertex(corners[3][0], baseY + boxH, -corners[3][1], 0, 1, 0, EQUIP_TOP, [0, 1, -1, seed], centre);
  t.idx.push(r0, r1, r2, r0, r2, r3);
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
    const absArea = Math.abs(area) * 0.5;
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
    const centre = [cx, cn];
    const tall = h > 28;
    // Model look: one wall tone for every height, as in the design study; the height shows in the roof colour.
    const palette = model ? M.walls : tall ? TOWERS : WALLS;
    const base = palette[Math.floor(rand(b * 7 + 3) * palette.length)];
    const shade = model ? 0.97 + rand(b * 13 + 5) * 0.05 : 0.9 + rand(b * 13 + 5) * 0.16;
    const wall = [base[0] * shade, base[1] * shade, base[2] * shade];

    let roof: number[];
    let isTerracotta = false;
    if (model) {
      const roofs = h < MODEL_BUILDINGS.lowMax ? M.roofLow : h < MODEL_BUILDINGS.midMax ? M.roofMid : M.roofHigh;
      roof = roofs[Math.floor(rand(b * 5 + 1) * roofs.length)];
    } else {
      isTerracotta = h < 22 && rand(b * 11 + 7) < 0.52;
      const roofs = isTerracotta ? ROOFS_TERRACOTTA : ROOFS_FLAT;
      const rBase = roofs[Math.floor(rand(b * 5 + 1) * roofs.length)];
      const rShade = 0.92 + rand(b * 17 + 9) * 0.16;
      roof = [rBase[0] * rShade, rBase[1] * rShade, rBase[2] * rShade];
    }

    // Add a low parapet rim on flat-roofed buildings in photoreal mode to break the box silhouette.
    const parapetH = !model && !isTerracotta && h >= 6.4 && absArea > 80 ? 0.45 : 0;
    const wallTop = h + parapetH;

    // Walls: one quad per edge, u runs along the facade in metres. Also track longest edge for rooftop alignment.
    let u = 0;
    let bestLen = 0;
    let mainUx = 1;
    let mainUn = 0;
    for (let i = 0; i < n; i++) {
      const j = (i + 1) % n;
      const x0 = xs[i], z0 = -ns[i], x1 = xs[j], z1 = -ns[j];
      const len = Math.hypot(x1 - x0, z1 - z0);
      if (len < 0.05) continue;
      if (len > bestLen) {
        bestLen = len;
        mainUx = (xs[j] - xs[i]) / len;
        mainUn = (ns[j] - ns[i]) / len;
      }
      // Outward normal of a CCW ring (in x, north) is (dn, -dx) in (x, north) => (dn, dx) in (x, z).
      const nx = (ns[j] - ns[i]) / len;
      const nz = (xs[j] - xs[i]) / len;
      const a = t.vertex(x0, 0, z0, nx, 0, nz, wall, [u, 0, h, seed], centre);
      const bb = t.vertex(x1, 0, z1, nx, 0, nz, wall, [u + len, 0, h, seed], centre);
      const c = t.vertex(x1, wallTop, z1, nx, 0, nz, wall, [u + len, wallTop, h, seed], centre);
      const d = t.vertex(x0, wallTop, z0, nx, 0, nz, wall, [u, wallTop, h, seed], centre);
      t.idx.push(a, bb, c, a, c, d);

      // Parapet inner face and top coping lip (only on long enough edges so thin slivers never poke through).
      if (parapetH > 0 && len > 2.2) {
        const thick = 0.34;
        const ix0 = xs[i] - (ns[j] - ns[i]) / len * thick;
        const in0 = ns[i] + (xs[j] - xs[i]) / len * thick;
        const ix1 = xs[j] - (ns[j] - ns[i]) / len * thick;
        const in1 = ns[j] + (xs[j] - xs[i]) / len * thick;
        // Top cap of parapet
        const p0 = t.vertex(x0, wallTop, z0, 0, 1, 0, roof, [u, wallTop, -2, seed], centre);
        const p1 = t.vertex(x1, wallTop, z1, 0, 1, 0, roof, [u + len, wallTop, -2, seed], centre);
        const p2 = t.vertex(ix1, wallTop, -in1, 0, 1, 0, roof, [u + len, wallTop, -2, seed], centre);
        const p3 = t.vertex(ix0, wallTop, -in0, 0, 1, 0, roof, [u, wallTop, -2, seed], centre);
        t.idx.push(p0, p1, p2, p0, p2, p3);
        // Inner face of parapet facing into roof
        const q0 = t.vertex(ix1, h, -in1, -nx, 0, -nz, wall, [u + len, h, -2, seed], centre);
        const q1 = t.vertex(ix0, h, -in0, -nx, 0, -nz, wall, [u, h, -2, seed], centre);
        const q2 = t.vertex(ix0, wallTop, -in0, -nx, 0, -nz, wall, [u, wallTop, -2, seed], centre);
        const q3 = t.vertex(ix1, wallTop, -in1, -nx, 0, -nz, wall, [u + len, wallTop, -2, seed], centre);
        t.idx.push(q0, q1, q2, q0, q2, q3);
      }
      u += len;
    }

    // Flat roof at y = h. Encode terracotta vs flat roof via negative seed offset? Keep seed in [0,1) for normal roof;
    // roof shader uses vertex color + normal.y > 0.5.
    const flat: number[] = [];
    for (let i = 0; i < n; i++) flat.push(xs[i], ns[i]);
    const tri = earcut(flat);
    const first = t.pos.length / 3;
    for (let i = 0; i < n; i++) t.vertex(xs[i], h, -ns[i], 0, 1, 0, roof, [xs[i], ns[i], h, seed], centre);
    // Wind every roof triangle so its face normal points up (+Y).
    for (let i = 0; i < tri.length; i += 3) {
      const [a, bb, c] = [tri[i], tri[i + 1], tri[i + 2]];
      const ax = xs[a], az = -ns[a], bx = xs[bb], bz = -ns[bb], cx2 = xs[c], cz2 = -ns[c];
      const up = (bz - az) * (cx2 - ax) - (bx - ax) * (cz2 - az) > 0;
      if (up) t.idx.push(first + a, first + bb, first + c);
      else t.idx.push(first + a, first + c, first + bb);
    }

    // Rooftop mechanical / elevator penthouse boxes on larger flat-roofed buildings (all 4 corners verified inside footprint).
    if (!model && !isTerracotta && h >= 9 && absArea > 95) {
      const vx = -mainUn;
      const vn = mainUx;
      const hw = 1.4 + rand(b * 3 + 11) * 1.4;
      const hd = 1.1 + rand(b * 7 + 19) * 1.0;
      const boxH = h > 24 ? 1.8 + rand(b * 5 + 23) * 1.4 : 1.1 + rand(b * 5 + 23) * 0.9;
      const margin = 1.4;
      const fits =
        pointInPoly(cx + mainUx * (hw + margin) + vx * (hd + margin), cn + mainUn * (hw + margin) + vn * (hd + margin), xs, ns) &&
        pointInPoly(cx - mainUx * (hw + margin) + vx * (hd + margin), cn - mainUn * (hw + margin) + vn * (hd + margin), xs, ns) &&
        pointInPoly(cx + mainUx * (hw + margin) - vx * (hd + margin), cn + mainUn * (hw + margin) - vn * (hd + margin), xs, ns) &&
        pointInPoly(cx - mainUx * (hw + margin) - vx * (hd + margin), cn - mainUn * (hw + margin) - vn * (hd + margin), xs, ns);
      if (fits) {
        emitRoofBox(t, cx, cn, mainUx, mainUn, vx, vn, hw, hd, h, boxH, seed, centre);
        // Second smaller HVAC unit on very large roofs
        if (absArea > 260) {
          const ox = cx + mainUx * (hw + 2.8);
          const on = cn + mainUn * (hw + 2.8);
          const shw = 0.85, shd = 0.7;
          const fits2 =
            pointInPoly(ox + mainUx * (shw + 1) + vx * (shd + 1), on + mainUn * (shw + 1) + vn * (shd + 1), xs, ns) &&
            pointInPoly(ox - mainUx * (shw + 1) - vx * (shd + 1), on - mainUn * (shw + 1) - vn * (shd + 1), xs, ns);
          if (fits2) emitRoofBox(t, ox, on, mainUx, mainUn, vx, vn, shw, shd, h, 0.95, seed, centre);
        }
      }
    }
  });
  return [...tiles.values()].filter((t) => !t.empty).map((t) => t.finish());
}

const ROAD_COLORS: Record<string, number> = {
  motorway: 0x33363a, trunk: 0x36393d, primary: 0x3a3d42, secondary: 0x3d4045, tertiary: 0x414449,
  unclassified: 0x46494e, residential: 0x484b50, living_street: 0x7a756c, service: 0x4e5054,
  unknown: 0x56575a, track: 0x978870, pedestrian: 0xc2b8a6, footway: 0xb7ae9e, cycleway: 0x945648,
  path: 0xad9f87, steps: 0xbcb3a4,
};
// Draw order: paths below streets below main roads, a few centimetres apart.
const ROAD_LIFT: Record<string, number> = {
  footway: 0.06, path: 0.06, cycleway: 0.07, steps: 0.07, track: 0.06, pedestrian: 0.08,
  service: 0.1, unknown: 0.1, living_street: 0.11, residential: 0.12, unclassified: 0.12,
  tertiary: 0.14, secondary: 0.15, primary: 0.16, trunk: 0.17, motorway: 0.18,
};

const SIDEWALK_CLASSES = new Set(["primary", "secondary", "tertiary", "unclassified", "residential", "living_street"]);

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
    const hasSidewalk = !model && SIDEWALK_CLASSES.has(cls.name);
    const width = hasSidewalk ? cls.width_m + 2.4 : cls.width_m;
    // marking encoding: 0 = path/service, 0.5 = minor street w/ sidewalk, 1.0 = marked street w/ sidewalk, 1.2 = highway w/ markings, 2.0 = waterway
    const marking =
      cls.drivable && cls.width_m >= 9
        ? hasSidewalk ? 1.0 : 1.2
        : hasSidewalk ? 0.5 : 0;
    ribbon(t, pts, width, ROAD_LIFT[cls.name] ?? 0.1, color, marking);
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
      const meshes = buildRoads(data, 1200, req.look === "model");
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
