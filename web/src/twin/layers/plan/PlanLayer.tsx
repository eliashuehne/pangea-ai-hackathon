// The plan in the scene: freed land by its new use, the receiving buildings with green roofs, the
// housing districts as outlines, and the cards for a district, a freed area and the key figures.
//
// Ported from twin/src/layers/plan.js of the deck.gl twin. What state.plan (0 to 1) plays, in this order:
//   1. the freed land turns green and its planting grows,
//   2. the outlines of the housing districts appear,
//   3. the roofs of the buildings in districts that take residents turn green.
// With plan at 0 the layer draws nothing. Every number on a card comes from the API (layer properties
// or the number register). The constants below are display assumptions.

import { Line } from "@react-three/drei";
import { useFrame, type ThreeEvent } from "@react-three/fiber";
import earcut from "earcut";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { CityMeta, Feature, FeatureCollection } from "../../api";
import { shared } from "../../core/expose";
import type { Numbers } from "../../core/numbers";
import { smooth, twin } from "../../core/store";
import type { MeshArrays } from "../../geometry.worker";
import { MODEL_COVER, MODEL_PLAN } from "../../look";
import { e1Set, type TimeOfDay } from "../../e1/code";
import { useWorld } from "../../world/context";
import { districtCard, figuresCard, freedCard } from "./cards";
import { bounds, createLookup, hash, inPolygon, outlineGrid, outlineOf, polygonsOf, type Poly, type Pt } from "./geometry";

// ---- display assumptions
const PLANT_SPACING_M = 34; // planting sites lie on a lattice of this spacing
const PLANT_LIMIT = 60000; // upper bound of planting sites, the lattice widens beyond it
const COVER_PATCH = 4; // lattice sites per side of one patch of a single land cover
/** How freed land shows: "area" (E1 fill and edge, the rule), "edge" (edge only), "none" (only sunk buildings and planting). */
const FREED_STYLE: "area" | "edge" | "none" = "area";
const FREED_UNDER_WATER = 0.6; // share of its fill the freed area gives up while a flood plays
const ROOF_OPACITY = 0.9;
const ROOF_LIFT_M = 0.25; // the green roof lies this far above the roof of the scene
const OUTLINE_PX = 1.5;
const OUTLINE_OPACITY = 0.7;
const DIM_UNDER_NETWORK = 0.5; // share of strength the plan gives up while the network is shown
const CLICK_MAX_DRAG_PX = 5;

// ---- timing inside state.plan: [start, end] of each part
const T_FREED: [number, number] = [0, 0.42];
const T_PLANTS: [number, number] = [0.22, 1];
const T_DISTRICTS: [number, number] = [0.3, 0.8];
const T_ROOFS: [number, number] = [0.45, 1];
const ramp = (p: number, [a, b]: [number, number]) => smooth((p - a) / (b - a));

// ---- looks per land cover. Colours are the ground colours of the scene's look (MODEL_COVER, index
// order of the cover grid: 1 tree cover, 2 shrubland, 3 grassland, 4 cropland, 6 bare, 8 wetland).
// density: share of lattice sites planted. jitter: 0 = rows, 1 = scattered. height and radius in metres.
interface Cover {
  key: string;
  label: string;
  ground: number;
  plant: string;
  density: number;
  jitter: number;
  height: [number, number];
  radius: number;
}
const COVERS: Record<string, Cover> = {
  "tree cover": { key: "tree", label: "tree cover", ground: MODEL_COVER[1], plant: "#4f9f45", density: 0.5, jitter: 0.95, height: [10, 22], radius: 8 },
  grassland: { key: "grass", label: "grassland", ground: MODEL_COVER[3], plant: "#7cc566", density: 0.1, jitter: 0.95, height: [1, 2.5], radius: 6 },
  shrubland: { key: "shrub", label: "shrubland", ground: MODEL_COVER[2], plant: "#86b85c", density: 0.3, jitter: 0.95, height: [2, 5], radius: 6 },
  wetland: { key: "wetland", label: "wetland", ground: MODEL_COVER[8], plant: "#5fae96", density: 0.16, jitter: 0.95, height: [1.5, 3.5], radius: 5 },
  cropland: { key: "crop", label: "cropland (orchards and fields)", ground: MODEL_COVER[4], plant: "#8fbf52", density: 1, jitter: 0, height: [3, 5], radius: 5.5 },
};
// Until the API serves the documented uses (plan/freed_land_uses.json), the covers follow words in
// `new_use` of the layer. A feature that carries `target_cover` uses that instead.
const USE_WORDS: { match: RegExp; covers: string[] }[] = [
  { match: /river|flood|retention/i, covers: ["grassland", "tree cover"] },
  { match: /shore|tidal|dune|coast|marsh|wetland/i, covers: ["grassland", "shrubland", "wetland"] },
  { match: /orchard|fire|huerta|field|paddy|paddies/i, covers: ["cropland"] },
  { match: /forest|slope/i, covers: ["tree cover"] },
];
const COVER_DEFAULT = ["grassland", "tree cover"];

function coversOf(p: Record<string, unknown>): Cover[] {
  const named = Array.isArray(p.target_cover) ? p.target_cover.map((c) => String(c).toLowerCase()) : [];
  let names = named.filter((n) => COVERS[n]);
  if (!names.length) {
    const found = new Set<string>();
    for (const part of String(p.new_use ?? "").split(" / ")) {
      const use = USE_WORDS.find((u) => u.match.test(part));
      for (const c of use ? use.covers : []) found.add(c);
    }
    names = found.size ? [...found] : COVER_DEFAULT;
  }
  return names.map((n) => COVERS[n]);
}

interface Area {
  feature: Feature;
  polys: Poly[];
  covers: Cover[];
}

/** One mesh of flat polygons at ground height, with the feature index of every triangle. */
function flatMesh(areas: Area[], surfaceY: (x: number, z: number) => number, lift: number, colorOf?: (a: Area) => THREE.Color) {
  const pos: number[] = [];
  const col: number[] = [];
  const owner: number[] = [];
  areas.forEach((area, index) => {
    const c = colorOf ? colorOf(area) : null;
    for (const poly of area.polys) {
      const flat: number[] = [];
      const holes: number[] = [];
      poly.forEach((ring, r) => {
        if (r > 0) holes.push(flat.length / 2);
        for (const [x, y] of ring.slice(0, -1)) flat.push(x, y);
      });
      const tri = earcut(flat, holes);
      for (let i = 0; i < tri.length; i += 3) {
        // wind every triangle so that it faces up
        const ids = [tri[i], tri[i + 1], tri[i + 2]];
        const [ax, ay, bx, by, cx, cy] = ids.flatMap((k) => [flat[k * 2], flat[k * 2 + 1]]);
        if ((bx - ax) * (cy - ay) - (by - ay) * (cx - ax) < 0) ids.reverse();
        for (const k of ids) {
          const x = flat[k * 2];
          const z = -flat[k * 2 + 1];
          pos.push(x, surfaceY(x, z) + lift, z);
          if (c) col.push(c.r, c.g, c.b);
        }
        owner.push(index);
      }
    }
  });
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  if (colorOf) geo.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
  geo.computeVertexNormals();
  return { geo, owner };
}

/** The roofs of the scene's buildings that stand in a receiving district, as one mesh just above them. */
// The API serves the plan per district, not per receiving cell. Display rule until it serves the cells:
// in a district the share of roofs drawn green equals the share of its plan residents who move in.
function greenRoofs(tiles: MeshArrays[], share: (x: number, north: number) => number) {
  const pos: number[] = [];
  for (const t of tiles) {
    let seed = NaN;
    let keep = false;
    for (let i = 0; i < t.index.length; i += 3) {
      const a = t.index[i];
      const b = t.index[i + 1];
      const c = t.index[i + 2];
      if (t.normal[a * 3 + 1] < 0.99 || t.normal[b * 3 + 1] < 0.99 || t.normal[c * 3 + 1] < 0.99) continue;
      // A roof vertex carries x, north, building height and the seed of its building (geometry.worker.ts).
      const s = t.extra[a * 4 + 3];
      if (s !== seed) {
        seed = s;
        keep = s < share(t.extra[a * 4], t.extra[a * 4 + 1]); // the seed of a building is a fixed number from 0 to 1
      }
      if (!keep) continue;
      for (const v of [a, b, c]) pos.push(t.position[v * 3], t.position[v * 3 + 1] + ROOF_LIFT_M, t.position[v * 3 + 2]);
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
  geo.computeVertexNormals();
  return geo;
}

interface Props {
  meta: CityMeta;
  districts?: FeatureCollection;
  freed?: FeatureCollection;
  /** The building tiles of the scene, when the generated city is shown. */
  buildings?: MeshArrays[];
  /** The number register of the project (LayerContext.numbers). */
  register: Numbers;
  /** Time of day: night takes the E1 set for a dark ground. */
  time?: TimeOfDay;
}

export function PlanLayer({ meta, districts, freed, buildings, register, time = "day" }: Props) {
  const e1 = e1Set(time === "night" ? "night" : "day").plan;
  const hue = e1Set(time === "night" ? "night" : "day").hue.plan;
  const world = useWorld();
  const [selected, setSelected] = useState<Pt[][] | null>(null);
  const selectedCard = useRef<unknown>(null);

  const districtAreas = useMemo<Area[]>(
    () => (districts?.features ?? []).map((feature) => ({ feature, polys: polygonsOf(meta, feature), covers: [] })).filter((a) => a.polys.length),
    [meta, districts],
  );
  const freedAreas = useMemo<Area[]>(
    () => (freed?.features ?? []).map((feature) => ({ feature, polys: polygonsOf(meta, feature), covers: coversOf(feature.properties) })).filter((a) => a.polys.length),
    [meta, freed],
  );

  // ---- freed land: ground by cover, one mesh
  const freedMesh = useMemo(
    () =>
      // docs/twin-design.md, section 3: freed land is a light green area in the E1 plan colour with a green edge.
      // (A mix of the ground colours under it read as a grey-green veil over the 40 km² the plan frees.)
      flatMesh(freedAreas, world.surfaceY, 0.45, () => new THREE.Color(e1.freed)),
    [freedAreas, world, e1],
  );
  // The edge of all freed land together: edges shared by two pieces cancel.
  const freedEdge = useMemo(() => {
    const polys = freedAreas.flatMap((a) => a.polys);
    const pts: THREE.Vector3[] = [];
    if (!polys.length) return pts;
    for (const path of outlineOf(polys, outlineGrid(meta, polys))) {
      for (let i = 0; i < path.length - 1; i++) {
        for (const [x, y] of [path[i], path[i + 1]]) pts.push(new THREE.Vector3(x, world.surfaceY(x, -y) + 0.9, -y));
      }
    }
    return pts;
  }, [freedAreas, meta, world]);

  // ---- planting: one instanced mesh per cover, sites on one lattice across the city
  const plants = useMemo(() => {
    let area = 0;
    for (const a of freedAreas) for (const poly of a.polys) {
      const [w, s, e, n] = bounds(poly);
      area += (e - w) * (n - s);
    }
    const spacing = Math.max(PLANT_SPACING_M, Math.sqrt(area / PLANT_LIMIT));
    const sites = new Map<string, { cover: Cover; list: number[] }>();
    for (const a of freedAreas) {
      for (const poly of a.polys) {
        const [w, s, e, n] = bounds(poly);
        for (let i = Math.ceil(w / spacing - 0.5); (i + 0.5) * spacing < e; i++) {
          for (let j = Math.ceil(s / spacing - 0.5); (j + 0.5) * spacing < n; j++) {
            // one land cover per patch, so fields, marsh and tree stands form areas
            const cover = a.covers[Math.floor(hash(Math.floor(i / COVER_PATCH), Math.floor(j / COVER_PATCH), 1) * a.covers.length) % a.covers.length];
            if (hash(i, j, 2) >= cover.density) continue;
            const x = (i + 0.5 + (hash(i, j, 3) - 0.5) * cover.jitter) * spacing;
            const y = (j + 0.5 + (hash(i, j, 4) - 0.5) * cover.jitter) * spacing;
            if (!inPolygon(x, y, poly)) continue;
            let group = sites.get(cover.key);
            if (!group) sites.set(cover.key, (group = { cover, list: [] }));
            group.list.push(x, y, cover.height[0] + (cover.height[1] - cover.height[0]) * hash(i, j, 5), 0.75 + 0.25 * hash(i, j, 6));
          }
        }
      }
    }
    const cone = new THREE.ConeGeometry(1, 1, 6);
    cone.translate(0, 0.5, 0);
    const m = new THREE.Matrix4();
    const color = new THREE.Color();
    return [...sites.values()].map(({ cover, list }) => {
      const mesh = new THREE.InstancedMesh(cone, new THREE.MeshStandardMaterial({ roughness: 0.9, transparent: true }), list.length / 4);
      for (let k = 0; k < list.length / 4; k++) {
        const x = list[k * 4];
        const z = -list[k * 4 + 1];
        m.makeScale(cover.radius, list[k * 4 + 2], cover.radius).setPosition(x, world.surfaceY(x, z), z);
        mesh.setMatrixAt(k, m);
        mesh.setColorAt(k, color.set(cover.plant).multiplyScalar(list[k * 4 + 3]));
      }
      mesh.instanceMatrix.needsUpdate = true;
      if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
      mesh.frustumCulled = false;
      mesh.castShadow = true;
      return mesh;
    });
  }, [freedAreas, world]);
  useEffect(() => () => plants.forEach((mesh) => (mesh.material as THREE.Material).dispose()), [plants]);

  // ---- districts: outline per district, an unseen mesh for clicks
  const districtOutlines = useMemo(() => {
    const grid = outlineGrid(meta, districtAreas.flatMap((a) => a.polys));
    return districtAreas.map((a) => outlineOf(a.polys, grid));
  }, [meta, districtAreas]);
  const outlineSegments = useMemo(() => {
    const pts: THREE.Vector3[] = [];
    for (const paths of districtOutlines) {
      for (const path of paths) {
        for (let i = 0; i < path.length - 1; i++) {
          for (const [x, y] of [path[i], path[i + 1]]) pts.push(new THREE.Vector3(x, world.surfaceY(x, -y) + 0.8, -y));
        }
      }
    }
    return pts;
  }, [districtOutlines, world]);
  const districtMesh = useMemo(() => flatMesh(districtAreas, world.surfaceY, 0.3), [districtAreas, world]);

  // ---- green roofs on the buildings of districts that take residents
  const roofGeo = useMemo(() => {
    if (!buildings?.length) return null;
    const takes = districtAreas.filter((a) => Number(a.feature.properties.residents_moved_in) > 0);
    const lookup = createLookup(
      takes.flatMap((a) => {
        const p = a.feature.properties;
        const item = Math.min(1, Number(p.residents_moved_in) / Math.max(1, Number(p.residents)));
        return a.polys.map((poly) => ({ poly, item }));
      }),
    );
    return greenRoofs(buildings, (x, north) => lookup(x, north) ?? 0);
  }, [buildings, districtAreas]);

  // ---- the key figures, offered to the surface and the flight: window.twin.shared.plan.figures()
  useEffect(() => {
    shared.plan = { figuresCard: () => figuresCard(register), figures: () => twin.select(figuresCard(register)) };
    return () => {
      delete shared.plan;
    };
  }, [register]);

  // ---- playback
  const group = useRef<THREE.Group>(null);
  const freedMat = useRef<THREE.MeshStandardMaterial>(null);
  const roofMat = useRef<THREE.MeshStandardMaterial>(null);
  const plantGroup = useRef<THREE.Group>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const outline = useRef<any>(null);
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const freedLine = useRef<any>(null);
  const selection = useRef<THREE.Group>(null);
  useFrame(() => {
    const state = twin.get();
    const p = state.plan;
    if (group.current) group.current.visible = p > 0;
    if (p <= 0) return;
    const quiet = 1 - DIM_UNDER_NETWORK * Math.min(1, Math.max(0, state.progress.network ?? 0));
    const f = ramp(p, T_FREED);
    // When a flood plays over the plan, the water is drawn after the freed land (renderOrder 2, the zones 3, the river 4) and the
    // area gives way to it, so the returning flood reads as water and not as faint depth lines.
    const water = Math.max(state.progress.river ?? 0, state.progress.coast ?? 0);
    if (freedMat.current) freedMat.current.opacity = FREED_STYLE === "area" ? e1.freedFill * f * (1 - FREED_UNDER_WATER * smooth(water)) : 0;
    if (freedLine.current?.material) {
      freedLine.current.visible = FREED_STYLE !== "none" && f > 0;
      freedLine.current.material.opacity = e1.edge.alpha * f;
    }
    const grow = ramp(p, T_PLANTS);
    if (plantGroup.current) {
      plantGroup.current.visible = grow > 0;
      // on flat ground the planting grows out of the ground; on terrain it only fades in
      plantGroup.current.scale.y = world.terrain ? 1 : Math.max(0.001, grow);
    }
    for (const mesh of plants) (mesh.material as THREE.MeshStandardMaterial).opacity = Math.min(1, grow * 3) * (0.5 + 0.5 * quiet);
    const d = ramp(p, T_DISTRICTS);
    if (outline.current?.material) {
      outline.current.visible = d > 0;
      outline.current.material.opacity = OUTLINE_OPACITY * quiet * d;
    }
    if (roofMat.current) roofMat.current.opacity = ROOF_OPACITY * ramp(p, T_ROOFS);
    // the outline of the clicked object stays while its card is open
    if (selection.current) selection.current.visible = state.selection === selectedCard.current;
  });

  const click = (areas: Area[], owner: number[], kind: "district" | "freed") => (e: ThreeEvent<MouseEvent>) => {
    if (twin.get().plan < 0.5 || e.delta > CLICK_MAX_DRAG_PX || e.faceIndex == null) return;
    const area = areas[owner[e.faceIndex]];
    if (!area) return;
    e.stopPropagation();
    const card = kind === "district" ? districtCard(area.feature.properties) : freedCard(area.feature.properties, area.covers.map((c) => c.label));
    selectedCard.current = card;
    setSelected(kind === "district" ? districtOutlines[owner[e.faceIndex]] : area.polys.map((poly) => poly[0]));
    twin.select(card);
  };

  const selectedLines = useMemo(
    () => (selected ?? []).map((path) => path.map(([x, y]) => new THREE.Vector3(x, world.surfaceY(x, -y) + 1.2, -y))),
    [selected, world],
  );

  return (
    <group ref={group} visible={false}>
      <mesh geometry={freedMesh.geo} renderOrder={2} onClick={click(freedAreas, freedMesh.owner, "freed")}>
        <meshStandardMaterial ref={freedMat} vertexColors transparent opacity={0} roughness={0.95} depthWrite={false} depthTest={!world.terrain} polygonOffset polygonOffsetFactor={-4} />
      </mesh>
      {freedEdge.length ? <Line ref={freedLine} points={freedEdge} segments color={hue} lineWidth={e1.edge.px} transparent opacity={0} depthWrite={false} renderOrder={5} /> : null}
      <group ref={plantGroup}>
        {plants.map((mesh, i) => (
          <primitive key={i} object={mesh} />
        ))}
      </group>
      <mesh geometry={districtMesh.geo} onClick={click(districtAreas, districtMesh.owner, "district")}>
        <meshBasicMaterial transparent opacity={0} depthWrite={false} colorWrite={false} />
      </mesh>
      {outlineSegments.length ? <Line ref={outline} points={outlineSegments} segments color={MODEL_PLAN.outline} lineWidth={OUTLINE_PX} transparent opacity={0} depthWrite={false} renderOrder={6} /> : null}
      {roofGeo ? (
        <mesh geometry={roofGeo} renderOrder={3}>
          <meshStandardMaterial ref={roofMat} color={MODEL_COVER[1]} transparent opacity={0} roughness={0.9} polygonOffset polygonOffsetFactor={-2} />
        </mesh>
      ) : null}
      <group ref={selection}>
        {selectedLines.map((pts, i) => (
          <Line key={i} points={pts} color="#ffffff" lineWidth={OUTLINE_PX + 2} depthTest={false} renderOrder={7} />
        ))}
      </group>
    </group>
  );
}
