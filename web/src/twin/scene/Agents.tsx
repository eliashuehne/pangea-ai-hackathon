import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useState } from "react";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { RoadClass } from "../api";
import type { Polylines } from "../geometry.worker";
import type { AssetDetail } from "../viewPreferences";
import { beginFx, createAgentFx, endFx, nightFactor, pushFlare, pushGround } from "./agentFx";
import { useWorld } from "../world/context";
import { loadAgentAssets, type AgentAssets } from "./agentModels";

/**
 * A routable network built from road centre lines. Lines that share an end
 * point (to 0.5 m) are connected; agents walk a line and pick a random next one
 * at its end, avoiding a U-turn where they can.
 */
class Network {
  readonly cum: Float32Array;
  readonly length: Float32Array;
  readonly startNode: Int32Array;
  readonly endNode: Int32Array;
  readonly midX: Float32Array;
  readonly midZ: Float32Array;
  readonly exits: number[][] = [];
  readonly buckets = new Map<string, number[]>();
  readonly lines: number;

  constructor(readonly p: Polylines, minLength = 4) {
    const lines = p.offsets.length - 1;
    this.lines = lines;
    this.cum = new Float32Array(p.coords.length / 2);
    this.length = new Float32Array(lines);
    this.startNode = new Int32Array(lines);
    this.endNode = new Int32Array(lines);
    this.midX = new Float32Array(lines);
    this.midZ = new Float32Array(lines);
    const nodes = new Map<string, number>();
    const node = (x: number, z: number) => {
      const key = `${Math.round(x * 2)}:${Math.round(z * 2)}`;
      let id = nodes.get(key);
      if (id === undefined) {
        id = nodes.size;
        nodes.set(key, id);
        this.exits.push([]);
      }
      return id;
    };
    for (let l = 0; l < lines; l++) {
      const a = p.offsets[l];
      const b = p.offsets[l + 1];
      let s = 0;
      this.cum[a] = 0;
      for (let i = a + 1; i < b; i++) {
        s += Math.hypot(p.coords[i * 2] - p.coords[i * 2 - 2], p.coords[i * 2 + 1] - p.coords[i * 2 - 1]);
        this.cum[i] = s;
      }
      this.length[l] = s;
      const sn = node(p.coords[a * 2], p.coords[a * 2 + 1]);
      const en = node(p.coords[(b - 1) * 2], p.coords[(b - 1) * 2 + 1]);
      this.startNode[l] = sn;
      this.endNode[l] = en;
      const mx = p.coords[Math.floor((a + b) / 2) * 2];
      const mz = p.coords[Math.floor((a + b) / 2) * 2 + 1];
      this.midX[l] = mx;
      this.midZ[l] = mz;
      if (s < minLength) continue;
      // Exit encoded as line * 2 + direction (0 forward from start, 1 backward from end).
      this.exits[sn].push(l * 2);
      this.exits[en].push(l * 2 + 1);
      const key = `${Math.floor(mx / 400)}:${Math.floor(mz / 400)}`;
      let bucket = this.buckets.get(key);
      if (!bucket) this.buckets.set(key, (bucket = []));
      bucket.push(l);
    }
  }

  /** A random usable line within `radius` metres of (x, z), preferring lines inside `frustum`. */
  nearVisible(x: number, z: number, radius: number, frustum: THREE.Frustum, sphere: THREE.Sphere): number {
    let fallback = -1;
    for (let attempt = 0; attempt < 16; attempt++) {
      const a = Math.random() * Math.PI * 2;
      const r = Math.sqrt(Math.random()) * radius;
      const key = `${Math.floor((x + Math.cos(a) * r) / 400)}:${Math.floor((z + Math.sin(a) * r) / 400)}`;
      const bucket = this.buckets.get(key);
      if (!bucket?.length) continue;
      const l = bucket[Math.floor(Math.random() * bucket.length)];
      sphere.center.set(this.midX[l], 0, this.midZ[l]);
      sphere.radius = 120;
      if (frustum.intersectsSphere(sphere)) return l;
      fallback = l;
    }
    return fallback;
  }

  /** Position and heading at distance s along line l in direction dir. */
  sample(l: number, dir: number, s: number, out: Float32Array) {
    const a = this.p.offsets[l];
    const b = this.p.offsets[l + 1];
    const d = dir === 0 ? s : this.length[l] - s;
    let lo = a;
    let hi = b - 1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (this.cum[mid] <= d) lo = mid;
      else hi = mid;
    }
    const seg = this.cum[hi] - this.cum[lo] || 1;
    const t = Math.min(1, Math.max(0, (d - this.cum[lo]) / seg));
    const x0 = this.p.coords[lo * 2], z0 = this.p.coords[lo * 2 + 1];
    const x1 = this.p.coords[hi * 2], z1 = this.p.coords[hi * 2 + 1];
    let dx = (x1 - x0) / seg;
    let dz = (z1 - z0) / seg;
    if (dir === 1) {
      dx = -dx;
      dz = -dz;
    }
    out[0] = x0 + (x1 - x0) * t;
    out[1] = z0 + (z1 - z0) * t;
    out[2] = dx;
    out[3] = dz;
  }

  next(line: number, dir: number): [number, number] {
    const at = dir === 0 ? this.endNode[line] : this.startNode[line];
    const options = this.exits[at];
    if (!options.length) return [line, 1 - dir];
    let otherCount = 0;
    for (let i = 0; i < options.length; i++) {
      if (options[i] >> 1 !== line) otherCount++;
    }
    if (!otherCount) return [options[0] >> 1, options[0] & 1];
    let target = Math.floor(Math.random() * otherCount);
    for (let i = 0; i < options.length; i++) {
      const e = options[i];
      if (e >> 1 !== line) {
        if (target === 0) return [e >> 1, e & 1];
        target--;
      }
    }
    return [options[0] >> 1, options[0] & 1];
  }
}

interface AgentState {
  line: Int32Array;
  dir: Uint8Array;
  s: Float32Array;
  speed: Float32Array;
  phase: Float32Array;
  /** Smoothed heading for cars, plus a valid flag. */
  hx: Float32Array;
  hz: Float32Array;
  hasHeading: Uint8Array;
  /** Resolved frame position and raw tangent, written during the sim pass. */
  px: Float32Array;
  py: Float32Array;
  pz: Float32Array;
  tx: Float32Array;
  tz: Float32Array;
  /** Model index into the loaded assets, paint/outfit palette index, distance travelled. */
  model: Uint8Array;
  colorIdx: Uint8Array;
  dist: Float32Array;
  /** Seconds spent yielding at a junction, for the right-of-way timeout. */
  wait: Float32Array;
  /** Actual speed after acceleration limits, and seconds the brake lights stay on. */
  vel: Float32Array;
  brake: Float32Array;
}

function makeAgents(n: number): AgentState {
  return {
    line: new Int32Array(n).fill(-1),
    dir: new Uint8Array(n),
    s: new Float32Array(n),
    speed: new Float32Array(n),
    phase: new Float32Array(n).map(() => Math.random() * 100),
    hx: new Float32Array(n),
    hz: new Float32Array(n),
    hasHeading: new Uint8Array(n),
    px: new Float32Array(n),
    py: new Float32Array(n),
    pz: new Float32Array(n),
    tx: new Float32Array(n),
    tz: new Float32Array(n),
    model: new Uint8Array(n),
    colorIdx: new Uint8Array(n),
    dist: new Float32Array(n),
    wait: new Float32Array(n),
    vel: new Float32Array(n),
    brake: new Float32Array(n),
  };
}

/**
 * Occupancy hash shared by the cars and people Agents instances so each sees
 * the other's bodies. Rebuilt once per rendered frame from last-frame
 * positions; entries are agent index | (people ? PED_TAG : 0).
 */
const PED_TAG = 1 << 20;
const OCC = {
  fid: -1,
  map: new Map<number, number[]>(),
  sets: {} as Record<string, { agents: AgentState; active: number } | undefined>,
  overlaps: { carCar: 0, carPed: 0 },
};
const occKey = (x: number, z: number) => (Math.floor(x / 8) + 32768) * 65536 + (Math.floor(z / 8) + 32768);

function roadSurfaceY(width: number): number {
  if (width >= 14) return 0.16;
  if (width >= 9) return 0.14;
  if (width >= 5) return 0.12;
  return 0.06;
}

function srgb(hex: string) {
  return new THREE.Color(hex);
}

/** A small car, 4.3 m long along +X; `detail === "high"` uses rounded bodywork and lights. */
function carGeometry(detail: AssetDetail): THREE.BufferGeometry {
  const paint = srgb("#ffffff");
  const glass = srgb("#1c2228");
  const tyre = srgb("#141414");
  const light = srgb("#fff3d0");
  const tail = srgb("#a01010");
  const parts: THREE.BufferGeometry[] = [];
  const add = (g: THREE.BufferGeometry, c: THREE.Color) => {
    const nonIdx = g.index ? g.toNonIndexed() : g;
    if (nonIdx !== g) g.dispose();
    const colors = new Float32Array(nonIdx.attributes.position.count * 3);
    for (let i = 0; i < colors.length; i += 3) colors.set([c.r, c.g, c.b], i);
    nonIdx.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    nonIdx.deleteAttribute("uv");
    parts.push(nonIdx);
  };
  if (detail === "high") {
    add(new RoundedBoxGeometry(4.3, 0.75, 1.8, 2, 0.22).translate(0, 0.7, 0), paint);
    add(new RoundedBoxGeometry(2.3, 0.62, 1.62, 2, 0.2).translate(-0.25, 1.32, 0), glass);
    add(new RoundedBoxGeometry(2.0, 0.08, 1.5, 1, 0.03).translate(-0.25, 1.64, 0), paint);
    for (const [x, z] of [[1.35, 0.82], [1.35, -0.82], [-1.35, 0.82], [-1.35, -0.82]]) {
      add(new THREE.CylinderGeometry(0.34, 0.34, 0.24, 12).rotateX(Math.PI / 2).translate(x, 0.34, z), tyre);
    }
    for (const z of [0.6, -0.6]) {
      add(new THREE.BoxGeometry(0.06, 0.16, 0.36).translate(2.15, 0.78, z), light);
      add(new THREE.BoxGeometry(0.06, 0.14, 0.36).translate(-2.15, 0.82, z), tail);
    }
  } else {
    add(new THREE.BoxGeometry(4.2, 0.68, 1.78).translate(0, 0.66, 0), paint);
    add(new THREE.BoxGeometry(2.2, 0.56, 1.56).translate(-0.22, 1.26, 0), glass);
    for (const [x, z] of [[1.35, 0.82], [1.35, -0.82], [-1.35, 0.82], [-1.35, -0.82]]) {
      add(new THREE.CylinderGeometry(0.34, 0.34, 0.24, 6).rotateX(Math.PI / 2).translate(x, 0.34, z), tyre);
    }
  }
  const merged = mergeGeometries(parts)!;
  for (const p of parts) p.dispose();
  return merged;
}

/** A pedestrian of about 1.75 m: body and legs, head separate so it can take a skin colour. */
function personGeometry(detail: AssetDetail): { body: THREE.BufferGeometry; head: THREE.BufferGeometry } {
  if (detail === "high") {
    const t = new THREE.CapsuleGeometry(0.2, 0.55, 3, 8).translate(0, 1.15, 0);
    const l = new THREE.CapsuleGeometry(0.15, 0.7, 3, 8).scale(1.15, 1, 0.8).translate(0, 0.5, 0);
    const tni = t.toNonIndexed();
    const lni = l.toNonIndexed();
    t.dispose();
    l.dispose();
    const body = mergeGeometries([tni, lni])!;
    tni.dispose();
    lni.dispose();
    const head = new THREE.SphereGeometry(0.13, 10, 8).translate(0, 1.64, 0);
    return { body, head };
  }
  const t = new THREE.CylinderGeometry(0.19, 0.16, 0.75, 5).translate(0, 1.12, 0);
  const l = new THREE.CylinderGeometry(0.15, 0.12, 0.75, 5).scale(1.15, 1, 0.8).translate(0, 0.38, 0);
  const tni = t.toNonIndexed();
  const lni = l.toNonIndexed();
  t.dispose();
  l.dispose();
  const body = mergeGeometries([tni, lni])!;
  tni.dispose();
  lni.dispose();
  const head = new THREE.SphereGeometry(0.13, 6, 5).translate(0, 1.64, 0);
  return { body, head };
}

/** Weighted Valencia paint palette: whites and greys dominate, then black. */
const PAINTS: { color: THREE.Color; weight: number }[] = [
  { color: srgb("#f4f4f2"), weight: 18 }, // white
  { color: srgb("#dcdcd8"), weight: 12 }, // off-white
  { color: srgb("#8a8d91"), weight: 16 }, // grey
  { color: srgb("#b8b9bb"), weight: 14 }, // silver
  { color: srgb("#17181a"), weight: 18 }, // black
  { color: srgb("#1e3a6e"), weight: 8 }, // dark blue
  { color: srgb("#9e1b1b"), weight: 6 }, // red
  { color: srgb("#3b5f4a"), weight: 3 }, // green
  { color: srgb("#c7c2b6"), weight: 3 }, // beige
  { color: srgb("#5a4a3a"), weight: 2 }, // brown
];
const PAINT_TOTAL = PAINTS.reduce((s, p) => s + p.weight, 0);
const WHITE = srgb("#ffffff");
const SHIRTS = ["#2f4b7c", "#c84c3c", "#e8e2d4", "#3c3c3c", "#6a8f5a", "#d9a441", "#7b5ea7", "#4f8fb8", "#b5651d", "#f0f0f0"];
const SKIN = ["#f1c9a5", "#e0ac83", "#c68c62", "#8d5a3b", "#5c3a24"];

function pickWeightedColor(items: { color: THREE.Color; weight: number }[], total: number): number {
  let r = Math.random() * total;
  for (let i = 0; i < items.length; i++) {
    r -= items[i].weight;
    if (r <= 0) return i;
  }
  return 0;
}

interface Props {
  roads: Polylines;
  classes: RoadClass[];
  target: React.RefObject<THREE.Vector3>;
  count: number;
  kind: "cars" | "people";
  assetDetail?: AssetDetail;
  castShadow?: boolean;
  /** Time of day: head and tail lamps light up at golden hour and night. */
  time?: "day" | "golden" | "night";
}

interface WheelTransform {
  position: THREE.Vector3;
  rest: THREE.Quaternion;
  scale: THREE.Vector3;
  front: boolean;
  radius: number;
}

interface CarPools {
  /** Per car model: one InstancedMesh per body part plus wheel meshes. */
  near: { parts: THREE.InstancedMesh[]; paint: boolean[]; wheelMeshes: THREE.InstancedMesh[]; wheelTransforms: WheelTransform[][] }[];
  mid: { parts: THREE.InstancedMesh[]; paint: boolean[] }[];
}

interface PersonPools {
  /** Per person model: one InstancedMesh per skinned part, sharing aAnim slots. */
  near: { parts: THREE.InstancedMesh[] }[];
  mid: { parts: THREE.InstancedMesh[] }[];
  uniforms: { uTime: { value: number } }[];
}

function instanced(geometry: THREE.BufferGeometry, material: THREE.Material, cap: number): THREE.InstancedMesh {
  const im = new THREE.InstancedMesh(geometry, material, Math.max(1, cap));
  im.frustumCulled = false;
  im.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  return im;
}

/**
 * Cars on the drivable network and skinned walking people on paths.
 * Keeps the Network simulation of the simple proxies (with smooth heading,
 * car-following and road-height fixes) and renders three distance tiers:
 * real GLB models near, their lod2 mid-range, and the classic proxies far.
 * While the assets load (or if loading fails) everything uses the proxies.
 */
export function Agents({ roads, classes, target, count, kind, assetDetail = "efficient", castShadow = false, time: timeOfDay = "day" }: Props) {
  const world = useWorld();
  const gl = useThree((s) => s.gl);
  const net = useMemo(() => new Network(roads, kind === "cars" ? 8 : 3), [roads, kind]);
  const agents = useMemo(() => makeAgents(count), [count]);

  const [assets, setAssets] = useState<AgentAssets | null>(null);
  useEffect(() => {
    let dead = false;
    loadAgentAssets(gl)
      .then((a) => !dead && setAssets(a))
      .catch(() => {});
    return () => {
      dead = true;
    };
  }, [gl]);

  const efficient = assetDetail === "efficient";
  const nearCap = kind === "cars" ? (efficient ? 12 : 24) : efficient ? 40 : 80;
  const nearRadius = kind === "cars" ? 70 : 60;
  const midRadius = kind === "cars" ? 700 : 250;
  // Mid tier can hold most of the active agents when the camera sits between
  // the two radii; weight the allocation so total memory stays bounded.
  const modelList = assets ? (kind === "cars" ? assets.cars : assets.people) : null;
  const weightTotal = modelList ? modelList.reduce((s, m) => s + m.weight, 0) : 1;
  const midCap = (m: number) => Math.min(count, Math.ceil(count * 0.9 * ((modelList![m].weight + 6) / weightTotal)) + 8);

  // Fallback proxies (also the far tier once models are loaded).
  const fallback = useMemo(() => {
    if (kind === "cars") {
      const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.35, metalness: 0.25 });
      const geo = carGeometry(assetDetail);
      const mesh = instanced(geo, mat, count);
      for (let i = 0; i < count; i++) mesh.setColorAt(i, WHITE);
      return { meshes: [mesh], geometries: [geo], materials: [mat] };
    }
    const { body, head } = personGeometry(assetDetail);
    const plain = new THREE.MeshStandardMaterial({ roughness: 0.8 });
    const bodies = instanced(body, plain, count);
    const heads = instanced(head, plain, count);
    heads.instanceMatrix = bodies.instanceMatrix;
    for (let i = 0; i < count; i++) {
      bodies.setColorAt(i, srgb(SHIRTS[i % SHIRTS.length]));
      heads.setColorAt(i, srgb(SKIN[(i * 7) % SKIN.length]));
    }
    return { meshes: [bodies, heads], geometries: [body, head], materials: [plain] };
  }, [count, kind, assetDetail]);

  // Instanced pools built once the GLB assets resolve.
  const pools = useMemo((): CarPools | PersonPools | null => {
    if (!assets) return null;
    if (kind === "cars") {
      const near = assets.cars.map((m) => {
        const lod = efficient ? m.nearEff : m.near;
        const parts = lod.parts.map((p) => {
          const im = instanced(p.geometry, p.material, nearCap);
          im.userData.tier = "car-near";
          if (p.paint) im.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, nearCap) * 3), 3);
          return im;
        });
        // Wheels sharing a geometry go into one InstancedMesh; each car slot
        // writes as many instances as the group has wheel positions.
        const groups = new Map<THREE.BufferGeometry, { material: THREE.Material; transforms: WheelTransform[] }>();
        for (const w of lod.wheels) {
          let g = groups.get(w.geometry);
          if (!g) groups.set(w.geometry, (g = { material: w.material, transforms: [] }));
          g.transforms.push({ position: w.position, rest: w.rest, scale: w.scale, front: w.front, radius: w.radius });
        }
        const wheelMeshes: THREE.InstancedMesh[] = [];
        const wheelTransforms: WheelTransform[][] = [];
        for (const [geo, g] of groups) {
          const im = instanced(geo, g.material, nearCap * g.transforms.length);
          im.userData.tier = "car-near";
          wheelMeshes.push(im);
          wheelTransforms.push(g.transforms);
        }
        return { parts, paint: lod.parts.map((p) => p.paint), wheelMeshes, wheelTransforms };
      });
      const mid = assets.cars.map((m, mi) => ({
        parts: m.mid.parts.map((p) => {
          const im = instanced(p.geometry, p.material, midCap(mi));
          im.userData.tier = "car-mid";
          if (p.paint) im.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, midCap(mi)) * 3), 3);
          return im;
        }),
        paint: m.mid.parts.map((p) => p.paint),
      }));
      return { near, mid } as CarPools;
    }
    const uniforms: { uTime: { value: number } }[] = [];
    const build = (pick: (m: AgentAssets["people"][number]) => { parts: { geometry: THREE.BufferGeometry; material: THREE.Material; depthMaterial: THREE.Material; uniforms: { uTime: { value: number } }[] }[] }) =>
      assets.people.map((m) => {
        const lod = pick(m);
        for (const p of lod.parts) uniforms.push(...p.uniforms);
        return {
          parts: lod.parts.map((p) => {
            // The efficient tier can reuse the mid model, but each pool writes its own animation slots.
            const geometry = p.geometry.clone();
            const anim = new THREE.InstancedBufferAttribute(new Float32Array(Math.max(1, nearCap) * 2), 2);
            anim.setUsage(THREE.DynamicDrawUsage);
            geometry.setAttribute("aAnim", anim);
            const im = instanced(geometry, p.material, nearCap);
            im.customDepthMaterial = p.depthMaterial;
            return im;
          }),
        };
      });
    const near = build((m) => (efficient ? m.mid : m.near));
    const mid = build((m) => m.mid);
    for (const p of near) for (const im of p.parts) im.userData.tier = "person-near";
    for (const p of mid) for (const im of p.parts) im.userData.tier = "person-mid";
    return { near, mid, uniforms } as PersonPools;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assets, kind, nearCap, efficient, count]);

  useEffect(() => {
    return () => {
      for (const g of fallback.geometries) g.dispose();
      for (const m of fallback.materials) m.dispose();
    };
  }, [fallback]);

  useEffect(() => {
    if (!pools || !("uniforms" in pools)) return;
    return () => {
      for (const pool of [...pools.near, ...pools.mid]) {
        for (const mesh of pool.parts) {
          mesh.dispose();
          mesh.geometry.dispose();
        }
      }
    };
  }, [pools]);

  // Contact shadows for every near and mid agent; lamps for cars within LIGHT_RADIUS.
  const fx = useMemo(() => createAgentFx(Math.min(count, 1400), kind === "cars" ? Math.min(count, 400) : 0), [count, kind]);
  useEffect(() => () => fx.dispose(), [fx]);
  const night = nightFactor(timeOfDay);

  const rendered: THREE.InstancedMesh[] = [...fallback.meshes];
  if (pools) {
    const tiers: { parts: THREE.InstancedMesh[]; wheelMeshes?: THREE.InstancedMesh[] }[][] = [pools.near, pools.mid];
    for (const tier of tiers) {
      for (const pool of tier) rendered.push(...pool.parts);
      for (const pool of tier) {
        if (pool.wheelMeshes) rendered.push(...pool.wheelMeshes);
      }
    }
  }

  const tmp = useMemo(() => new Float32Array(4), []);
  // DEV lineup: ?lineup parks one of each model in a row for visual checks.
  const lineup = useMemo(
    () => import.meta.env.DEV && typeof window !== "undefined" && new URLSearchParams(window.location.search).has("lineup"),
    [],
  );
  const spawnCursor = useMemo(() => ({ i: 0 }), []);
  const scratch = useMemo(
    () => ({
      projScreen: new THREE.Matrix4(),
      frustum: new THREE.Frustum(),
      sphere: new THREE.Sphere(new THREE.Vector3(), 120),
      lineCars: new Map<number, number[]>(),
      lastTiers: { near: 0, mid: 0, far: 0 },
      looksAssigned: false,
      nearSel: [] as { d: number; i: number }[],
      counters: new Int32Array(64),
      m: new THREE.Matrix4(),
      m2: new THREE.Matrix4(),
      q: new THREE.Quaternion(),
      q2: new THREE.Quaternion(),
      color: new THREE.Color(),
    }),
    [],
  );

  // Model and paint/outfit choices per agent, stable until it re-homes.
  const assignLook = (i: number, width: number) => {
    if (!modelList) {
      agents.colorIdx[i] = pickWeightedColor(PAINTS, PAINT_TOTAL);
      return;
    }
    if (kind === "cars") {
      const cars = assets!.cars;
      let mi = 0;
      for (let attempt = 0; attempt < 8; attempt++) {
        let r = Math.random() * weightTotal;
        mi = 0;
        for (let m = 0; m < cars.length; m++) {
          r -= cars[m].weight;
          if (r <= 0) {
            mi = m;
            break;
          }
        }
        if (cars[mi].minWidth <= width) break;
      }
      if (cars[mi].minWidth > width) mi = 0; // hatchback fallback
      agents.model[i] = mi;
      agents.colorIdx[i] = cars[mi].forceWhite ? 0 : pickWeightedColor(PAINTS, PAINT_TOTAL);
    } else {
      let r = Math.random() * weightTotal;
      let mi = 0;
      for (let m = 0; m < assets!.people.length; m++) {
        r -= assets!.people[m].weight;
        if (r <= 0) {
          mi = m;
          break;
        }
      }
      agents.model[i] = mi;
      agents.colorIdx[i] = Math.floor(Math.random() * 240);
    }
  };

  useFrame((state, delta) => {
    if (import.meta.env.DEV && kind === "cars") {
      // info resets every render pass; with postprocessing the last pass is a
      // fullscreen quad, so accumulate manually to count the whole frame.
      state.gl.info.autoReset = false;
      const info = state.gl.info.render;
      const w = window as unknown as { __agentStats?: { calls: number; triangles: number; frames: number; tiers?: unknown; overlaps?: unknown } };
      w.__agentStats = { calls: info.calls, triangles: info.triangles, frames: (w.__agentStats?.frames ?? 0) + 1, tiers: scratch.lastTiers, overlaps: { ...OCC.overlaps } };
      // Count bodies intersecting this frame: car-car within a 2.2 m box,
      // car-person within 1.2 m. Pairs are deduplicated by entry order.
      for (const arr of OCC.map.values()) {
        for (let x = 0; x < arr.length; x++) {
          const et = arr[x] & PED_TAG ? "people" : "cars";
          const ei = arr[x] & (PED_TAG - 1);
          const s1 = OCC.sets[et]!.agents;
          for (let y = x + 1; y < arr.length; y++) {
            const et2 = arr[y] & PED_TAG ? "people" : "cars";
            const ei2 = arr[y] & (PED_TAG - 1);
            const s2 = OCC.sets[et2]!.agents;
            const dx = Math.abs(s2.px[ei2] - s1.px[ei]);
            const dz = Math.abs(s2.pz[ei2] - s1.pz[ei]);
            if (et === "cars" && et2 === "cars") {
              if (dx < 2.2 && dz < 2.2) OCC.overlaps.carCar++;
            } else if (dx * dx + dz * dz < 1.44) {
              OCC.overlaps.carPed++;
            }
          }
        }
      }
      state.gl.info.reset();
    }
    if (count <= 0) return;
    const t = target.current;
    if (!t) return;
    const camDist = state.camera.position.distanceTo(t);
    const maxDist = kind === "cars" ? 6000 : 1500;
    const fadeStart = kind === "cars" ? 1800 : 450;
    let active = count;
    if (camDist > maxDist) {
      active = 0;
    } else if (camDist > fadeStart) {
      const k = 1 - (camDist - fadeStart) / (maxDist - fadeStart);
      active = Math.max(1, Math.round(count * (kind === "cars" ? Math.max(0.12, k) : k)));
    }

    const showShadows = castShadow && camDist < (kind === "cars" ? 1800 : 600);
    const meshes = fallback.meshes;
    if (active === 0) {
      for (const mesh of rendered) mesh.visible = false;
      return;
    }

    const dt = Math.min(delta, 0.1);
    const time = state.clock.elapsedTime;
    state.camera.updateMatrixWorld();
    scratch.projScreen.multiplyMatrices(state.camera.projectionMatrix, state.camera.matrixWorldInverse);
    scratch.frustum.setFromProjectionMatrix(scratch.projScreen);
    const cam = state.camera.position;

    // Agents spawned before the models finished loading were all assigned
    // model 0; re-roll looks once the model list exists so the mix is right.
    if (modelList && !scratch.looksAssigned) {
      scratch.looksAssigned = true;
      for (let i = 0; i < count; i++) {
        const l = agents.line[i];
        assignLook(i, l >= 0 ? classes[roads.classes[l]].width_m : 0);
      }
    }

    const radius = Math.min(Math.max(450, camDist * 1.15), 3500);

    // Per-line lookup, built before re-homing so new cars keep their distance:
    // trailing cars slow down instead of overlapping, and a spawn spot is
    // rejected when a car already stands there.
    const lineCars = scratch.lineCars;
    if (kind === "cars") {
      for (const arr of lineCars.values()) arr.length = 0;
      for (let i = 0; i < active; i++) {
        const l = agents.line[i];
        if (l < 0) continue;
        let bucket = lineCars.get(l);
        if (!bucket) lineCars.set(l, (bucket = []));
        bucket.push(i);
      }
    }

    const rehomeBudget = Math.min(active, 48);
    // Re-home a few active agents per frame if unset, far from view, or outside the viewport frustum.
    for (let k = 0; k < rehomeBudget; k++) {
      const i = spawnCursor.i % active;
      spawnCursor.i = (spawnCursor.i + 1) % active;
      let far = agents.line[i] < 0;
      if (!far) {
        net.sample(agents.line[i], agents.dir[i], agents.s[i], tmp);
        const dist = Math.hypot(tmp[0] - t.x, tmp[1] - t.z);
        scratch.sphere.center.set(tmp[0], 0, tmp[1]);
        scratch.sphere.radius = 120;
        far = dist > radius * 1.2 || !scratch.frustum.intersectsSphere(scratch.sphere);
      }
      if (far) {
        // Cars keep moderate traffic: a spot within 15 m of a car on the same
        // line and direction is rejected, and a line that is already full for
        // its length is skipped (roughly one car per 32 m of lane on main
        // roads, per 55 m on small streets, both directions together).
        for (let attempt = 0; attempt < 2; attempt++) {
          const l = net.nearVisible(t.x, t.z, radius, scratch.frustum, scratch.sphere);
          if (l < 0) break;
          const dir = Math.random() < 0.5 ? 0 : 1;
          const s = Math.random() * net.length[l];
          if (kind === "cars") {
            const cls0 = classes[roads.classes[l]];
            const spacing = cls0.width_m >= 9 ? 32 : 55;
            const bucket = lineCars.get(l);
            const occupancy = bucket ? bucket.length : 0;
            let crowded = occupancy >= Math.max(1, Math.floor(net.length[l] / spacing));
            if (!crowded && bucket) {
              for (let j = 0; j < bucket.length; j++) {
                const o = bucket[j];
                if (agents.dir[o] === dir && Math.abs(agents.s[o] - s) < 15) {
                  crowded = true;
                  break;
                }
              }
            }
            if (crowded) continue;
            bucket?.push(i);
          }
          agents.line[i] = l;
          agents.dir[i] = dir;
          agents.s[i] = s;
          agents.hasHeading[i] = 0;
          agents.wait[i] = 0;
          const cls = classes[roads.classes[l]];
          agents.speed[i] = kind === "cars"
            ? (cls.width_m >= 14 ? 13 : cls.width_m >= 9 ? 10 : 7) * (0.8 + Math.random() * 0.4)
            : 1.1 + Math.random() * 0.5;
          assignLook(i, cls.width_m);
          break;
        }
      }
    }

    // Shared occupancy: first instance to run this frame rebuilds the hash
    // from last-frame positions of both instances.
    OCC.sets[kind] = { agents, active };
    const fid = state.clock.elapsedTime;
    if (OCC.fid !== fid) {
      OCC.fid = fid;
      for (const arr of OCC.map.values()) arr.length = 0;
      OCC.overlaps.carCar = 0;
      OCC.overlaps.carPed = 0;
      for (const k2 of ["cars", "people"] as const) {
        const s = OCC.sets[k2];
        if (!s) continue;
        const tag = k2 === "people" ? PED_TAG : 0;
        for (let i = 0; i < s.active; i++) {
          if (s.agents.line[i] < 0) continue;
          const key = occKey(s.agents.px[i], s.agents.pz[i]);
          let arr = OCC.map.get(key);
          if (!arr) OCC.map.set(key, (arr = []));
          arr.push(i | tag);
        }
      }
    }

    const steerRate = Math.min(1, dt * 8.5);
    for (let i = 0; i < active; i++) {
      let l = agents.line[i];
      if (l < 0) {
        agents.py[i] = -1000;
        continue;
      }

      let stepSpeed = agents.speed[i];
      // Occupancy corridor ahead: covers any line, so junctions work.
      {
        const hx0 = kind === "cars" ? agents.hx[i] : agents.tx[i];
        const hz0 = kind === "cars" ? agents.hz[i] : agents.tz[i];
        const len = kind === "cars" ? Math.max(6, agents.speed[i] * 1.2) : 1.5;
        const halfW = kind === "cars" ? 2.3 : 0.75;
        let nearest = Infinity;
        let carBlocker = -1;
        for (let d = 0; d <= len; d += 4) {
          const cx = agents.px[i] + hx0 * d;
          const cz = agents.pz[i] + hz0 * d;
          for (let gx = -1; gx <= 1; gx++) {
            for (let gz = -1; gz <= 1; gz++) {
              const arr = OCC.map.get(occKey(cx + gx * 8, cz + gz * 8));
              if (!arr) continue;
              for (const e of arr) {
                const tag = e & PED_TAG ? "people" : "cars";
                const ei = e & (PED_TAG - 1);
                const s2 = OCC.sets[tag];
                if (!s2 || ei === i) continue;
                const dx = s2.agents.px[ei] - agents.px[i];
                const dz = s2.agents.pz[ei] - agents.pz[i];
                const along = dx * hx0 + dz * hz0;
                if (along <= 0.4 || along > len) continue;
                const lat = Math.abs(dx * hz0 - dz * hx0);
                if (lat > halfW) continue;
                if (kind === "cars" && tag === "cars" && ei > i) continue; // lower id keeps right of way
                if (tag === "cars") carBlocker = ei;
                if (along < nearest) nearest = along;
              }
            }
          }
        }
        if (nearest < Infinity) {
          const stuck = carBlocker >= 0 && nearest >= 3 && agents.wait[i] >= 4;
          if (!stuck) {
            agents.wait[i] += dt;
            stepSpeed *= Math.max(0, Math.min(1, (nearest - 1.5) / (len * 0.5)));
          } else {
            agents.wait[i] = 0;
          }
        } else {
          agents.wait[i] = 0;
        }
      }
      if (kind === "cars") {
        const bucket = lineCars.get(l);
        if (bucket && bucket.length > 1) {
          const dir = agents.dir[i];
          const s = agents.s[i];
          let minGap = Infinity;
          for (let j = 0; j < bucket.length; j++) {
            const other = bucket[j];
            if (other === i || agents.dir[other] !== dir) continue;
            const gap = agents.s[other] - s;
            if (gap > 0 && gap < minGap) minGap = gap;
          }
          // Stop with a visible gap ahead: longer vehicles (vans, buses)
          // read as overlapping already below ~9 m.
          if (minGap < 12.5) {
            stepSpeed *= Math.max(0.08, (minGap - 8.5) / 4);
          }
        }
      }

      if (kind === "cars") {
        // Pull away gently (2.5 m/s2) but brake at once, so following gaps stay safe.
        // Brake lights stay on briefly after a real slow-down or while standing.
        const v = agents.vel[i];
        if (stepSpeed < v - 3 * dt || stepSpeed < 0.5) agents.brake[i] = 0.6;
        else agents.brake[i] = Math.max(0, agents.brake[i] - dt);
        stepSpeed = Math.min(stepSpeed, v + 2.5 * dt);
        agents.vel[i] = stepSpeed;
      }
      agents.s[i] += stepSpeed * dt;
      agents.dist[i] += stepSpeed * dt;
      let guard = 0;
      while (agents.s[i] > net.length[l] && guard++ < 4) {
        const [nl, nd] = net.next(l, agents.dir[i]);
        if (kind === "cars") {
          // Junction etiquette: wait instead of driving into cars that already
          // occupy the start of the next line.
          const nb = lineCars.get(nl);
          let blocked = false;
          if (nb) {
            for (let j = 0; j < nb.length; j++) {
              const o = nb[j];
              if (o !== i && agents.dir[o] === nd && agents.s[o] < 10) {
                blocked = true;
                break;
              }
            }
          }
          if (blocked) {
            agents.s[i] = net.length[l];
            break;
          }
          // Hand the slot over: leave this line's bucket, join the next one.
          const ob = lineCars.get(l);
          if (ob) {
            const idx = ob.indexOf(i);
            if (idx >= 0) ob.splice(idx, 1);
          }
          let nbl = lineCars.get(nl);
          if (!nbl) lineCars.set(nl, (nbl = []));
          nbl.push(i);
        }
        agents.s[i] -= net.length[l];
        l = nl;
        agents.line[i] = nl;
        agents.dir[i] = nd;
      }
      net.sample(l, agents.dir[i], Math.min(agents.s[i], net.length[l]), tmp);
      const [x, z, tx, tz] = tmp;

      let hx = tx;
      let hz = tz;
      if (kind === "cars") {
        if (agents.hasHeading[i]) {
          const nx = agents.hx[i] + (tx - agents.hx[i]) * steerRate;
          const nz = agents.hz[i] + (tz - agents.hz[i]) * steerRate;
          const len = Math.hypot(nx, nz) || 1;
          hx = nx / len;
          hz = nz / len;
        }
        agents.hx[i] = hx;
        agents.hz[i] = hz;
        agents.hasHeading[i] = 1;
      }

      // Keep right (Spain): offset along the right-hand vector (-tz, tx).
      const width = classes[roads.classes[l]].width_m;
      const carOff = Math.max(1.4, width / 4);
      const edge = Math.max(0.35, width / 2 - 0.45);
      // Walkers keep clear of the lane cars use: beyond car offset + 2 m when
      // the street is wide enough, clamped to the edge on narrow ones.
      const side = kind === "cars"
        ? carOff
        : (carOff + 2.0 < edge ? carOff + 2.0 + (edge - carOff - 2.0) * (agents.phase[i] % 1) : edge);
      const px = x - tz * side;
      const pz = z + tx * side;
      agents.px[i] = px;
      agents.pz[i] = pz;
      agents.py[i] = world.terrain ? world.surfaceY(px, pz) + 0.03 : roadSurfaceY(width);
      agents.tx[i] = tx;
      agents.tz[i] = tz;
    }

    if (lineup && kind === "cars" && pools) {
      // One of each model in a parked row across the view target, facing +Z.
      const row = Math.min(assets!.cars.length, active);
      for (let i = 0; i < row; i++) {
        agents.model[i] = i;
        agents.colorIdx[i] = (i * 7) % PAINTS.length;
        agents.px[i] = t.x - (row - 1) * 3.5 + i * 7;
        agents.pz[i] = t.z;
        agents.py[i] = roadSurfaceY(9);
        agents.hx[i] = 0;
        agents.hz[i] = 1;
        agents.tx[i] = 0;
        agents.tz[i] = 1;
        agents.dist[i] = 0;
      }
    }

    if (!pools) {
      // Pre-asset fallback: everything renders as the classic proxy.
      const arr = meshes[0].instanceMatrix.array as Float32Array;
      for (let i = 0; i < active; i++) {
        const o = i * 16;
        if (agents.line[i] < 0) {
          arr[o + 13] = -1000;
          continue;
        }
        const hx = kind === "cars" ? agents.hx[i] : agents.tx[i];
        const hz = kind === "cars" ? agents.hz[i] : agents.tz[i];
        arr[o] = hx; arr[o + 1] = 0; arr[o + 2] = hz; arr[o + 3] = 0;
        arr[o + 4] = 0; arr[o + 5] = 1; arr[o + 6] = 0; arr[o + 7] = 0;
        arr[o + 8] = -hz; arr[o + 9] = 0; arr[o + 10] = hx; arr[o + 11] = 0;
        arr[o + 12] = agents.px[i];
        arr[o + 13] = agents.py[i] + (kind === "people" ? Math.abs(Math.sin(time * 7 + agents.phase[i])) * 0.05 : 0);
        arr[o + 14] = agents.pz[i]; arr[o + 15] = 1;
        if (kind === "cars" && meshes[0].instanceColor) {
          const c = PAINTS[agents.colorIdx[i]].color;
          meshes[0].setColorAt(i, c);
        }
      }
      meshes[0].count = active;
      meshes[0].visible = true;
      meshes[0].castShadow = showShadows;
      meshes[0].instanceMatrix.needsUpdate = true;
      if (meshes[0].instanceColor) meshes[0].instanceColor.needsUpdate = true;
      for (let m = 1; m < meshes.length; m++) {
        meshes[m].count = active;
        meshes[m].visible = true;
        meshes[m].castShadow = showShadows;
      }
      return;
    }

    // Tiered write: near models, mid lod2, far proxy.
    const counts = scratch.counters.fill(0);
    const nearSel = scratch.nearSel;
    nearSel.length = 0;
    const nr2 = nearRadius * nearRadius;
    for (let i = 0; i < active; i++) {
      if (agents.line[i] < 0) continue;
      const dx = agents.px[i] - cam.x;
      const dz = agents.pz[i] - cam.z;
      const d2 = dx * dx + dz * dz;
      if (d2 < nr2) {
        if (nearSel.length < nearCap) nearSel.push({ d: d2, i });
        else {
          let worst = 0;
          for (let k = 1; k < nearSel.length; k++) if (nearSel[k].d > nearSel[worst].d) worst = k;
          if (d2 < nearSel[worst].d) nearSel[worst] = { d: d2, i };
        }
      }
    }
    const nearSet = new Set<number>();
    for (const e of nearSel) nearSet.add(e.i);

    const mr2 = midRadius * midRadius;
    const arr = meshes[0].instanceMatrix.array as Float32Array;
    const m = scratch.m;
    const m2 = scratch.m2;
    const q = scratch.q;
    const q2 = scratch.q2;
    const color = scratch.color;
    const carPools = kind === "cars" ? (pools as CarPools) : null;
    const personPools = kind === "people" ? (pools as PersonPools) : null;
    if (personPools) for (const u of personPools.uniforms) u.uTime.value = time;

    beginFx(fx);
    const lr2 = LIGHT_RADIUS * LIGHT_RADIUS;
    const shadowA = 0.65 - 0.25 * night;
    const pushAgentFx = (i: number, mi: number, d2: number) => {
      const px = agents.px[i];
      const pz = agents.pz[i];
      const y = agents.py[i] + 0.03;
      if (kind === "people") {
        pushGround(fx.shadows, px, y, pz, agents.tx[i], agents.tz[i], 1.1, 0.9, shadowA * 0.8, 0.1, 0, 0);
        return;
      }
      const L = assets!.cars[mi].lamps;
      const hx = agents.hx[i];
      const hz = agents.hz[i];
      // Model space under m: world = p + heading * x + (-hz, hx) * z.
      const cx = (L.frontX + L.rearX) / 2;
      pushGround(fx.shadows, px + hx * cx, y, pz + hz * cx, hx, hz, L.length * 1.3, L.width * 1.6, shadowA, 0.15, 0, 0);
      if (d2 > lr2) return;
      const brake = agents.brake[i] > 0 ? 1 : 0;
      // Flares keep a minimum size on screen, so lamps still read from a few hundred metres.
      const grow = Math.max(1, Math.sqrt(d2) * 0.012);
      const tail = night * 0.7 + brake * (0.8 + night * 0.6);
      const head = night;
      const lx = (ox: number, oz: number) => px + hx * ox - hz * oz;
      const lz = (ox: number, oz: number) => pz + hz * ox + hx * oz;
      const ly = agents.py[i];
      if (head > 0.01) {
        const [fx0, fy, fz] = L.front;
        for (const sgn of [-1, 1]) pushFlare(fx.flares, lx(fx0, fz * sgn), ly + fy, lz(fx0, fz * sgn), 0.55 * grow, 1.0, 0.92, 0.78, head * 1.6);
        if (night > 0.5) {
          const reach = 18;
          const bx = L.frontX + reach / 2;
          pushGround(fx.beams, lx(bx, 0), y + 0.01, lz(bx, 0), hx, hz, reach, L.width * 2.4, 1.0, 0.86, 0.62, 0.3 * night);
        }
      }
      if (tail > 0.01) {
        const [rx, ry, rz] = L.rear;
        for (const sgn of [-1, 1]) pushFlare(fx.flares, lx(rx, rz * sgn), ly + ry, lz(rx, rz * sgn), (0.35 + brake * 0.15) * grow, 1.0, 0.06, 0.03, tail * 1.4);
        if (night > 0.5) pushGround(fx.beams, lx(L.rearX - 1.5, 0), y + 0.01, lz(L.rearX - 1.5, 0), -hx, -hz, 3.5, L.width * 1.4, 1.0, 0.05, 0.02, 0.35 * tail);
      }
    };

    let farCount = 0;
    for (let i = 0; i < active; i++) {
      if (agents.line[i] < 0) continue;
      const px = agents.px[i];
      const pz = agents.pz[i];
      const dx = px - cam.x;
      const dz = pz - cam.z;
      const d2 = dx * dx + dz * dz;
      const mi = agents.model[i];
      const hx = kind === "cars" ? agents.hx[i] : agents.tx[i];
      const hz = kind === "cars" ? agents.hz[i] : agents.tz[i];

      if (pools && (nearSet.has(i) || d2 < mr2)) pushAgentFx(i, mi, d2);

      if (nearSet.has(i) && carPools) {
        const pool = carPools.near[mi];
        const slot = counts[mi]++;
        if (slot >= nearCap) continue;
        m.set(hx, 0, -hz, px, 0, 1, 0, agents.py[i], hz, 0, hx, pz, 0, 0, 0, 1);
        for (let p = 0; p < pool.parts.length; p++) {
          const im = pool.parts[p];
          m.toArray(im.instanceMatrix.array as Float32Array, slot * 16);
          if (im.instanceColor) {
            const c = assets!.cars[mi].forceWhite ? WHITE : PAINTS[agents.colorIdx[i]].color;
            im.instanceColor.setXYZ(slot, c.r, c.g, c.b);
          }
          im.instanceMatrix.needsUpdate = true;
          if (im.instanceColor) im.instanceColor.needsUpdate = true;
        }
        // Wheels: car matrix * node rest transform * spin (and steer up front).
        const steer = THREE.MathUtils.clamp((agents.tx[i] * hz - agents.tz[i] * hx) * 3, -0.5, 0.5);
        for (let w = 0; w < pool.wheelMeshes.length; w++) {
          const im = pool.wheelMeshes[w];
          const transforms = pool.wheelTransforms[w];
          for (let k = 0; k < transforms.length; k++) {
            const wt = transforms[k];
            const angle = agents.dist[i] / wt.radius;
            // Spin is wheel-local: rest pose first, then steer (front axle)
            // and roll, all inside the node's own frame.
            q.copy(wt.rest);
            if (wt.front) {
              q2.setFromAxisAngle(AXES.y, steer);
              q.multiply(q2);
            }
            q2.setFromAxisAngle(AXES.x, angle);
            q.multiply(q2);
            m2.compose(wt.position, q, wt.scale);
            m2.premultiply(m);
            const slot2 = slot * transforms.length + k;
            m2.toArray(im.instanceMatrix.array as Float32Array, slot2 * 16);
          }
          im.instanceMatrix.needsUpdate = true;
        }
        continue;
      }

      if (nearSet.has(i) && personPools) {
        const pool = personPools.near[mi];
        const slot = counts[mi]++;
        if (slot < nearCap) {
          // Models face +Z: map +Z onto the heading.
          m.set(hz, 0, hx, px, 0, 1, 0, agents.py[i], -hx, 0, hz, pz, 0, 0, 0, 1);
          const rate = agents.speed[i] / 1.3;
          for (const im of pool.parts) {
            m.toArray(im.instanceMatrix.array as Float32Array, slot * 16);
            const anim = im.geometry.getAttribute("aAnim") as THREE.InstancedBufferAttribute;
            anim.setXY(slot, agents.phase[i], rate);
            anim.needsUpdate = true;
            im.instanceMatrix.needsUpdate = true;
          }
        }
        continue;
      }

      if (d2 < mr2) {
        if (carPools) {
          const pool = carPools.mid[mi];
          const slot = counts[modelList!.length + mi]++;
          if (slot < pool.parts[0].instanceMatrix.count && slot * 16 < pool.parts[0].instanceMatrix.array.length) {
            m.set(hx, 0, -hz, px, 0, 1, 0, agents.py[i], hz, 0, hx, pz, 0, 0, 0, 1);
            for (let p = 0; p < pool.parts.length; p++) {
              const im = pool.parts[p];
              if (slot < im.instanceMatrix.count) {
                m.toArray(im.instanceMatrix.array as Float32Array, slot * 16);
                if (im.instanceColor && pool.paint[p]) {
                  const c = assets!.cars[mi].forceWhite ? WHITE : PAINTS[agents.colorIdx[i]].color;
                  im.instanceColor.setXYZ(slot, c.r, c.g, c.b);
                }
                im.instanceMatrix.needsUpdate = true;
                if (im.instanceColor) im.instanceColor.needsUpdate = true;
              }
            }
          }
        } else if (personPools) {
          const pool = personPools.mid[mi];
          const slot = counts[modelList!.length + mi]++;
          m.set(hz, 0, hx, px, 0, 1, 0, agents.py[i], -hx, 0, hz, pz, 0, 0, 0, 1);
          const rate = agents.speed[i] / 1.3;
          for (const im of pool.parts) {
            if (slot < im.instanceMatrix.count) {
              m.toArray(im.instanceMatrix.array as Float32Array, slot * 16);
              const anim = im.geometry.getAttribute("aAnim") as THREE.InstancedBufferAttribute;
              anim.setXY(slot, agents.phase[i], rate);
              anim.needsUpdate = true;
              im.instanceMatrix.needsUpdate = true;
            }
          }
        }
        continue;
      }

      // Far tier: the classic proxies, coloured like the agent.
      const o = farCount * 16;
      farCount++;
      arr[o] = hx; arr[o + 1] = 0; arr[o + 2] = hz; arr[o + 3] = 0;
      arr[o + 4] = 0; arr[o + 5] = 1; arr[o + 6] = 0; arr[o + 7] = 0;
      arr[o + 8] = -hz; arr[o + 9] = 0; arr[o + 10] = hx; arr[o + 11] = 0;
      arr[o + 12] = px;
      arr[o + 13] = agents.py[i];
      arr[o + 14] = pz; arr[o + 15] = 1;
      if (meshes[0].instanceColor) {
        const c = kind === "cars" ? PAINTS[agents.colorIdx[i]].color : srgb(SHIRTS[agents.colorIdx[i] % SHIRTS.length]);
        meshes[0].setColorAt(farCount - 1, c);
      }
    }

    let nearTotal = 0;
    for (let mi = 0; mi < modelList!.length; mi++) nearTotal += Math.min(counts[mi], nearCap);
    let midTotal = 0;
    for (let mi = 0; mi < modelList!.length; mi++) midTotal += counts[modelList!.length + mi];
    scratch.lastTiers = { near: nearTotal, mid: midTotal, far: farCount };
    // Publish counts and visibility per mesh.
    meshes[0].count = farCount;
    meshes[0].visible = farCount > 0;
    meshes[0].castShadow = showShadows && !pools;
    meshes[0].instanceMatrix.needsUpdate = true;
    if (meshes[0].instanceColor) meshes[0].instanceColor.needsUpdate = true;
    for (let mm = 1; mm < meshes.length; mm++) {
      // Shares meshes[0]'s instanceMatrix; clamp count so heads only draw for
      // far-tier agents, not for every slot ever written.
      meshes[mm].count = farCount;
      meshes[mm].visible = farCount > 0;
      meshes[mm].castShadow = showShadows && !pools;
    }
    if (carPools) {
      for (let mi = 0; mi < carPools.near.length; mi++) {
        const n = Math.min(counts[mi], nearCap);
        for (const im of carPools.near[mi].parts) {
          im.count = n;
          im.visible = n > 0;
          im.castShadow = showShadows;
        }
        for (let w = 0; w < carPools.near[mi].wheelMeshes.length; w++) {
          const im = carPools.near[mi].wheelMeshes[w];
          im.count = n * carPools.near[mi].wheelTransforms[w].length;
          im.visible = n > 0;
          im.castShadow = false;
        }
      }
      for (let mi = 0; mi < carPools.mid.length; mi++) {
        const n = counts[modelList!.length + mi];
        for (const im of carPools.mid[mi].parts) {
          im.count = Math.min(n, im.instanceMatrix.count);
          im.visible = n > 0;
          im.castShadow = false;
        }
      }
    }
    if (personPools) {
      for (let mi = 0; mi < personPools.near.length; mi++) {
        const n = Math.min(counts[mi], nearCap);
        for (const im of personPools.near[mi].parts) {
          im.count = n;
          im.visible = n > 0;
          im.castShadow = showShadows;
        }
      }
      for (let mi = 0; mi < personPools.mid.length; mi++) {
        const n = counts[modelList!.length + mi];
        for (const im of personPools.mid[mi].parts) {
          im.count = Math.min(n, im.instanceMatrix.count);
          im.visible = n > 0;
          im.castShadow = false;
        }
      }
    }
    endFx(fx);
    if (carPools) {
      // Lamp materials of the near models: the lenses light up with the time of day.
      for (const m of assets!.cars) {
        for (const p of (efficient ? m.nearEff : m.near).parts) {
          if (!p.light) continue;
          const mat = p.material as THREE.MeshStandardMaterial;
          const base = p.baseEmissive ?? 1;
          mat.emissiveIntensity = p.light === "front" ? base * (0.2 + night * 4) : base * (0.4 + night * 2.5);
        }
      }
    }
  });

  if (count <= 0) return null;

  return (
    <group>
      {rendered.map((m, i) => (
        <primitive key={i} object={m} />
      ))}
      {pools ? <primitive object={fx.group} /> : null}
    </group>
  );
}

/** Cars closer to the camera than this get lamp flares and light pools. */
const LIGHT_RADIUS = 450;

const AXES = { x: new THREE.Vector3(1, 0, 0), y: new THREE.Vector3(0, 1, 0) };
const ONE = new THREE.Vector3(1, 1, 1);
