// The living network: safe routes on today's streets, ported from twin/src/layers/network.js of the
// deck.gl twin. Switch id "network". Contract: core/README.md.
//
// - Edges grow from the centre: every vertex has a time in metres (dist_m of its edge plus the metres
//   along the line), and the playback value progress.network moves a front over that time.
// - The width of an edge follows its flow relative to the largest flow.
// - A crossing is drawn above the deepest water on its route and opens a card on a click.
// - Today's streets inside a switched-on zone are drawn as cut.
//
// Data: the API layers network.edges, network.crossings and network.cut. Without the edges the layer
// draws nothing.

import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { getLayer, type CityMeta, type Feature, type FeatureCollection } from "../api";
import { shared } from "../core/expose";
import { twin, type Card } from "../core/store";
import { lonLatToWorld } from "../frame";
import { useWorld } from "../world/context";

// ---- display assumptions ---------------------------------------------------------------------
const NETWORK = "#f4d646"; // network colour of the deck.gl twin (slime-mould yellow)
const REQUIRED = "#fffad7"; // a crossing that is needed to connect every district
const CUT = "#ff5d5d"; // today's streets inside a switched-on zone
const TIP = "#ffffeb"; // the growing front
const WIDTH_MIN_M = 4; // width of an edge with no flow
const WIDTH_MAX_M = 30; // added width at the largest flow
const GLOW_WIDTH = 3.2; // the soft band under the edges is this many times wider
const GLOW_OPACITY = 0.14;
const EDGE_OPACITY = 0.95;
const TIP_SHARE = 0.035; // length of the bright front, as a share of the whole growth
const CROSSING_WIDTH_M = 16;
const LIFT_M = 6; // a crossing is drawn this far above the deepest water on its route
const RAMP_SHARE = 0.15; // a crossing rises over this share of its length at each end
const CUT_WIDTH_M = 4;
const CUT_OPACITY = 0.8;
const GROUND_LIFT_M = 0.9; // the network lies this far above the ground, over the street surface

const LAYER = { edges: "network.edges", crossings: "network.crossings", cut: "network.cut" };
const HAZARD_SWITCH: Record<string, string> = { flood_river: "river", flood_coast: "coast", wildfire: "fire" };

twin.register([
  { id: "network", label: "Living network", note: "safe routes on today’s streets", color: NETWORK, key: "5", group: "layer", duration_s: 20, fade_s: 2 },
]);

type XZ = [number, number];

interface Ribbon {
  points: XZ[];
  /** Height above the ground per point (metres). */
  lift?: number[];
  /** Time per point (metres of growth). */
  times?: number[];
  width: number;
}

/** Flat ribbons with mitred joints. aTime: growth time per vertex. aSide: -1 to 1 across the ribbon. */
function ribbonGeometry(ribbons: Ribbon[], surfaceY: (x: number, z: number) => number, base: number, widthScale = 1): THREE.BufferGeometry {
  let nv = 0;
  let ni = 0;
  for (const r of ribbons) {
    if (r.points.length < 2) continue;
    nv += r.points.length * 2;
    ni += (r.points.length - 1) * 6;
  }
  const position = new Float32Array(nv * 3);
  const time = new Float32Array(nv);
  const side = new Float32Array(nv);
  const index = new Uint32Array(ni);
  let v = 0;
  let k = 0;
  for (const r of ribbons) {
    const p = r.points;
    const n = p.length;
    if (n < 2) continue;
    const half = (r.width * widthScale) / 2;
    const first = v;
    for (let i = 0; i < n; i++) {
      // direction before and after the point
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
      // normal of the joint, lengthened so that the ribbon keeps its width around the bend
      const nx = -tz;
      const nz = tx;
      const cos = Math.max(0.5, nx * -d1z + nz * d1x);
      const m = half / cos;
      const y = surfaceY(c[0], c[1]) + base + (r.lift ? r.lift[i] : 0);
      const t = r.times ? r.times[i] : 0;
      position.set([c[0] + nx * m, y, c[1] + nz * m], v * 3);
      time[v] = t;
      side[v] = 1;
      v++;
      position.set([c[0] - nx * m, y, c[1] - nz * m], v * 3);
      time[v] = t;
      side[v] = -1;
      v++;
    }
    for (let i = 0; i < n - 1; i++) {
      const o = first + i * 2;
      index.set([o, o + 1, o + 2, o + 1, o + 3, o + 2], k);
      k += 6;
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(position, 3));
  g.setAttribute("aTime", new THREE.BufferAttribute(time, 1));
  g.setAttribute("aSide", new THREE.BufferAttribute(side, 1));
  g.setIndex(new THREE.BufferAttribute(index, 1));
  g.computeBoundingSphere();
  return g;
}

interface RibbonUniforms {
  uTime: { value: number };
  uOpacity: { value: number };
  uTip: { value: number };
  uTipOn: { value: number };
  uColor: { value: THREE.Color };
  uTipColor: { value: THREE.Color };
  uSoft: { value: number };
}

/** Material of a ribbon: shows the part whose time lies behind the front, with a bright front while it grows. */
function ribbonMaterial(color: string, soft: boolean, depthTest: boolean): THREE.ShaderMaterial & { uniforms: RibbonUniforms } {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    depthTest,
    side: THREE.DoubleSide,
    polygonOffset: true,
    polygonOffsetFactor: -6,
    polygonOffsetUnits: -6,
    uniforms: {
      uTime: { value: 0 },
      uOpacity: { value: 0 },
      uTip: { value: 1 },
      uTipOn: { value: 0 },
      uColor: { value: new THREE.Color(color) },
      uTipColor: { value: new THREE.Color(TIP) },
      uSoft: { value: soft ? 1 : 0 },
    },
    vertexShader: `
      attribute float aTime;
      attribute float aSide;
      varying float vTime;
      varying float vSide;
      void main() {
        vTime = aTime;
        vSide = aSide;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: `
      uniform float uTime; uniform float uOpacity; uniform float uTip; uniform float uTipOn; uniform float uSoft;
      uniform vec3 uColor; uniform vec3 uTipColor;
      varying float vTime;
      varying float vSide;
      void main() {
        if (vTime > uTime) discard;
        float front = uTipOn * smoothstep(uTime - uTip, uTime, vTime);
        vec3 c = mix(uColor, uTipColor, front);
        float across = 1.0 - abs(vSide);
        float a = uOpacity * mix(1.0, across * across, uSoft);
        gl_FragColor = vec4(c, a);
        #include <colorspace_fragment>
      }`,
  }) as THREE.ShaderMaterial & { uniforms: RibbonUniforms };
}

const num = (v: unknown, fallback = 0) => (typeof v === "number" && Number.isFinite(v) ? v : fallback);

function lineOf(f: Feature): [number, number][] | null {
  return f.geometry && f.geometry.type === "LineString" ? (f.geometry.coordinates as [number, number][]) : null;
}

interface Crossing {
  id: string;
  appear: number;
  required: boolean;
  geometry: THREE.BufferGeometry;
  card: Card;
}

interface Built {
  tMax: number;
  edges: THREE.BufferGeometry;
  glow: THREE.BufferGeometry;
  crossings: Crossing[];
  cut: { id: string; geometry: THREE.BufferGeometry }[];
}

function crossingCard(p: Record<string, unknown>): Card {
  const verified = p.verified === true && typeof p.receipt === "string";
  const proof = verified ? { receipt: p.receipt as string } : { receipt: null, status: "not verified yet" };
  return {
    kicker: "Network · hardened crossing",
    title: [p.id, p.name].filter(Boolean).join(" · "),
    rows: [
      { label: "Deepest water on the route in the toolkit’s river model, 1-in-500-year flood", value: num(p.depth_max_m, NaN), unit: "m", ...proof },
      { label: "Length inside counted zones", value: num(p.zone_length_m, NaN), unit: "m", ...proof },
      { label: "Share of resident-weighted trips that use it", value: num(p.trips_share, NaN), ...proof },
      { label: "Needed to connect every district", value: p.required ? "yes" : "no" },
    ],
    note: `The crossing is drawn ${LIFT_M} m above the deepest water on its route. The ${LIFT_M} m are a display assumption.`,
    source: `layer ${LAYER.crossings}`,
  };
}

function build(meta: CityMeta, surfaceY: (x: number, z: number) => number, edges: FeatureCollection, crossings?: FeatureCollection, cut?: FeatureCollection): Built {
  const world = (line: [number, number][]): XZ[] => line.map(([lon, lat]) => lonLatToWorld(meta, lon, lat));

  // edges: time per vertex, width by flow relative to the largest flow
  let flowMax = 0;
  for (const f of edges.features) flowMax = Math.max(flowMax, Math.min(1, Math.max(0, num(f.properties.flow))));
  const ribbons: Ribbon[] = [];
  const appearOf = new Map<string, number>();
  let tMax = 0;
  for (const f of edges.features) {
    const line = lineOf(f);
    if (!line || line.length < 2) continue;
    const points = world(line);
    const start = num(f.properties.dist_m);
    const times = [start];
    for (let i = 1; i < points.length; i++) times.push(times[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    tMax = Math.max(tMax, times[times.length - 1]);
    const flow = Math.min(1, Math.max(0, num(f.properties.flow)));
    ribbons.push({ points, times, width: WIDTH_MIN_M + WIDTH_MAX_M * Math.sqrt(flowMax > 0 ? flow / flowMax : 0) });
    const cid = f.properties.crossing;
    if (typeof cid === "string") appearOf.set(cid, Math.min(appearOf.get(cid) ?? Infinity, start));
  }

  // crossings: lifted above the deepest water, level in the middle, ramps at both ends
  const builtCrossings: Crossing[] = [];
  for (const f of crossings?.features ?? []) {
    const line = lineOf(f);
    if (!line || line.length < 2) continue;
    const points = world(line);
    const along = [0];
    for (let i = 1; i < points.length; i++) along.push(along[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
    const total = along[along.length - 1] || 1;
    const top = num(f.properties.depth_max_m) + LIFT_M;
    const lift = along.map((a) => {
      const s = a / total;
      const ramp = Math.min(1, Math.min(s, 1 - s) / RAMP_SHARE);
      return top * Math.sin((Math.PI / 2) * ramp);
    });
    const id = String(f.properties.id ?? "");
    builtCrossings.push({
      id,
      appear: appearOf.get(id) ?? 0,
      required: f.properties.required === true,
      geometry: ribbonGeometry([{ points, lift, width: CROSSING_WIDTH_M }], surfaceY, GROUND_LIFT_M),
      card: crossingCard(f.properties),
    });
  }

  // cut streets, one geometry per hazard switch
  const cutRibbons: Record<string, Ribbon[]> = {};
  for (const f of cut?.features ?? []) {
    const line = lineOf(f);
    if (!line || line.length < 2) continue;
    const points = world(line);
    for (const h of (f.properties.hazards as string[] | undefined) ?? []) {
      const id = HAZARD_SWITCH[h];
      if (id) (cutRibbons[id] ??= []).push({ points, width: CUT_WIDTH_M });
    }
  }

  return {
    tMax,
    edges: ribbonGeometry(ribbons, surfaceY, GROUND_LIFT_M),
    glow: ribbonGeometry(ribbons, surfaceY, GROUND_LIFT_M - 0.2, GLOW_WIDTH),
    crossings: builtCrossings,
    cut: Object.entries(cutRibbons).map(([id, list]) => ({ id, geometry: ribbonGeometry(list, surfaceY, GROUND_LIFT_M - 0.4) })),
  };
}

/** Loads the three network layers from the API. A missing layer stays undefined. */
function useNetworkLayers(project: string) {
  const [layers, setLayers] = useState<{ edges?: FeatureCollection; crossings?: FeatureCollection; cut?: FeatureCollection; done: boolean }>({ done: false });
  useEffect(() => {
    const ctl = new AbortController();
    const get = (key: string) => getLayer(project, key, ctl.signal).catch(() => undefined);
    Promise.all([get(LAYER.edges), get(LAYER.crossings), get(LAYER.cut)]).then(([edges, crossings, cut]) => {
      if (!ctl.signal.aborted) setLayers({ edges, crossings, cut, done: true });
    });
    return () => ctl.abort();
  }, [project]);
  return layers;
}

export function Network({ project, meta }: { project: string; meta: CityMeta }) {
  const world = useWorld();
  const layers = useNetworkLayers(project);
  const built = useMemo(
    () => (layers.edges && layers.edges.features.length ? build(meta, world.surfaceY, layers.edges, layers.crossings, layers.cut) : null),
    [meta, world, layers],
  );

  // What the other parts may ask: a flight skips its network scenes while the layer is empty.
  useEffect(() => {
    if (!layers.done) return;
    shared.network = {
      empty: !built,
      layers: LAYER,
      edges: layers.edges?.features.length ?? 0,
      crossings: layers.crossings?.features.length ?? 0,
      cut: layers.cut?.features.length ?? 0,
      legend: built
        ? [
            "The width of a route follows the share of resident-weighted trips that use it.",
            `A crossing is drawn ${LIFT_M} m above the deepest water on its route.`,
            "Red streets are today’s streets inside a switched-on zone.",
          ]
        : [`The API does not serve the layer ${LAYER.edges} yet, so the network is not drawn.`],
    };
  }, [built, layers]);

  const depthTest = !world.terrain;
  const materials = useMemo(
    () => ({
      glow: ribbonMaterial(NETWORK, true, depthTest),
      edges: ribbonMaterial(NETWORK, false, depthTest),
      crossing: ribbonMaterial(NETWORK, false, true),
      required: ribbonMaterial(REQUIRED, false, true),
      cut: Object.fromEntries(Object.values(HAZARD_SWITCH).map((id) => [id, ribbonMaterial(CUT, false, depthTest)])),
    }),
    [depthTest],
  );

  const group = useRef<THREE.Group>(null);
  const crossingMeshes = useRef<(THREE.Mesh | null)[]>([]);
  const cutMeshes = useRef<Record<string, THREE.Mesh | null>>({});

  useFrame(() => {
    if (!built || !group.current) return;
    const st = twin.get();
    const p = st.progress.network ?? 0;
    group.current.visible = p > 0;
    if (p <= 0) return;
    const now = p * built.tMax;
    const growing = p < 1 ? 1 : 0;
    // The whole layer fades with the first and last part of the playback, so switching off is not a cut.
    const fade = Math.min(1, p * 8);
    for (const m of [materials.edges, materials.glow]) {
      m.uniforms.uTime.value = now;
      m.uniforms.uTip.value = built.tMax * TIP_SHARE;
      m.uniforms.uTipOn.value = growing;
    }
    materials.edges.uniforms.uOpacity.value = EDGE_OPACITY * fade;
    materials.glow.uniforms.uOpacity.value = GLOW_OPACITY * fade;
    for (const m of [materials.crossing, materials.required]) {
      m.uniforms.uTime.value = 1;
      m.uniforms.uOpacity.value = fade;
    }
    built.crossings.forEach((c, i) => {
      const mesh = crossingMeshes.current[i];
      if (mesh) mesh.visible = now >= c.appear;
    });
    for (const c of built.cut) {
      const q = st.progress[c.id] ?? 0;
      const mesh = cutMeshes.current[c.id];
      const m = materials.cut[c.id];
      m.uniforms.uTime.value = 1;
      m.uniforms.uOpacity.value = CUT_OPACITY * q * Math.min(1, 4 * p);
      if (mesh) mesh.visible = q > 0;
    }
  });

  if (!built) return null;
  const select = (card: Card) => (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    twin.select(card);
  };
  return (
    <group ref={group} visible={false}>
      {built.cut.map((c) => (
        <mesh key={c.id} ref={(m) => void (cutMeshes.current[c.id] = m)} geometry={c.geometry} material={materials.cut[c.id]} renderOrder={5} visible={false} />
      ))}
      <mesh geometry={built.glow} material={materials.glow} renderOrder={6} />
      <mesh geometry={built.edges} material={materials.edges} renderOrder={7} />
      {built.crossings.map((c, i) => (
        <mesh
          key={c.id}
          ref={(m) => void (crossingMeshes.current[i] = m)}
          geometry={c.geometry}
          material={c.required ? materials.required : materials.crossing}
          renderOrder={8}
          onClick={select(c.card)}
          onPointerOver={() => void (document.body.style.cursor = "pointer")}
          onPointerOut={() => void (document.body.style.cursor = "")}
        />
      ))}
    </group>
  );
}
