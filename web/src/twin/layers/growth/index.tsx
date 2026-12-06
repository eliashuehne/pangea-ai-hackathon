// The network grown by the adaptive model of Tero et al. 2010 (Science 327:439-442, "Rules for
// biologically inspired adaptive network design"), on today's safe streets of the city. Switch id
// "growth". Ported from twin/src/layers/growth.js of the deck.gl twin (branch twin-growth). Contract:
// core/README.md.
//
// Data, all through the API (format living-city-growth/1, network/growth/README.md):
// - network.growth_tubes      LineStrings, one per tube: reach_m (network distance from the start
//                             districts), zone_m (metres inside a counted zone), r_final
// - network.growth_frames     frames[k] = { phase, step, r }: r holds one radius 0..255 per tube, in the
//                             order of the tubes
// - network.growth_crossings  places where the grown network passes a counted zone
//
// Playback has two parts, as in the model run. First the front explores the safe streets (frames of the
// phase "explore"): a tube shows once the front has passed it, metre by metre along the street. Then the
// tubes adapt (phases "adapt" and "final"): most thin out and vanish, a few thicken into the grown network.
// Counted zones (river flood, coastal flood, wildfire zone) show faintly while the switch is on.
//
// ?growth=play plays the run from an empty city once the scene is ready (data-ready) and then holds the
// grown network. ?growth_s=<seconds> sets the length of that playback (default PLAY_S). ?growth=end opens
// the grown network. twin.shared.growth.play() starts the playback from a recorder step.

import { useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { getLayer, type CityMeta, type Feature, type Grid } from "../../api";
import { shared } from "../../core/expose";
import { twin, smooth } from "../../core/store";
import { lonLatToWorld } from "../../frame";
import { byteTexture, worldExtent } from "../../scene/textures";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions (not model values) ----------------------------------------------------
// Colours and lifts follow the network layer of package 2 (layers of the living network).
const NETWORK = "#f4d646"; // slime-mould yellow of the deck.gl twin
const TIP = "#ffffeb"; // the exploring front
const ZONE_TUBE = "#ff8a6a"; // a tube that runs inside a counted zone
const CROSSING = "#fffad7"; // a crossing of a counted zone that the grown network keeps
const ZONE_FILL = "#ff5d5d"; // the counted zones, drawn faintly
const ZONE_OPACITY = 0.085;
const WIDTH_MAX_M = 34; // width of a tube with r = 255, as in the deck.gl twin
const WIDTH_MIN_PX = 1.1; // a tube that is alive is at least this many pixels wide
const GLOW_WIDTH = 3.2; // the soft band under the tubes is this many times wider
const GLOW_OPACITY = 0.18;
const TIP_M = 420; // length of the bright front along the streets
const GROUND_LIFT_M = 0.9; // the tubes lie this far above the ground, over the street surface
const CROSSING_WIDTH_M = 16;
const CROSSING_LIFT_M = 1.4;
const EXPLORE_SHARE = 0.45; // share of the playback for the exploring front
const PLAY_S = 4; // ?growth=play: seconds from the empty city to the grown network
const PLAY_HOLD_S = 0.5; // ?growth=play: the empty city holds this long after data-ready
const NIGHT_BOOST = 1.5; // colours are lifted at night so that the bloom of the scene catches them

const LAYER = { tubes: "network.growth_tubes", frames: "network.growth_frames", crossings: "network.growth_crossings" };
const ZONE_GRIDS = ["flood_river", "flood_coast", "wildfire"] as const;

interface FramesJson {
  frames: { phase?: string; step?: number; r: number[] }[];
}

interface Built {
  tubes: THREE.BufferGeometry;
  /** First vertex of each tube and its count, for writing the radius per frame. */
  start: Uint32Array;
  count: Uint32Array;
  frames: Uint8Array[];
  /** Index of the last frame of the exploring phase. */
  explore: number;
  reachMax: number;
  crossings: THREE.BufferGeometry | null;
  /** Crossing per triangle of the crossing geometry, for clicks. */
  crossingOfFace: number[];
  crossingProps: Record<string, unknown>[];
}

const num = (v: unknown, fallback = 0) => (typeof v === "number" && Number.isFinite(v) ? v : fallback);

/**
 * Ribbons along polylines with mitred joints. Each vertex carries the centre line point, the offset
 * direction for a unit width (aOffset), its side (-1 or 1) and the growth time in metres (aReach).
 * The width is applied in the shader, so that it can follow the radius of the tube per frame.
 */
function ribbons(
  lines: { points: [number, number][]; reach: number[]; zone: number }[],
  surfaceY: (x: number, z: number) => number,
  lift: number,
) {
  let nv = 0;
  let ni = 0;
  for (const l of lines) {
    if (l.points.length < 2) continue;
    nv += l.points.length * 2;
    ni += (l.points.length - 1) * 6;
  }
  const position = new Float32Array(nv * 3);
  const offset = new Float32Array(nv * 2);
  const side = new Float32Array(nv);
  const reach = new Float32Array(nv);
  const zone = new Float32Array(nv);
  const radius = new Float32Array(nv);
  const index = new Uint32Array(ni);
  const start = new Uint32Array(lines.length);
  const count = new Uint32Array(lines.length);
  const faceLine: number[] = [];
  let v = 0;
  let k = 0;
  lines.forEach((l, li) => {
    const p = l.points;
    const n = p.length;
    start[li] = v;
    if (n < 2) return;
    count[li] = n * 2;
    const first = v;
    for (let i = 0; i < n; i++) {
      const a = p[Math.max(0, i - 1)];
      const b = p[Math.min(n - 1, i + 1)];
      const c = p[i];
      let d1x = c[0] - a[0];
      let d1z = c[1] - a[1];
      let d2x = b[0] - c[0];
      let d2z = b[1] - c[1];
      const l1 = Math.hypot(d1x, d1z) || 1;
      const l2 = Math.hypot(d2x, d2z) || 1;
      d1x /= l1;
      d1z /= l1;
      d2x /= l2;
      d2z /= l2;
      if (i === 0) {
        d1x = d2x;
        d1z = d2z;
      }
      if (i === n - 1) {
        d2x = d1x;
        d2z = d1z;
      }
      let tx = d1x + d2x;
      let tz = d1z + d2z;
      const tl = Math.hypot(tx, tz);
      if (tl < 1e-6) {
        tx = d1x;
        tz = d1z;
      } else {
        tx /= tl;
        tz /= tl;
      }
      const nx = -tz;
      const nz = tx;
      const cos = Math.max(0.5, nx * -d1z + nz * d1x);
      const y = surfaceY(c[0], c[1]) + lift;
      for (const s of [1, -1]) {
        position.set([c[0], y, c[1]], v * 3);
        offset.set([(s * nx) / cos, (s * nz) / cos], v * 2);
        side[v] = s;
        reach[v] = l.reach[i];
        zone[v] = l.zone;
        v++;
      }
    }
    for (let i = 0; i < n - 1; i++) {
      const o = first + i * 2;
      index.set([o, o + 1, o + 2, o + 1, o + 3, o + 2], k);
      k += 6;
      faceLine.push(li, li);
    }
  });
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(position, 3));
  g.setAttribute("aOffset", new THREE.BufferAttribute(offset, 2));
  g.setAttribute("aSide", new THREE.BufferAttribute(side, 1));
  g.setAttribute("aReach", new THREE.BufferAttribute(reach, 1));
  g.setAttribute("aZone", new THREE.BufferAttribute(zone, 1));
  const r = new THREE.BufferAttribute(radius, 1);
  r.setUsage(THREE.DynamicDrawUsage);
  g.setAttribute("aR", r);
  g.setIndex(new THREE.BufferAttribute(index, 1));
  g.computeBoundingSphere();
  return { geometry: g, start, count, faceLine };
}

function tubeMaterial(soft: boolean, depthTest: boolean) {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    depthTest,
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: -6,
    polygonOffsetUnits: -6,
    uniforms: {
      uFront: { value: 0 },
      uTip: { value: TIP_M },
      uTipOn: { value: 0 },
      uWidthMax: { value: WIDTH_MAX_M * (soft ? GLOW_WIDTH : 1) },
      uWidthMin: { value: 1 },
      uOpacity: { value: 0 },
      uBoost: { value: 1 },
      uSoft: { value: soft ? 1 : 0 },
      uColor: { value: new THREE.Color(NETWORK) },
      uZoneColor: { value: new THREE.Color(ZONE_TUBE) },
      uTipColor: { value: new THREE.Color(TIP) },
    },
    vertexShader: `
      attribute vec2 aOffset; attribute float aSide; attribute float aReach; attribute float aZone; attribute float aR;
      uniform float uFront; uniform float uWidthMax; uniform float uWidthMin;
      varying float vR; varying float vSide; varying float vReach; varying float vZone;
      void main() {
        float alive = step(1.0, aR) * step(aReach, uFront);
        float w = alive * max(uWidthMax * aR / 255.0, uWidthMin);
        vec3 p = position + vec3(aOffset.x, 0.0, aOffset.y) * 0.5 * w;
        vR = alive * aR; vSide = aSide; vReach = aReach; vZone = aZone;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
      }`,
    fragmentShader: `
      uniform float uFront; uniform float uTip; uniform float uTipOn; uniform float uOpacity; uniform float uBoost; uniform float uSoft;
      uniform vec3 uColor; uniform vec3 uZoneColor; uniform vec3 uTipColor;
      varying float vR; varying float vSide; varying float vReach; varying float vZone;
      void main() {
        if (vR < 1.0) discard;
        float front = uTipOn * smoothstep(uFront - uTip, uFront, vReach);
        vec3 c = mix(mix(uColor, uZoneColor, step(0.5, vZone)), uTipColor, front);
        float across = 1.0 - abs(vSide);
        float a = uOpacity * clamp(0.35 + vR / 160.0, 0.0, 1.0) * mix(1.0, across * across, uSoft);
        gl_FragColor = vec4(c * uBoost, a);
        #include <colorspace_fragment>
      }`,
  });
}

function crossingMaterial(depthTest: boolean) {
  return new THREE.MeshBasicMaterial({
    color: new THREE.Color(CROSSING),
    transparent: true,
    opacity: 0,
    depthWrite: false,
    depthTest,
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: -8,
    polygonOffsetUnits: -8,
  });
}

/** Network distance of each vertex from the start districts: the tube's reach plus the metres along it, from its nearer end. */
function vertexReach(features: Feature[], points: [number, number][][]): { reach: number[][]; max: number } {
  const key = (p: [number, number]) => `${Math.round(p[0])},${Math.round(p[1])}`;
  const node = new Map<string, number>();
  const reachOf = features.map((f) => num(f.properties.reach_m, Infinity));
  points.forEach((p, i) => {
    if (p.length < 2) return;
    for (const end of [p[0], p[p.length - 1]]) {
      const k = key(end);
      node.set(k, Math.min(node.get(k) ?? Infinity, reachOf[i]));
    }
  });
  let max = 1;
  const reach = points.map((p, i) => {
    const r0 = reachOf[i];
    const along = [0];
    for (let j = 1; j < p.length; j++) along.push(along[j - 1] + Math.hypot(p[j][0] - p[j - 1][0], p[j][1] - p[j - 1][1]));
    const total = along[along.length - 1] ?? 0;
    // the end that the front reaches first is the one whose junction has the smaller reach
    const fromEnd = p.length >= 2 && (node.get(key(p[p.length - 1])) ?? Infinity) < (node.get(key(p[0])) ?? Infinity);
    const out = along.map((a) => (Number.isFinite(r0) ? r0 + (fromEnd ? total - a : a) : Infinity));
    for (const v of out) if (Number.isFinite(v)) max = Math.max(max, v);
    return out.map((v) => (Number.isFinite(v) ? v : 1e9));
  });
  return { reach, max };
}

function build(meta: CityMeta, tubes: Feature[], framesJson: FramesJson, crossings: Feature[], surfaceY: (x: number, z: number) => number): Built {
  const points = tubes.map((f) =>
    f.geometry.type === "LineString" ? (f.geometry.coordinates as number[][]).map(([lon, lat]) => lonLatToWorld(meta, lon, lat)) : [],
  );
  const { reach, max } = vertexReach(tubes, points);
  const lines = points.map((p, i) => ({ points: p, reach: reach[i], zone: num(tubes[i].properties.zone_m) > 0 ? 1 : 0 }));
  const t = ribbons(lines, surfaceY, GROUND_LIFT_M);
  const frames = framesJson.frames.map((f) => Uint8Array.from(f.r));
  let explore = 0;
  framesJson.frames.forEach((f, k) => {
    if (f.phase === "explore") explore = k;
  });

  // crossings: flat ribbons of fixed width over the tubes they mark
  const crossingProps: Record<string, unknown>[] = [];
  const crossingLines: { points: [number, number][]; reach: number[]; zone: number }[] = [];
  const crossingOfLine: number[] = [];
  crossings.forEach((f, ci) => {
    crossingProps.push(f.properties);
    const g = f.geometry;
    const parts = g.type === "MultiLineString" ? (g.coordinates as number[][][]) : g.type === "LineString" ? [g.coordinates as number[][]] : [];
    for (const part of parts) {
      const p = part.map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
      crossingLines.push({ points: p, reach: p.map(() => 0), zone: 1 });
      crossingOfLine.push(ci);
    }
  });
  let crossingGeometry: THREE.BufferGeometry | null = null;
  let crossingOfFace: number[] = [];
  if (crossingLines.length) {
    const c = ribbons(crossingLines, surfaceY, CROSSING_LIFT_M);
    // bake the fixed width into the positions, so that a plain material and raycasting work
    const pos = c.geometry.getAttribute("position") as THREE.BufferAttribute;
    const off = c.geometry.getAttribute("aOffset") as THREE.BufferAttribute;
    for (let i = 0; i < pos.count; i++) {
      pos.setX(i, pos.getX(i) + off.getX(i) * 0.5 * CROSSING_WIDTH_M);
      pos.setZ(i, pos.getZ(i) + off.getY(i) * 0.5 * CROSSING_WIDTH_M);
    }
    c.geometry.computeBoundingSphere();
    crossingGeometry = c.geometry;
    crossingOfFace = c.faceLine.map((li) => crossingOfLine[li]);
  }
  return { tubes: t.geometry, start: t.start, count: t.count, frames, explore, reachMax: max, crossings: crossingGeometry, crossingOfFace, crossingProps };
}

/** The counted zones, faint, while the switch is on. Same mapping of the grid as the scene's HazardOverlay. */
function zoneMaterial(grid: Grid, depthTest: boolean) {
  const [x0, z0, x1, z1] = worldExtent(grid);
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    depthTest,
    uniforms: {
      uMask: { value: byteTexture(grid) },
      uExtent: { value: new THREE.Vector4(x0, z0, x1, z1) },
      uColor: { value: new THREE.Color(ZONE_FILL) },
      uOpacity: { value: 0 },
    },
    vertexShader: `
      varying vec3 vWorld;
      void main() {
        vec4 w = modelMatrix * vec4(position, 1.0);
        vWorld = w.xyz;
        gl_Position = projectionMatrix * viewMatrix * w;
      }`,
    fragmentShader: `
      uniform sampler2D uMask; uniform vec4 uExtent; uniform vec3 uColor; uniform float uOpacity;
      varying vec3 vWorld;
      void main() {
        vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
        if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
        float m = texture2D(uMask, uv).r;
        if (m < 0.02) discard;
        gl_FragColor = vec4(uColor, uOpacity * smoothstep(0.02, 0.12, m));
      }`,
  });
}

function playParams() {
  const q = new URLSearchParams(typeof window === "undefined" ? "" : window.location.search);
  const s = Number(q.get("growth_s"));
  return { play: q.get("growth") === "play", seconds: Number.isFinite(s) && s > 0 ? s : PLAY_S, end: q.get("growth") === "end" };
}

function Scene({ project, meta, grids, target, time }: LayerContext) {
  const { surfaceY, terrain } = useWorld();
  const { camera, size } = useThree();
  const [data, setData] = useState<{ tubes: Feature[]; frames: FramesJson; crossings: Feature[] } | null>(null);
  const params = useMemo(playParams, []);
  const play = useRef({ active: params.play, t0: -1 });
  const last = useRef(-1);
  const builtRef = useRef<Built | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([
      getLayer(project, LAYER.tubes, ctrl.signal),
      getLayer(project, LAYER.frames, ctrl.signal) as unknown as Promise<FramesJson>,
      getLayer(project, LAYER.crossings, ctrl.signal).catch(() => ({ features: [] as Feature[] })),
    ])
      .then(([tubes, frames, crossings]) => {
        if (!tubes.features?.length || !frames.frames?.length) return;
        setData({ tubes: tubes.features, frames, crossings: crossings.features ?? [] });
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) console.warn("growth layer: data not available", e);
      });
    return () => ctrl.abort();
  }, [project]);

  useEffect(() => {
    if (params.play || params.end) twin.set({ on: { growth: true } }, { instant: params.end });
    // twin.shared.growth.play(): plays the run from the empty city, starting PLAY_HOLD_S from now on the
    // store's clock. For recorders that start recording after data-ready.
    shared.growth = {
      play: (seconds?: number) => {
        if (typeof seconds === "number" && seconds > 0) params.seconds = seconds;
        play.current = { active: true, t0: twin.get().t + PLAY_HOLD_S };
        twin.set({ on: { growth: true } });
      },
      /** Where the playback stands: p from 0 to 1, and whether the data is built. */
      state: () => ({ p: last.current, built: !!builtRef.current, playing: play.current.active, t0: play.current.t0 }),
    };
    return () => {
      delete shared.growth;
    };
  }, [params]);

  const built = useMemo(() => (data ? build(meta, data.tubes, data.frames, data.crossings, surfaceY) : null), [data, meta, surfaceY]);
  const materials = useMemo(
    () => ({ tube: tubeMaterial(false, !terrain), glow: tubeMaterial(true, !terrain), crossing: crossingMaterial(!terrain) }),
    [terrain],
  );
  const zones = useMemo(
    () => ZONE_GRIDS.map((k) => grids?.[k]).filter((g): g is Grid => !!g).map((g) => zoneMaterial(g, !terrain)),
    [grids, terrain],
  );
  useEffect(() => () => built?.tubes.dispose(), [built]);
  useEffect(() => () => built?.crossings?.dispose(), [built]);

  builtRef.current = built;

  useFrame(() => {
    const st = twin.get();
    let p = st.progress.growth ?? 0;
    const pl = play.current;
    if (pl.active) {
      if (!st.on.growth) pl.active = false;
      else {
        if (pl.t0 < 0 && built && document.body.dataset.ready === "1") pl.t0 = st.t + PLAY_HOLD_S;
        p = pl.t0 < 0 ? 0 : Math.max(0, Math.min(1, (st.t - pl.t0) / params.seconds));
      }
    }
    const fade = smooth(Math.min(1, p * 8));
    for (const z of zones) z.uniforms.uOpacity.value = ZONE_OPACITY * (pl.active || st.on.growth ? smooth(Math.min(1, (p + (st.on.growth ? 0.15 : 0)) * 6)) : fade);
    if (!built) return;
    const boost = time === "night" ? NIGHT_BOOST : 1;
    const dist = camera.position.distanceTo(target.current ?? new THREE.Vector3());
    const fov = (camera as THREE.PerspectiveCamera).fov ?? 50;
    const mPerPx = (2 * dist * Math.tan((fov * Math.PI) / 360)) / Math.max(1, size.height);
    for (const m of [materials.tube, materials.glow]) {
      m.uniforms.uOpacity.value = (m === materials.glow ? GLOW_OPACITY : 0.95) * fade;
      m.uniforms.uBoost.value = boost;
      m.uniforms.uWidthMin.value = WIDTH_MIN_PX * mPerPx * (m === materials.glow ? GLOW_WIDTH : 1);
    }
    materials.crossing.opacity = 0.95 * smooth((p - 0.9) / 0.1);
    materials.crossing.color.set(CROSSING).multiplyScalar(boost);

    if (p === last.current) return;
    last.current = p;
    // where the playback stands: the front over the streets, then the radius between two frames
    const e = smooth(p);
    const F = built.frames.length;
    let front: number;
    let a: Uint8Array;
    let b: Uint8Array;
    let w: number;
    if (e <= EXPLORE_SHARE) {
      const x = e / EXPLORE_SHARE;
      front = (1 - (1 - x) * (1 - x)) * built.reachMax * 1.02;
      a = b = built.frames[built.explore];
      w = 0;
    } else {
      front = 1e10;
      const x = built.explore + ((e - EXPLORE_SHARE) / (1 - EXPLORE_SHARE)) * (F - 1 - built.explore);
      const k = Math.min(F - 2, Math.floor(x));
      a = built.frames[k];
      b = built.frames[k + 1];
      w = Math.min(1, x - k);
    }
    for (const m of [materials.tube, materials.glow]) {
      m.uniforms.uFront.value = front;
      m.uniforms.uTipOn.value = e < EXPLORE_SHARE ? 1 : 0;
    }
    const attr = built.tubes.getAttribute("aR") as THREE.BufferAttribute;
    const arr = attr.array as Float32Array;
    for (let i = 0; i < built.start.length; i++) {
      const v = a[i] + (b[i] - a[i]) * w;
      const s = built.start[i];
      const n = built.count[i];
      for (let j = 0; j < n; j++) arr[s + j] = v;
    }
    attr.needsUpdate = true;
  });

  const onCrossing = (ev: ThreeEvent<PointerEvent>) => {
    if (!built || materials.crossing.opacity < 0.5 || ev.faceIndex == null) return;
    ev.stopPropagation();
    const props = built.crossingProps[built.crossingOfFace[ev.faceIndex]];
    if (!props) return;
    const stage1 = Array.isArray(props.stage1) ? (props.stage1 as string[]).join(", ") : "";
    twin.select({
      kicker: "Grown network · crossing of a counted zone",
      title: props.name ? `${props.id} · ${props.name}` : String(props.id ?? ""),
      rows: [
        { label: "Kind", value: String(props.kind ?? "").replace(/_/g, " ") },
        { label: "Length inside counted zones", value: num(props.zone_m, NaN), unit: "m", receipt: null },
        { label: "Deepest water on the route, 1-in-500-year river flood", value: num(props.depth_max_m, NaN), unit: "m", receipt: null },
        { label: "Stage 1 crossings on the same tubes", value: stage1 || "none" },
      ],
      note: "Kept by the adaptive model of Tero et al. 2010 on today's safe streets.",
      source: `API layer ${LAYER.crossings}`,
    });
  };

  return (
    <>
      {zones.map((m, i) => (
        <mesh key={i} rotation-x={-Math.PI / 2} position-y={0.45} material={m} renderOrder={4}>
          <planeGeometry args={[40_000, 40_000]} />
        </mesh>
      ))}
      {built ? (
        <>
          <mesh geometry={built.tubes} material={materials.glow} renderOrder={6} frustumCulled={false} raycast={() => null} />
          <mesh geometry={built.tubes} material={materials.tube} renderOrder={7} frustumCulled={false} raycast={() => null} />
          {built.crossings ? <mesh geometry={built.crossings} material={materials.crossing} renderOrder={8} onClick={onCrossing} /> : null}
        </>
      ) : null}
    </>
  );
}

const layer: LayerDef = {
  id: "growth",
  order: 60,
  controls: [
    { id: "growth", key: "7", label: "Growing network", note: "adaptive model of Tero et al. 2010", color: NETWORK, duration_s: 24, fade_s: 2, group: "layer" },
  ],
  Scene,
};

export default layer;
