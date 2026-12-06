// The worst cases, ported from the deck.gl twin (twin/src/layers/hazards.js on the branch twin):
//   river  the flood as a surface that rises stage by stage; the colour is the class of the water depth
//   coast  the zone as an area with a hatch that comes in from the sea (the data hold no water depth)
//   fire   the wildfire zone as an area with a stipple
//   heat   a faint tint over the city (the outline of E1 needs a boundary layer in the API)
// The look is E1 "area and edge" (twin/e1/README.md on the branch twin): flat areas, one hue per subject,
// a clear edge, no pulse and no glow. Every value on screen comes from a grid of the API. The constants
// below are display assumptions.

import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { CityMeta, Grid } from "../api";
import { smooth, twin, type Card, type CardRow } from "../core/store";
import { e1Set } from "../e1/code";
import { shared } from "../materials";
import { useWorld } from "../world/context";
import { worldExtent } from "./textures";

// ---- display assumptions (colours, widths and class limits of E1, twin/e1/manifest.json)
const DEPTH_SCALE = 1; // vertical exaggeration of the water depth; 1 = true scale
const DEPTH_CLASS_M: [number, number] = [1, 3]; // limits of the three depth classes
const NIGHT_RIVER = e1Set("night").river; // the river flood on a dark ground: at night the unlit surface would read as snow
const RIVER = { shallow: "#c4dbf5", mid: "#92bbeb", deep: "#5c93dc", edge: "#1f66c9", line: "#ffffff", opacity: 0.85 };
const COAST = { tint: "#56b4e9", edge: "#268bcc", opacity: 0.2 };
const FIRE = { tint: "#d24a1e", edge: "#d24a1e", opacity: 0.17 };
const HEAT = { tint: "#eaa41a", edge: "#eaa41a", opacity: 0.12 };
const RISE_SHARE = 0.65; // share of a stage's playback time in which the surface rises; it rests for the remainder
const COAST_EASE = 0.5; // exponent on the distance from the sea: below 1 gives the first kilometres more playback time
const COAST_FRONT = 0.03; // softness of the advancing limit, in units of the display order
const STANDING_SHARE = 0.5; // a cell whose land cover is water above this share is standing water, not flood
const LIFT_M = { heat: 0.3, fire: 0.45, coast: 0.6, river: 0.75 }; // height of each flat area above the ground, so they do not fight

/** One stage of the river flood: a depth grid of the API and the label of its return period. */
export interface FloodStage {
  grid: Grid;
  label: string;
}

/** The stages the API can serve, lowest first. A missing grid leaves its stage out. */
export function floodStages(grids: Partial<Record<string, Grid>> | undefined): FloodStage[] {
  const out: FloodStage[] = [];
  if (grids?.flood_river_rp10) out.push({ grid: grids.flood_river_rp10, label: "1 in 10 years" });
  if (grids?.flood_river_rp100) out.push({ grid: grids.flood_river_rp100, label: "1 in 100 years" });
  if (grids?.flood_river) out.push({ grid: grids.flood_river, label: "1 in 500 years" });
  return out;
}

const scaleOf = (g: Grid) => g.encoding.scale ?? 1;

/** Value of a grid at world (x, z), nearest cell; 0 outside. */
function sample(g: Grid, x: number, z: number): number {
  const [x0, zN, x1, zS] = worldExtent(g);
  const c = Math.floor(((x - x0) / (x1 - x0)) * g.width);
  const r = Math.floor(((z - zN) / (zS - zN)) * g.height);
  if (c < 0 || r < 0 || c >= g.width || r >= g.height) return 0;
  return g.values[r * g.width + c] * scaleOf(g);
}

function texture(bytes: Uint8Array, width: number, height: number, linear: boolean): THREE.DataTexture {
  const tex = new THREE.DataTexture(bytes, width, height, THREE.RedFormat, THREE.UnsignedByteType);
  tex.magFilter = tex.minFilter = linear ? THREE.LinearFilter : THREE.NearestFilter;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

/** 255 where the test holds, else 0. Sampled with linear filtering, the level 0.4 is the outline. */
function maskOf(g: Grid, inside: (v: number) => boolean): Uint8Array {
  const out = new Uint8Array(g.values.length);
  for (let i = 0; i < out.length; i++) out[i] = inside(g.values[i]) ? 255 : 0;
  return out;
}

// ---- where the coastal flood comes in from (display assumptions, not a flood model)
const SEA_EDGE_SHARE = 0.03; // share of the grid's shorter side that counts as its edge
const SEA_EDGE_WATER = 0.5; // an edge whose mean water share reaches this is open sea
const WATER_CELL = 0.5; // a land cover cell with at least this water share is water

type SeaSide = "north" | "south" | "east" | "west";

/** Mean of value() over the edge strip of each side. Rows run north to south, columns west to east. */
function edgeMeans(g: Grid, value: (v: number) => number): Record<SeaSide, number> {
  const { width: W, height: H, values } = g;
  const k = Math.max(1, Math.round(SEA_EDGE_SHARE * Math.min(W, H)));
  const mean = (x0: number, x1: number, y0: number, y1: number) => {
    let sum = 0;
    for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) sum += value(values[y * W + x]);
    return sum / ((x1 - x0) * (y1 - y0));
  };
  return { north: mean(0, W, 0, k), south: mean(0, W, H - k, H), west: mean(0, k, 0, H), east: mean(W - k, W, 0, H) };
}

const largest = (m: Record<SeaSide, number>) => (Object.keys(m) as SeaSide[]).reduce((a, b) => (m[b] > m[a] ? b : a));

/** One seed per row (sea east or west) or column (sea north or south): its first zone cell seen from the sea. */
function edgeSeeds(g: Grid, side: SeaSide): number[] {
  const { width: W, height: H, values } = g;
  const out: number[] = [];
  const lines = side === "east" || side === "west" ? H : W;
  const steps = side === "east" || side === "west" ? W : H;
  for (let a = 0; a < lines; a++) {
    for (let n = 0; n < steps; n++) {
      const i =
        side === "east" ? a * W + (W - 1 - n) : side === "west" ? a * W + n : side === "south" ? (H - 1 - n) * W + a : n * W + a;
      if (values[i]) {
        out.push(i);
        break;
      }
    }
  }
  return out;
}

/** Zone cells that touch water in the land cover grid (within one zone cell): where the zone meets the sea. */
function waterSeeds(g: Grid, water: Grid): number[] {
  const [gx0, gz0, gx1, gz1] = worldExtent(g);
  const [wx0, wz0, wx1, wz1] = worldExtent(water);
  const cw = (gx1 - gx0) / g.width;
  const ch = (gz1 - gz0) / g.height;
  const scale = water.encoding.scale ?? 1;
  const col = (x: number) => Math.floor(((x - wx0) / (wx1 - wx0)) * water.width);
  const row = (z: number) => Math.floor(((z - wz0) / (wz1 - wz0)) * water.height);
  const out: number[] = [];
  for (let r = 0; r < g.height; r++) {
    for (let c = 0; c < g.width; c++) {
      const i = r * g.width + c;
      if (!g.values[i]) continue;
      const c0 = Math.max(0, col(gx0 + (c - 1) * cw)), c1 = Math.min(water.width - 1, col(gx0 + (c + 2) * cw));
      const r0 = Math.max(0, row(gz0 + (r - 1) * ch)), r1 = Math.min(water.height - 1, row(gz0 + (r + 2) * ch));
      let wet = false;
      for (let y = r0; y <= r1 && !wet; y++) for (let x = c0; x <= c1; x++) if (water.values[y * water.width + x] * scale >= WATER_CELL) { wet = true; break; }
      if (wet) out.push(i);
    }
  }
  return out;
}

/**
 * Where the coastal flood starts, from the data. When one edge of the land cover grid is open sea (mean
 * water share 0.5 or more), the zone cell nearest that edge in each row or column: Valencia, whose east
 * edge has a water share of 0.995, keeps the order it had. Otherwise the zone cells that touch water: in
 * the window of Karachi the sea is the harbour inside the window, with land and mangroves at its edges.
 * Without a land cover grid, the edge the zone touches most; east when nothing decides.
 */
function coastSeeds(g: Grid, water?: Grid): number[] {
  if (water) {
    const scale = water.encoding.scale ?? 1;
    const means = edgeMeans(water, (v) => v * scale);
    const side = largest(means);
    if (means[side] >= SEA_EDGE_WATER) return edgeSeeds(g, side);
    const wet = waterSeeds(g, water);
    if (wet.length) return wet;
  }
  const touch = edgeMeans(g, (v) => (v > 0 ? 1 : 0));
  const side = largest(touch);
  return edgeSeeds(g, touch[side] > 0 ? side : "east");
}

/**
 * Display order of the coastal zone, 0 at the sea to 255: distance from the seeds of `coastSeeds`,
 * walked through the cells of the zone. This orders the drawing. It is not a flood model.
 */
function coastOrder(g: Grid, seeds: number[]): Uint8Array {
  const { width: W, height: H, values } = g;
  const [x0, , x1] = worldExtent(g);
  const [, y0, , y1] = g.extent;
  const mx = (x1 - x0) / W;
  const my = (y1 - y0) / H;
  const md = Math.hypot(mx, my);
  const dist = new Float32Array(W * H).fill(Infinity);
  const done = new Uint8Array(W * H);
  // a binary heap of [distance, cell]
  const heap: [number, number][] = [];
  const push = (item: [number, number]) => {
    heap.push(item);
    let i = heap.length - 1;
    while (i > 0) {
      const p = (i - 1) >> 1;
      if (heap[p][0] <= heap[i][0]) break;
      [heap[p], heap[i]] = [heap[i], heap[p]];
      i = p;
    }
  };
  const pop = () => {
    const top = heap[0];
    const last = heap.pop()!;
    if (heap.length) {
      heap[0] = last;
      let i = 0;
      for (;;) {
        const l = 2 * i + 1;
        const r = l + 1;
        let m = i;
        if (l < heap.length && heap[l][0] < heap[m][0]) m = l;
        if (r < heap.length && heap[r][0] < heap[m][0]) m = r;
        if (m === i) break;
        [heap[m], heap[i]] = [heap[i], heap[m]];
        i = m;
      }
    }
    return top;
  };
  for (const i of seeds) {
    dist[i] = 0;
    push([0, i]);
  }
  let max = 0;
  while (heap.length) {
    const [d, i] = pop();
    if (done[i]) continue;
    done[i] = 1;
    if (d > max) max = d;
    const x = i % W;
    const y = (i - x) / W;
    for (let oy = -1; oy <= 1; oy++) {
      for (let ox = -1; ox <= 1; ox++) {
        if (!ox && !oy) continue;
        const nx = x + ox;
        const ny = y + oy;
        if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
        const j = ny * W + nx;
        if (done[j] || !values[j]) continue;
        const nd = d + (ox && oy ? md : ox ? mx : my);
        if (nd < dist[j]) {
          dist[j] = nd;
          push([nd, j]);
        }
      }
    }
  }
  const out = new Uint8Array(W * H);
  for (let i = 0; i < out.length; i++) if (done[i]) out[i] = Math.round(254 * Math.pow(dist[i] / (max || 1), COAST_EASE));
  return out;
}

const WORLD_VERTEX = `
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }`;

type Pattern = "none" | "hatch" | "stipple";

/**
 * A flat zone in the E1 language: a tint, an edge where the mask crosses its outline level and an
 * optional pattern in screen space. `reveal` and `front` play the zone in from the sea.
 */
function zoneMaterial(opts: { mask: THREE.Texture; extent: [number, number, number, number]; tint: string; edge: string; opacity: number; pattern: Pattern; outline: boolean; reveal?: THREE.Texture; depthTest: boolean }) {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    depthTest: opts.depthTest,
    uniforms: {
      uMask: { value: opts.mask },
      uReveal: { value: opts.reveal ?? opts.mask },
      uUseReveal: { value: opts.reveal ? 1 : 0 },
      uFront: { value: 1 },
      uExtent: { value: new THREE.Vector4(...opts.extent) },
      uTint: { value: new THREE.Color(opts.tint) },
      uEdge: { value: new THREE.Color(opts.edge) },
      uOpacity: { value: opts.opacity },
      uPattern: { value: opts.pattern === "hatch" ? 1 : opts.pattern === "stipple" ? 2 : 0 },
      uFade: { value: 0 },
      uSoft: { value: COAST_FRONT },
      uOutline: { value: opts.outline ? 1 : 0 },
    },
    vertexShader: WORLD_VERTEX,
    fragmentShader: `
      uniform sampler2D uMask; uniform sampler2D uReveal; uniform vec4 uExtent; uniform vec3 uTint; uniform vec3 uEdge;
      uniform float uOpacity; uniform float uFade; uniform float uFront; uniform float uSoft; uniform int uPattern; uniform int uUseReveal; uniform float uOutline;
      varying vec3 vWorld;
      void main() {
        vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
        if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
        float m = texture2D(uMask, uv).r;
        float inside = smoothstep(0.37, 0.43, m);
        float edge = uOutline * (1.0 - smoothstep(1.0, 2.2, abs(m - 0.4) / max(fwidth(m), 1e-5)));
        if (inside <= 0.0 && edge <= 0.0) discard;
        float shown = 1.0;
        if (uUseReveal == 1) shown = 1.0 - smoothstep(uFront - uSoft, uFront, texture2D(uReveal, uv).r);
        float pattern = 0.0;
        if (uPattern == 1) pattern = step(mod(gl_FragCoord.x + gl_FragCoord.y, 11.0), 2.6) * 0.55;
        if (uPattern == 2) {
          vec2 q = gl_FragCoord.xy / 10.0;
          q.x += 0.5 * mod(floor(q.y), 2.0);
          pattern = (1.0 - smoothstep(1.8, 2.6, length(fract(q) - 0.5) * 10.0)) * 0.8;
        }
        float fill = max(uOpacity, pattern) * inside;
        vec3 colour = mix(uTint, uEdge, edge);
        gl_FragColor = vec4(colour, max(fill, edge) * shown * uFade);
        #include <colorspace_fragment>
      }`,
  });
}

function Zone({ id, mask, width, height, extent, look, pattern, reveal, lift, outline = true }: { outline?: boolean; id: "coast" | "fire" | "heat"; mask: Uint8Array; width: number; height: number; extent: [number, number, number, number]; look: { tint: string; edge: string; opacity: number }; pattern: Pattern; reveal?: Uint8Array; lift: number }) {
  const mesh = useRef<THREE.Mesh>(null);
  const { terrain } = useWorld();
  const material = useMemo(
    () =>
      zoneMaterial({
        mask: texture(mask, width, height, true),
        reveal: reveal ? texture(reveal, width, height, false) : undefined,
        extent,
        tint: look.tint,
        edge: look.edge,
        opacity: look.opacity,
        pattern,
        outline,
        // On a base world with terrain a flat area would sit under the ground, so it draws on top.
        depthTest: !terrain,
      }),
    [mask, width, height, extent, look, pattern, reveal, terrain, outline],
  );
  useFrame(() => {
    const p = twin.get().progress[id] ?? 0;
    if (mesh.current) mesh.current.visible = p > 0;
    // A zone that plays in from the sea is at full strength at once and grows; the others fade in.
    material.uniforms.uFade.value = reveal ? smooth(Math.min(1, p * 8)) : smooth(p);
    material.uniforms.uFront.value = p * (1 + COAST_FRONT);
  });
  const [x0, zN, x1, zS] = extent;
  return (
    <mesh ref={mesh} rotation-x={-Math.PI / 2} position={[(x0 + x1) / 2, lift, (zN + zS) / 2]} material={material} visible={false} renderOrder={3}>
      <planeGeometry args={[x1 - x0, zS - zN]} />
    </mesh>
  );
}

/**
 * The river flood. One vertex per cell centre carries the depth of every stage. The surface stands at
 * the depth of the stage the playback has reached and rises from one stage to the next, so it runs
 * through the modelled depth at each cell centre and is interpolated between the centres. The colour
 * is the class of the depth it shows at that moment. Standing water is left out: the sea, the port and
 * the lagoon are drawn by the base world.
 */
function River({ stages, water }: { stages: FloodStage[]; water?: Grid }) {
  const mesh = useRef<THREE.Mesh>(null);
  const world = useWorld();
  const { geometry, material } = useMemo(() => {
    const grid = stages[stages.length - 1].grid;
    const [x0, zN, x1, zS] = worldExtent(grid);
    const cw = (x1 - x0) / grid.width;
    const ch = (zS - zN) / grid.height;
    const g = new THREE.PlaneGeometry(cw * (grid.width - 1), ch * (grid.height - 1), grid.width - 1, grid.height - 1);
    g.rotateX(-Math.PI / 2);
    g.translate((x0 + x1) / 2, 0, (zN + zS) / 2);
    const pos = g.attributes.position as THREE.BufferAttribute;
    // Three depth attributes; with fewer stages the last one repeats.
    const depth = [0, 1, 2].map(() => new Float32Array(pos.count));
    for (let i = 0; i < pos.count; i++) {
      const x = pos.getX(i);
      const z = pos.getZ(i);
      pos.setY(i, world.surfaceY(x, z) + LIFT_M.river);
      const standing = water ? sample(water, x, z) > STANDING_SHARE : false;
      for (let k = 0; k < 3; k++) depth[k][i] = standing ? 0 : sample(stages[Math.min(k, stages.length - 1)].grid, x, z);
    }
    depth.forEach((d, k) => g.setAttribute(`aDepth${k}`, new THREE.BufferAttribute(d, 1)));
    const m = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: true,
      uniforms: {
        uLevel: { value: 0 },
        uScale: { value: DEPTH_SCALE },
        uMin: { value: scaleOf(grid) },
        uClass: { value: new THREE.Vector2(...DEPTH_CLASS_M) },
        uShallow: { value: new THREE.Color(RIVER.shallow) },
        uMid: { value: new THREE.Color(RIVER.mid) },
        uDeep: { value: new THREE.Color(RIVER.deep) },
        uEdge: { value: new THREE.Color(RIVER.edge) },
        uLine: { value: new THREE.Color(RIVER.line) },
        uOpacity: { value: RIVER.opacity },
        uFade: { value: 1 },
        uNight: shared.uNight,
        // The set for a dark ground (e1/code.ts), taken over as the scene's night rises.
        uShallowN: { value: new THREE.Color(NIGHT_RIVER.steps[0]) },
        uMidN: { value: new THREE.Color(NIGHT_RIVER.steps[1]) },
        uDeepN: { value: new THREE.Color(NIGHT_RIVER.steps[2]) },
        uEdgeN: { value: new THREE.Color(NIGHT_RIVER.edge) },
        uOpacityN: { value: NIGHT_RIVER.fill },
      },
      vertexShader: `
        attribute float aDepth0; attribute float aDepth1; attribute float aDepth2;
        uniform float uLevel; uniform float uScale;
        varying float vDepth;
        void main() {
          float d = uLevel <= 1.0 ? aDepth0 * uLevel : uLevel <= 2.0 ? mix(aDepth0, aDepth1, uLevel - 1.0) : mix(aDepth1, aDepth2, uLevel - 2.0);
          vDepth = d;
          vec3 p = position;
          p.y += d * uScale;
          gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
        }`,
      fragmentShader: `
        uniform float uMin; uniform vec2 uClass; uniform vec3 uShallow; uniform vec3 uMid; uniform vec3 uDeep; uniform vec3 uEdge; uniform vec3 uLine;
        uniform float uOpacity; uniform float uFade; uniform float uNight;
        uniform vec3 uShallowN; uniform vec3 uMidN; uniform vec3 uDeepN; uniform vec3 uEdgeN; uniform float uOpacityN;
        varying float vDepth;
        void main() {
          if (vDepth < uMin) discard;
          float w = max(fwidth(vDepth), 1e-5);
          vec3 colour = vDepth < uClass.x ? mix(uShallow, uShallowN, uNight) : vDepth < uClass.y ? mix(uMid, uMidN, uNight) : mix(uDeep, uDeepN, uNight);
          float line = 1.0 - smoothstep(0.6, 1.4, min(abs(vDepth - uClass.x), abs(vDepth - uClass.y)) / w);
          colour = mix(colour, uLine, line * 0.9);
          float edge = 1.0 - smoothstep(1.2, 2.4, (vDepth - uMin) / w);
          colour = mix(colour, mix(uEdge, uEdgeN, uNight), edge);
          gl_FragColor = vec4(colour, mix(mix(uOpacity, uOpacityN, uNight), 1.0, edge) * uFade);
          #include <colorspace_fragment>
        }`,
    });
    return { geometry: g, material: m };
  }, [stages, water, world]);

  useFrame(() => {
    const p = twin.get().progress.river ?? 0;
    material.uniforms.uLevel.value = riverLevel(p, stages.length);
    if (mesh.current) mesh.current.visible = p > 0;
  });

  return <mesh ref={mesh} geometry={geometry} material={material} visible={false} renderOrder={4} />;
}

/**
 * Playback position of the river flood to the level of its surface (0 to the number of stages): stage k
 * begins at k / n, rises over RISE_SHARE of its time and then rests. The night layer reads the same level.
 */
export function riverLevel(progress: number, n: number): number {
  if (n <= 0 || progress <= 0) return 0;
  const seg = Math.min(progress * n, n - 1e-6);
  const k = Math.floor(seg);
  return progress >= 1 ? n : k + smooth(Math.min(1, (seg - k) / RISE_SHARE));
}

/** The playback position at which riverLevel reaches `level` (0 to n): its inverse, for a recording that sets the level. */
export function progressForLevel(level: number, n: number): number {
  if (n <= 0 || level <= 0) return 0;
  if (level >= n) return 1;
  const k = Math.floor(level);
  const f = level - k;
  // smooth(x) = f, solved for x in [0, 1] by bisection
  let lo = 0;
  let hi = 1;
  for (let i = 0; i < 30; i++) {
    const mid = (lo + hi) / 2;
    if (smooth(mid) < f) lo = mid;
    else hi = mid;
  }
  return (k + RISE_SHARE * ((lo + hi) / 2)) / n;
}

/** The stage of the river flood that a playback position shows (1-based), for a caption or a card. */
export function stageAt(progress: number, stages: FloodStage[]): { index: number; of: number; label: string } | null {
  if (!stages.length || progress <= 0) return null;
  const k = Math.min(stages.length - 1, Math.floor(progress * stages.length));
  return { index: k + 1, of: stages.length, label: stages[k].label };
}

const receipt = (g: Grid) => g.receipt_ids[0] ?? null;

/** The card of one point: a row for every worst case that is switched on and reaches this cell. */
function cardAt(x: number, z: number, meta: CityMeta, grids: Partial<Record<string, Grid>>, stages: FloodStage[]): Card | null {
  const { on, progress } = twin.get();
  const rows: CardRow[] = [];
  const notes: string[] = [];
  if (on.river && stages.length) {
    const standing = grids.water ? sample(grids.water, x, z) > STANDING_SHARE : false;
    const full = stages[stages.length - 1];
    const deepest = sample(full.grid, x, z);
    if (deepest > 0 && standing) {
      rows.push({ label: `Standing water: depth in the raster of ${full.label}`, value: deepest, unit: "m", receipt: receipt(full.grid) });
      notes.push("The land cover of this cell is water, so the twin draws it as standing water and not as flood.");
    } else if (deepest > 0) {
      for (const s of [...stages].reverse()) rows.push({ label: `River flood: water depth, ${s.label}`, value: sample(s.grid, x, z), unit: "m", receipt: receipt(s.grid) });
      const st = stageAt(progress.river ?? 0, stages);
      if (st && st.of > 1) notes.push(`The surface shows stage ${st.index} of ${st.of}: ${st.label}.`);
    }
  }
  if (on.coast && grids.flood_coast && sample(grids.flood_coast, x, z) > 0) {
    rows.push({ label: "Coastal flood zone", value: "this cell lies in the zone", receipt: receipt(grids.flood_coast) });
    notes.push("Coastal flood: the toolkit gives a zone and no water depth, and it models no defences.");
  }
  if (on.fire && grids.wildfire) {
    const share = sample(grids.wildfire, x, z);
    if (share > 0) rows.push({ label: "Wildfire: share of the cell in the zone", value: share, receipt: receipt(grids.wildfire) });
  }
  if (!rows.length) return null;
  const o = meta.frame.origin;
  const lon = o.lon + x / o.m_per_deg_lon;
  const lat = o.lat - z / o.m_per_deg_lat;
  return {
    kicker: "Worst cases at this point",
    title: `${Math.abs(lat).toFixed(4)}° ${lat < 0 ? "S" : "N"}, ${Math.abs(lon).toFixed(4)}° ${lon < 0 ? "W" : "E"}`,
    rows,
    note: notes.join(" "),
    source: "city grids of the API (/api/v1/projects/<project>/city/grids)",
  };
}

/** The worst cases of the twin. Mount it inside the canvas, below the plan and the network. */
export function Hazards({ grids, meta }: { grids?: Partial<Record<string, Grid>>; meta?: CityMeta }) {
  const stages = useMemo(() => floodStages(grids), [grids]);
  const coast = useMemo(() => {
    const g = grids?.flood_coast;
    return g ? { mask: maskOf(g, (v) => v > 0), reveal: coastOrder(g, coastSeeds(g, grids?.water)), grid: g, extent: worldExtent(g) } : null;
  }, [grids]);
  const fire = useMemo(() => {
    const g = grids?.wildfire;
    return g ? { mask: maskOf(g, (v) => v > 0), grid: g, extent: worldExtent(g) } : null;
  }, [grids]);
  // Heat applies to the whole city. The API serves no city boundary yet, so the twin tints the area of the
  // land cover grid and draws no outline. With a boundary layer the outline of E1 can be drawn.
  const heat = useMemo(() => {
    const g = grids?.cover;
    return g ? { mask: maskOf(g, (v) => v > 0), grid: g, extent: worldExtent(g) } : null;
  }, [grids]);
  const onClick = (e: ThreeEvent<MouseEvent>) => {
    if (e.delta > 4 || !meta || !grids) return; // a drag of the camera is not a click
    const card = cardAt(e.point.x, e.point.z, meta, grids, stages);
    if (!card) return;
    e.stopPropagation();
    twin.select(card);
  };
  const size = meta ? Math.max(meta.extent[2] - meta.extent[0], meta.extent[3] - meta.extent[1]) * 1.2 : 0;
  return (
    <>
      {heat ? <Zone id="heat" mask={heat.mask} width={heat.grid.width} height={heat.grid.height} extent={heat.extent} look={HEAT} pattern="none" lift={LIFT_M.heat} outline={false} /> : null}
      {fire ? <Zone id="fire" mask={fire.mask} width={fire.grid.width} height={fire.grid.height} extent={fire.extent} look={FIRE} pattern="stipple" lift={LIFT_M.fire} /> : null}
      {coast ? <Zone id="coast" mask={coast.mask} reveal={coast.reveal} width={coast.grid.width} height={coast.grid.height} extent={coast.extent} look={COAST} pattern="hatch" lift={LIFT_M.coast} /> : null}
      {stages.length ? <River stages={stages} water={grids?.water} /> : null}
      {/* An unseen plane on the ground takes the clicks and opens the card of the cell. */}
      {meta ? (
        <mesh rotation-x={-Math.PI / 2} position-y={0.05} onClick={onClick}>
          <planeGeometry args={[size, size]} />
          <meshBasicMaterial colorWrite={false} depthWrite={false} />
        </mesh>
      ) : null}
    </>
  );
}
