import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { RoadClass } from "../api";
import type { Polylines } from "../geometry.worker";
import type { AssetDetail } from "../viewPreferences";
import { useWorld } from "../world/context";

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
}

function makeAgents(n: number): AgentState {
  return {
    line: new Int32Array(n).fill(-1),
    dir: new Uint8Array(n),
    s: new Float32Array(n),
    speed: new Float32Array(n),
    phase: new Float32Array(n).map(() => Math.random() * 100),
  };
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

const CAR_COLORS = ["#f2f2f0", "#d9d9d6", "#1f1f22", "#7c7f84", "#2b4a7a", "#9e1b1b", "#c7c2b6", "#3b5f4a", "#a7a9ac", "#0f2d52", "#e3c21a", "#6a6d70"];
const SHIRTS = ["#2f4b7c", "#c84c3c", "#e8e2d4", "#3c3c3c", "#6a8f5a", "#d9a441", "#7b5ea7", "#4f8fb8", "#b5651d", "#f0f0f0"];
const SKIN = ["#f1c9a5", "#e0ac83", "#c68c62", "#8d5a3b", "#5c3a24"];

interface Props {
  roads: Polylines;
  classes: RoadClass[];
  target: React.RefObject<THREE.Vector3>;
  count: number;
  kind: "cars" | "people";
  assetDetail?: AssetDetail;
  castShadow?: boolean;
}

/**
 * Cars on the drivable network and people on paths, as GPU instances.
 * Spawns and recycles agents preferentially inside the camera's visible frustum,
 * and scales active instance counts down (or off) as the camera zooms out.
 */
export function Agents({ roads, classes, target, count, kind, assetDetail = "efficient", castShadow = false }: Props) {
  const world = useWorld();
  const net = useMemo(() => new Network(roads, kind === "cars" ? 8 : 3), [roads, kind]);
  const agents = useMemo(() => makeAgents(count), [count]);
  const { meshes, geometries, materials } = useMemo(() => {
    const color = new THREE.Color();
    if (kind === "cars") {
      const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.35, metalness: 0.25 });
      const geo = carGeometry(assetDetail);
      const mesh = new THREE.InstancedMesh(geo, mat, Math.max(1, count));
      for (let i = 0; i < count; i++) mesh.setColorAt(i, color.set(CAR_COLORS[i % CAR_COLORS.length]));
      mesh.frustumCulled = false;
      mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      return { meshes: [mesh], geometries: [geo], materials: [mat] };
    }
    const { body, head } = personGeometry(assetDetail);
    const plain = new THREE.MeshStandardMaterial({ roughness: 0.8 });
    const bodies = new THREE.InstancedMesh(body, plain, Math.max(1, count));
    const heads = new THREE.InstancedMesh(head, plain, Math.max(1, count));
    heads.instanceMatrix = bodies.instanceMatrix;
    for (let i = 0; i < count; i++) {
      bodies.setColorAt(i, color.set(SHIRTS[i % SHIRTS.length]));
      heads.setColorAt(i, color.set(SKIN[(i * 7) % SKIN.length]));
    }
    bodies.frustumCulled = false;
    heads.frustumCulled = false;
    bodies.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
    return { meshes: [bodies, heads], geometries: [body, head], materials: [plain] };
  }, [count, kind, assetDetail]);

  useEffect(() => {
    return () => {
      for (const g of geometries) g.dispose();
      for (const m of materials) m.dispose();
    };
  }, [geometries, materials]);

  const tmp = useMemo(() => new Float32Array(4), []);
  const spawnCursor = useMemo(() => ({ i: 0 }), []);
  const scratch = useMemo(
    () => ({
      projScreen: new THREE.Matrix4(),
      frustum: new THREE.Frustum(),
      sphere: new THREE.Sphere(new THREE.Vector3(), 120),
    }),
    [],
  );

  useFrame((state, delta) => {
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
    for (const m of meshes) {
      m.count = active;
      m.visible = active > 0;
      m.castShadow = showShadows;
    }
    if (active === 0) return;

    const dt = Math.min(delta, 0.1);
    state.camera.updateMatrixWorld();
    scratch.projScreen.multiplyMatrices(state.camera.projectionMatrix, state.camera.matrixWorldInverse);
    scratch.frustum.setFromProjectionMatrix(scratch.projScreen);

    const radius = Math.min(Math.max(450, camDist * 1.15), 3500);
    const arr = meshes[0].instanceMatrix.array as Float32Array;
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
        const l = net.nearVisible(t.x, t.z, radius, scratch.frustum, scratch.sphere);
        if (l >= 0) {
          agents.line[i] = l;
          agents.dir[i] = Math.random() < 0.5 ? 0 : 1;
          agents.s[i] = Math.random() * net.length[l];
          const cls = classes[roads.classes[l]];
          agents.speed[i] = kind === "cars"
            ? (cls.width_m >= 14 ? 13 : cls.width_m >= 9 ? 10 : 7) * (0.8 + Math.random() * 0.4)
            : 1.1 + Math.random() * 0.5;
        }
      }
    }
    const time = state.clock.elapsedTime;
    for (let i = 0; i < active; i++) {
      const o = i * 16;
      let l = agents.line[i];
      if (l < 0) {
        arr[o + 13] = -1000;
        continue;
      }
      agents.s[i] += agents.speed[i] * dt;
      let guard = 0;
      while (agents.s[i] > net.length[l] && guard++ < 4) {
        agents.s[i] -= net.length[l];
        const [nl, nd] = net.next(l, agents.dir[i]);
        l = nl;
        agents.line[i] = nl;
        agents.dir[i] = nd;
      }
      net.sample(l, agents.dir[i], Math.min(agents.s[i], net.length[l]), tmp);
      const [x, z, dx, dz] = tmp;
      // Keep right (Spain): offset along the right-hand vector (-dz, dx).
      const width = classes[roads.classes[l]].width_m;
      const side = kind === "cars" ? Math.max(1.4, width / 4) : width / 2 - 0.5 + (agents.phase[i] % 1) * 0.6;
      const y = kind === "cars" ? 0.2 : 0.1 + Math.abs(Math.sin(time * 7 + agents.phase[i])) * 0.05;
      // Column-major rotation about Y that maps +X onto the heading (dx, dz).
      arr[o] = dx; arr[o + 1] = 0; arr[o + 2] = dz; arr[o + 3] = 0;
      arr[o + 4] = 0; arr[o + 5] = 1; arr[o + 6] = 0; arr[o + 7] = 0;
      arr[o + 8] = -dz; arr[o + 9] = 0; arr[o + 10] = dx; arr[o + 11] = 0;
      const px = x - dz * side;
      const pz = z + dx * side;
      arr[o + 12] = px; arr[o + 13] = y + (world.terrain ? world.surfaceY(px, pz) : 0); arr[o + 14] = pz; arr[o + 15] = 1;
    }
    meshes[0].instanceMatrix.needsUpdate = true;
  });

  if (count <= 0) return null;

  return (
    <group>
      {meshes.map((m, i) => (
        <primitive key={i} object={m} />
      ))}
    </group>
  );
}
