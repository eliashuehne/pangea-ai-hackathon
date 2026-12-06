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
// Look: docs/twin-design.md. The network is a line in the E1 network hue with a casing, white by day and at
// golden hour, dark at night; zones are flat tints in their E1 hues. No glow, no pulse; after the playback the
// network stands.
//
// ?growth=play plays the run from an empty city once the scene is ready (data-ready) and then holds the
// grown network. ?growth_s=<seconds> sets the length of that playback (default PLAY_S). ?growth=end opens
// the grown network. twin.shared.growth.play() starts the playback from a recorder step.

import { useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { getLayer, type CityMeta, type Feature, type Grid } from "../../api";
import { shared } from "../../core/expose";
import { twin, smooth, useTwin } from "../../core/store";
import { lonLatToWorld } from "../../frame";
import { e1Set, GOLDEN_CASING, GRID_KINDS, type TimeOfDay } from "../../e1/code";
import { byteTexture, worldExtent } from "../../scene/textures";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions (not model values) ----------------------------------------------------
// Colours come from e1/code.ts (row "Network" of docs/twin-design.md); lifts follow the network layer of package 2.
const CASING_DAY = "#ffffff"; // casing of the network line by day and at golden hour (docs/twin-design.md)
const CASING_PX = 0.6; // the casing shows this many pixels on each side of the line
const ZONE_OPACITY = 0.22; // the counted zones as faint flat tints in their E1 hues
const WIDTH_MAX_M = 26; // width of a tube with r = 255
// A tube shows from this radius (0 to 255). At the strike the model gives every tube outside the zones a
// tiny conductivity back (D = 1e-6, about r = 11), so that dead streets can carry flow again; drawn, they
// would bring back the web of all streets for a moment. The explored streets start near r = 106.
const VISIBLE_R = 24;
const WIDTH_MIN_PX = 1.6; // a tube that is alive is at least this many pixels wide
const WIDTH_MAX_PX = 9; // on screen a tube with r = 255 is at least this many pixels wide
const GROUND_LIFT_M = 0.9; // the tubes lie this far above the ground, over the street surface
const CROSSING_WIDTH_M = 16;
const CROSSING_LIFT_M = 1.4;
const EXPLORE_SHARE = 0.45; // share of the playback for the exploring front
const PLAY_S = 4; // ?growth=play: seconds from the empty city to the grown network
const PLAY_HOLD_S = 0.5; // ?growth=play: the empty city holds this long after data-ready

const LAYER = { tubes: "network.growth_tubes", frames: "network.growth_frames", crossings: "network.growth_crossings" };
const STRIKE_LAYER = { tubes: "network.growth_strike_tubes", frames: "network.growth_strike_frames", crossings: "network.growth_strike_crossings" };
const STRIKE_DIE_SHARE = 0.25; // share of the strike playback in which the tubes in counted zones die
// Glow variant, only with ?growth_glow=1 (or =yellow, =violet). It departs from docs/twin-design.md (no glow)
// and is meant for a night shot; Johannes asked for it on 6 December 2026 after seeing the first night probe
// and chose yellow, the colour of the deck.gl twin, over the E1 network hue for a dark ground (violet).
const GLOW_COLORS: Record<string, string> = { "1": "#f4d646", yellow: "#f4d646", violet: "#d9a0ee" };
const GLOW_TIP = "#ffffeb"; // the exploring front
const GLOW_TIP_M = 420; // length of the bright front along the streets
const GLOW_WIDTH = 3.2; // the soft band under the tubes is this many times wider
const GLOW_OPACITY = 0.18;
const GLOW_BOOST = 1.5; // colours are lifted so that the bloom of the night scene catches them
// With the glow the city around the network turns darker: a black veil over the ground and the buildings,
// under the network. Johannes asked for darker surroundings on 6 December 2026. ?growth_dark=<0..1> sets it.
const GLOW_DARK = 0.82;

const ZONE_GRIDS = ["flood_river", "flood_coast", "wildfire"] as const;

const networkHue = (time: TimeOfDay) => e1Set(time).hue.network;
const casingColor = (time: TimeOfDay) => (time === "night" ? GOLDEN_CASING.color : CASING_DAY);

interface FramesJson {
  frames: { phase?: string; step?: number; r: number[] }[];
  /** The strike run names its event: the frame at which the worst case strikes. */
  events?: { frame: number }[];
}

interface Built {
  tubes: THREE.BufferGeometry;
  /** First vertex of each tube and its count, for writing the radius per frame. */
  start: Uint32Array;
  count: Uint32Array;
  frames: Uint8Array[];
  /** Index of the last frame of the exploring phase. */
  explore: number;
  /** Index of the frame at which the worst case strikes, or -1 for a run without event. */
  strike: number;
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

/**
 * Material of the tubes. One pass draws the line in the network hue, a second pass under it the casing,
 * up to `uExtraPx` pixels wider on each side; a thin tube that is dying keeps only a thin casing. A tube shows once the front has passed it and while its radius is
 * at least 1 of 255; its width follows the radius.
 */
function tubeMaterial(color: string, extraPx: number, depthTest: boolean, glow: { soft?: boolean; scale?: number } = {}) {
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
      uMinR: { value: VISIBLE_R },
      uWidthMax: { value: WIDTH_MAX_M },
      uMPerPx: { value: 1 },
      uMinPx: { value: WIDTH_MIN_PX },
      uMaxPx: { value: WIDTH_MAX_PX },
      uExtraPx: { value: extraPx },
      uOpacity: { value: 0 },
      uColor: { value: new THREE.Color(color) },
      // the glow variant (?growth_glow=): a soft wide band, a bright front while exploring, lifted colours
      uScale: { value: glow.scale ?? 1 },
      uSoft: { value: glow.soft ? 1 : 0 },
      uTip: { value: GLOW_TIP_M },
      uTipOn: { value: 0 },
      uTipColor: { value: new THREE.Color(GLOW_TIP) },
      uBoost: { value: 1 },
    },
    vertexShader: `
      attribute vec2 aOffset; attribute float aReach; attribute float aR; attribute float aSide;
      uniform float uScale;
      varying float vSide; varying float vReach;
      uniform float uFront; uniform float uMinR; uniform float uWidthMax; uniform float uMPerPx; uniform float uMinPx; uniform float uMaxPx; uniform float uExtraPx;
      varying float vR;
      void main() {
        float alive = step(uMinR, aR) * step(aReach, uFront);
        float k = aR / 255.0;
        float w = alive * (max(uWidthMax * k, (uMinPx + (uMaxPx - uMinPx) * k * k) * uMPerPx) + 2.0 * uExtraPx * smoothstep(0.0, 0.35, k) * uMPerPx);
        vec3 p = position + vec3(aOffset.x, 0.0, aOffset.y) * 0.5 * w * uScale;
        vR = alive * aR; vSide = aSide; vReach = aReach;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
      }`,
    fragmentShader: `
      uniform float uOpacity; uniform vec3 uColor; uniform float uSoft; uniform float uFront; uniform float uTip;
      uniform float uTipOn; uniform vec3 uTipColor; uniform float uBoost;
      varying float vR; varying float vSide; varying float vReach;
      void main() {
        if (vR < 1.0) discard;
        float front = uTipOn * smoothstep(uFront - uTip, uFront, vReach);
        float across = 1.0 - abs(vSide);
        float a = uOpacity * mix(1.0, across * across, uSoft);
        gl_FragColor = vec4(mix(uColor, uTipColor, front) * uBoost, a);
        #include <colorspace_fragment>
      }`,
  });
}

function crossingMaterial(color: string, depthTest: boolean) {
  return new THREE.MeshBasicMaterial({
    color: new THREE.Color(color),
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
  const event = framesJson.events?.[0]?.frame;
  const strike = typeof event === "number" && event > explore && event < frames.length ? event : -1;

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
  return { tubes: t.geometry, start: t.start, count: t.count, frames, explore, strike, reachMax: max, crossings: crossingGeometry, crossingOfFace, crossingProps };
}

/**
 * The counted zones, faint, while the switch is on. Same mapping of the grid as the scene's HazardOverlay. Drawn
 * without depth test, because the ground of the model look lies above the flat overlay plane; a building in a
 * zone takes the faint tint as well.
 */
function zoneMaterial(grid: Grid, color: string) {
  const [x0, z0, x1, z1] = worldExtent(grid);
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    depthTest: false,
    uniforms: {
      uMask: { value: byteTexture(grid) },
      uExtent: { value: new THREE.Vector4(x0, z0, x1, z1) },
      uColor: { value: new THREE.Color(color) },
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
  const glow = GLOW_COLORS[q.get("growth_glow") ?? ""] ?? null;
  const d = Number(q.get("growth_dark"));
  const dark = glow ? (q.get("growth_dark") !== null && Number.isFinite(d) ? Math.max(0, Math.min(1, d)) : GLOW_DARK) : 0;
  return { play: q.get("growth") === "play", seconds: Number.isFinite(s) && s > 0 ? s : PLAY_S, end: q.get("growth") === "end", glow, dark };
}

type RunData = { tubes: Feature[]; frames: FramesJson; crossings: Feature[] };

/** Loads one model run from the API: tubes, frames and crossings. Resolves to null when the run is not served. */
function loadRun(project: string, keys: typeof LAYER, signal: AbortSignal): Promise<RunData | null> {
  return Promise.all([
    getLayer(project, keys.tubes, signal),
    getLayer(project, keys.frames, signal) as unknown as Promise<FramesJson>,
    getLayer(project, keys.crossings, signal).catch(() => ({ features: [] as Feature[] })),
  ]).then(([tubes, frames, crossings]) =>
    tubes.features?.length && frames.frames?.length ? { tubes: tubes.features, frames, crossings: crossings.features ?? [] } : null,
  );
}

/**
 * The radius of every tube and the exploring front for a playback position.
 * g (0 to 1) plays the growth: the front over the streets, then the frames up to `end`.
 * s (0 to 1, strike run only) plays the event: the frames from the one before the strike to the strike over
 * STRIKE_DIE_SHARE (the tubes in counted zones die), then the regrowth to the last frame.
 */
function playhead(built: Built, g: number, s: number): { front: number; a: Uint8Array; b: Uint8Array; w: number } {
  const F = built.frames.length;
  const end = built.strike > 0 ? built.strike - 1 : F - 1;
  if (built.strike > 0 && s > 0) {
    let x: number;
    if (s <= STRIKE_DIE_SHARE) x = built.strike - 1 + smooth(s / STRIKE_DIE_SHARE);
    else x = built.strike + smooth((s - STRIKE_DIE_SHARE) / (1 - STRIKE_DIE_SHARE)) * (F - 1 - built.strike);
    const k = Math.min(F - 2, Math.floor(x));
    return { front: 1e10, a: built.frames[k], b: built.frames[k + 1], w: Math.min(1, x - k) };
  }
  const e = smooth(g);
  if (e <= EXPLORE_SHARE) {
    const x = e / EXPLORE_SHARE;
    const f = built.frames[built.explore];
    return { front: (1 - (1 - x) * (1 - x)) * built.reachMax * 1.02, a: f, b: f, w: 0 };
  }
  const x = built.explore + ((e - EXPLORE_SHARE) / (1 - EXPLORE_SHARE)) * (end - built.explore);
  const k = Math.min(end - 1, Math.floor(x));
  return { front: 1e10, a: built.frames[k], b: built.frames[k + 1], w: Math.min(1, x - k) };
}

function Scene({ project, meta, grids, target, time }: LayerContext) {
  const { surfaceY } = useWorld();
  const { camera, size } = useThree();
  const strikeOn = useTwin((st) => !!st.on.growth_strike);
  const [data, setData] = useState<RunData | null>(null);
  const [strikeData, setStrikeData] = useState<RunData | null>(null);
  const params = useMemo(playParams, []);
  const play = useRef({ active: params.play, t0: -1 });
  const last = useRef("");
  const pNow = useRef(0);
  const builtRef = useRef<Built | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    loadRun(project, LAYER, ctrl.signal)
      .then(setData)
      .catch((e) => {
        if (!ctrl.signal.aborted) console.warn("growth layer: data not available", e);
      });
    return () => ctrl.abort();
  }, [project]);

  // the strike run loads once its switch is on for the first time
  const wantStrike = strikeOn || !!strikeData;
  useEffect(() => {
    if (!wantStrike || strikeData) return;
    const ctrl = new AbortController();
    loadRun(project, STRIKE_LAYER, ctrl.signal)
      .then(setStrikeData)
      .catch((e) => {
        if (!ctrl.signal.aborted) console.warn("growth layer: strike run not available", e);
      });
    return () => ctrl.abort();
  }, [project, wantStrike, strikeData]);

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
      /** Where the playback stands: p from 0 to 1, which run shows, and whether its data is built. */
      state: () => ({ p: pNow.current, run: (builtRef.current?.strike ?? 0) > 0 ? "strike" : "grown", built: !!builtRef.current, playing: play.current.active, t0: play.current.t0 }),
    };
    return () => {
      delete shared.growth;
    };
  }, [params]);

  const grown = useMemo(() => (data ? build(meta, data.tubes, data.frames, data.crossings, surfaceY) : null), [data, meta, surfaceY]);
  const struck = useMemo(
    () => (strikeData ? build(meta, strikeData.tubes, strikeData.frames, strikeData.crossings, surfaceY) : null),
    [strikeData, meta, surfaceY],
  );
  const built = strikeOn && struck ? struck : grown;
  const materials = useMemo(
    () => ({
      // drawn over the buildings, so that walls do not cut the line into pieces in a view from above
      line: tubeMaterial(params.glow ?? networkHue(time), 0, false),
      // with the glow variant the casing pass becomes the soft band
      casing: params.glow
        ? tubeMaterial(params.glow, 0, false, { soft: true, scale: GLOW_WIDTH })
        : tubeMaterial(casingColor(time), CASING_PX, false),
      crossing: crossingMaterial(params.glow ? GLOW_TIP : networkHue(time), false),
    }),
    [time, params.glow],
  );
  const zones = useMemo(() => {
    const hue = e1Set(time).hue;
    return ZONE_GRIDS.flatMap((k) => {
      const g = grids?.[k];
      return g ? [zoneMaterial(g, hue[GRID_KINDS[k] as keyof typeof hue])] : [];
    });
  }, [grids, time]);
  const veil = useMemo(
    () => new THREE.MeshBasicMaterial({ color: 0x000000, transparent: true, opacity: 0, depthWrite: false, depthTest: false }),
    [],
  );
  // a new material or another run starts from the current playback
  useEffect(() => {
    last.current = "";
  }, [materials, built]);
  useEffect(() => () => grown?.tubes.dispose(), [grown]);
  useEffect(() => () => grown?.crossings?.dispose(), [grown]);
  useEffect(() => () => struck?.tubes.dispose(), [struck]);
  useEffect(() => () => struck?.crossings?.dispose(), [struck]);

  builtRef.current = built;

  useFrame(() => {
    const st = twin.get();
    let g = st.progress.growth ?? 0;
    const sp = strikeOn ? (st.progress.growth_strike ?? 0) : 0;
    const pl = play.current;
    if (pl.active) {
      if (!st.on.growth) pl.active = false;
      else {
        if (pl.t0 < 0 && built && document.body.dataset.ready === "1") pl.t0 = st.t + PLAY_HOLD_S;
        g = pl.t0 < 0 ? 0 : Math.max(0, Math.min(1, (st.t - pl.t0) / params.seconds));
      }
    }
    pNow.current = g;
    const shown = Math.max(g, sp > 0 ? 1 : 0);
    const fade = smooth(Math.min(1, shown * 8));
    // with the glow the network shines alone: no zone tints (the grid cells read as coarse blocks at night)
    for (const z of zones) z.uniforms.uOpacity.value = params.glow ? 0 : ZONE_OPACITY * (st.on.growth || strikeOn ? 1 : fade);
    veil.opacity = params.dark * (st.on.growth || strikeOn ? 1 : fade);
    if (!built) return;
    const dist = camera.position.distanceTo(target.current ?? new THREE.Vector3());
    const fov = (camera as THREE.PerspectiveCamera).fov ?? 50;
    const mPerPx = (2 * dist * Math.tan((fov * Math.PI) / 360)) / Math.max(1, size.height);
    for (const m of [materials.line, materials.casing]) {
      m.uniforms.uOpacity.value = fade * (params.glow && m === materials.casing ? GLOW_OPACITY : 1);
      m.uniforms.uMPerPx.value = mPerPx;
      m.uniforms.uBoost.value = params.glow ? GLOW_BOOST : 1;
    }
    // the crossings show with the finished network: at the end of the growth, or of the strike run
    materials.crossing.opacity = built.strike > 0 ? smooth((sp - 0.9) / 0.1) : smooth((g - 0.9) / 0.1);

    const key = `${built.strike}:${g}:${sp}`;
    if (key === last.current) return;
    last.current = key;
    const { front, a, b, w } = playhead(built, g, sp);
    for (const m of [materials.line, materials.casing]) {
      m.uniforms.uFront.value = front;
      m.uniforms.uTipOn.value = params.glow && front < 1e9 ? 1 : 0;
    }
    const attr = built.tubes.getAttribute("aR") as THREE.BufferAttribute;
    const arr = attr.array as Float32Array;
    for (let i = 0; i < built.start.length; i++) {
      const v = a[i] + (b[i] - a[i]) * w;
      const s0 = built.start[i];
      const n = built.count[i];
      for (let j = 0; j < n; j++) arr[s0 + j] = v;
    }
    attr.needsUpdate = true;
  });

  const onCrossing = (ev: ThreeEvent<PointerEvent>) => {
    if (!built || materials.crossing.opacity < 0.5 || ev.faceIndex == null) return;
    ev.stopPropagation();
    const props = built.crossingProps[built.crossingOfFace[ev.faceIndex]];
    if (!props) return;
    const stage1 = Array.isArray(props.stage1) ? (props.stage1 as string[]).join(", ") : "";
    const afterStrike = built.strike > 0;
    twin.select({
      kicker: afterStrike ? "Network after the worst case · crossing of a counted zone" : "Grown network · crossing of a counted zone",
      title: props.name ? `${props.id} · ${props.name}` : String(props.id ?? ""),
      rows: [
        { label: "Kind", value: String(props.kind ?? "").replace(/_/g, " ") },
        { label: "Length inside counted zones", value: num(props.zone_m, NaN), unit: "m", receipt: null },
        { label: "Deepest water on the route, 1-in-500-year river flood", value: num(props.depth_max_m, NaN), unit: "m", receipt: null },
        { label: "Stage 1 crossings on the same tubes", value: stage1 || "none" },
      ],
      note: afterStrike
        ? "Kept by the adaptive model of Tero et al. 2010 after the tubes in counted zones died."
        : "Kept by the adaptive model of Tero et al. 2010 on today's safe streets.",
      source: `API layer ${afterStrike ? STRIKE_LAYER.crossings : LAYER.crossings}`,
    });
  };

  return (
    <>
      {params.dark > 0 ? (
        <mesh rotation-x={-Math.PI / 2} position-y={0.4} material={veil} renderOrder={3} raycast={() => null}>
          <planeGeometry args={[60_000, 60_000]} />
        </mesh>
      ) : null}
      {params.glow ? null : zones.map((m, i) => (
        <mesh key={i} rotation-x={-Math.PI / 2} position-y={0.45} material={m} renderOrder={4}>
          <planeGeometry args={[40_000, 40_000]} />
        </mesh>
      ))}
      {built ? (
        <>
          <mesh geometry={built.tubes} material={materials.casing} renderOrder={6} frustumCulled={false} raycast={() => null} />
          <mesh geometry={built.tubes} material={materials.line} renderOrder={7} frustumCulled={false} raycast={() => null} />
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
    { id: "growth", key: "7", label: "Growing network", note: "adaptive model of Tero et al. 2010", color: networkHue("day"), duration_s: 24, fade_s: 2, group: "layer" },
    // The run with the worst case: while on, the layer shows it; progress.growth plays its growth up to the
    // event, progress.growth_strike the event (tubes in counted zones die) and the regrowth.
    { id: "growth_strike", label: "Network after the worst case", note: "tubes in counted zones die, the network regrows", color: networkHue("day"), duration_s: 12, fade_s: 1, group: "layer" },
  ],
  Scene,
};

export default layer;
