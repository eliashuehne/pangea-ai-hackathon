// The buildings that take the residents in: the roofs around each destination turn green as the marks arrive.
//
// As chosen in the motion study (U1, 5 December 2026): near the destination almost every building changes,
// towards the edge fewer and fewer, each in its own shade between the two roof greens of the plan, so the
// patch has no hard outline and is no square of cells. A building changes when the marks reach it: the
// ones at the destination first, the ones at the edge last.
//
// The layer does not touch the buildings of the scene. It lays a plate on each roof: the roof triangles of
// the building tiles, lifted a little.

import * as THREE from "three";
import type { MeshArrays } from "../../geometry.worker";
import type { Moves } from "./model";

const RADIUS_PER_CIRCLE = 9 / 2.1; // patch radius per metre of circle radius: 9 m against 2.1 m per root of the residents
const RADIUS_MIN_M = 320;
const RADIUS_MAX_M = 650;
const CHANCE_EXPONENT = 0.6; // how fast the share of changed buildings falls towards the edge
const SHADE_FROM = 0.35; // the lightest shade used, as a share of the way from the light to the deep green
const APPEAR = 0.03; // share of the clock a roof takes to change
const OPACITY = 0.92;
const LIFT_M = 0.5;
const UP = 0.9; // a face counts as roof from this upward share of its normal

const clamp01 = (v: number) => Math.max(0, Math.min(1, v));
const smooth = (t: number) => t * t * (3 - 2 * t);
/** The same fixed random numbers for a building in every take. */
const hash = (a: number, b: number, salt: number) => (Math.imul(Math.imul(Math.round(a) + 7919, 31) ^ Math.imul(Math.round(b) + 104729, 131) ^ (salt * 2654435761), 2246822519) >>> 0) / 4294967296;

export interface TintedRoofs {
  mesh: THREE.Mesh;
  /** P: position of the clock of the moves. fade: 1, or less while the drawing leaves. */
  update(P: number, fade: number): void;
  dispose(): void;
  buildings: number;
}

/**
 * @param tiles    the building tiles of the generated city
 * @param moves    the moves being told
 * @param toLocal  (longitude, latitude) => metres east and north of the city origin
 * @param skip     true for a building that does not take part (it stands on land the plan frees)
 */
export function tintRoofs(tiles: MeshArrays[], moves: Moves, toLocal: (lon: number, lat: number) => [number, number], light: THREE.Color, deep: THREE.Color, skip?: (east: number, north: number) => boolean): TintedRoofs | null {
  const landings = moves.flows.map((f) => {
    const [x, y] = toLocal(f.to[0], f.to[1]);
    return { x, y, R: Math.max(RADIUS_MIN_M, Math.min(RADIUS_MAX_M, f.radius_m * RADIUS_PER_CIRCLE)), f };
  });
  interface Roof {
    order: number;
    color: THREE.Color;
    start: number;
    count: number;
    shown: number;
  }
  const byBuilding = new Map<string, Roof | null>();
  const pos: number[] = [];
  const col: number[] = [];
  const roofs: Roof[] = [];
  const pending = new Map<Roof, number[]>();

  for (const tile of tiles) {
    const anchor = tile.anchor;
    if (!anchor) continue;
    for (let t = 0; t < tile.index.length; t += 3) {
      const a = tile.index[t];
      const b = tile.index[t + 1];
      const c = tile.index[t + 2];
      if (tile.normal[a * 3 + 1] < UP || tile.normal[b * 3 + 1] < UP || tile.normal[c * 3 + 1] < UP) continue;
      if (tile.extra[a * 4 + 2] < 0) continue; // rooftop equipment
      const east = anchor[a * 2];
      const north = anchor[a * 2 + 1];
      const key = `${east}:${north}`;
      let roof = byBuilding.get(key);
      if (roof === undefined) {
        roof = null;
        let best: (typeof landings)[number] | null = null;
        let bestD = Infinity;
        for (const l of landings) {
          const d = Math.hypot(east - l.x, north - l.y);
          if (d <= l.R && d < bestD) {
            best = l;
            bestD = d;
          }
        }
        if (best && !(skip && skip(east, north))) {
          const chance = Math.pow(1 - Math.pow(bestD / best.R, 2), CHANCE_EXPONENT);
          if (hash(east, north, 31) <= chance) {
            const f = best.f;
            roof = {
              order: f.leaveFrom + f.travel + (f.leaveTo - f.leaveFrom) * (0.15 + 0.85 * (bestD / best.R)),
              color: light.clone().lerp(deep, SHADE_FROM + (1 - SHADE_FROM) * hash(east, north, 32)),
              start: 0,
              count: 0,
              shown: -1,
            };
            roofs.push(roof);
            pending.set(roof, []);
          }
        }
        byBuilding.set(key, roof);
      }
      if (roof) pending.get(roof)?.push(a, b, c);
    }
    // the triangles of this tile go into the common geometry
    for (const [roof, list] of pending) {
      if (!list.length) continue;
      if (roof.count === 0) roof.start = pos.length / 3;
      // a building lies in one tile, so its vertices stay together
      for (const i of list) {
        pos.push(tile.position[i * 3], tile.position[i * 3 + 1] + LIFT_M, tile.position[i * 3 + 2]);
        col.push(roof.color.r, roof.color.g, roof.color.b, 0);
      }
      roof.count += list.length;
      list.length = 0;
    }
  }
  const live = roofs.filter((r) => r.count > 0);
  if (!live.length) return null;

  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(pos), 3));
  const color = new THREE.BufferAttribute(new Float32Array(col), 4);
  geo.setAttribute("color", color);
  const material = new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, depthWrite: false, toneMapped: false, fog: false, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  const mesh = new THREE.Mesh(geo, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = 30;

  return {
    mesh,
    buildings: live.length,
    update(P, fade) {
      let changed = false;
      for (const r of live) {
        const alpha = OPACITY * smooth(clamp01((P - r.order) / APPEAR)) * fade;
        if (alpha === r.shown) continue;
        r.shown = alpha;
        for (let i = r.start; i < r.start + r.count; i++) color.array[i * 4 + 3] = alpha;
        changed = true;
      }
      if (changed) color.needsUpdate = true;
    },
    dispose() {
      geo.dispose();
      material.dispose();
    },
  };
}
