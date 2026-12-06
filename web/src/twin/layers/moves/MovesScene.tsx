// Draws the moves the flight is telling (model.ts): the circle at each origin, the line with its arrowhead,
// the marks that travel along it and the circle at each destination. Everything is flat, a few metres above
// the ground, and drawn without a depth test: a drawing on the city. The roofs around each destination turn
// green as the marks arrive (roofs.ts).
//
// The clock is the playback value of the switch "moves". When the switch goes off the drawing fades as it
// stands; it does not run backwards.

import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { CityMeta } from "../../api";
import { twin } from "../../core/store";
import { e1Set, GOLDEN_CASING, type TimeOfDay } from "../../e1/code";
import { lonLatToLocal, lonLatToWorld } from "../../frame";
import type { MeshArrays } from "../../geometry.worker";
import { createMoves, type MoveFlow } from "./model";
import { tintRoofs } from "./roofs";

const SEGMENTS = 48; // of a circle
const PATH_STEPS = 40; // of a line
const LINE_HALF_M = 11; // half the width of a line
const HEAD_M = 115; // length of the arrowhead
const MARK_M = 52; // radius of a mark
const MARK_RIM = 1.28; // the white rim of a mark, as a multiple of its radius
const RING_M = 17; // width of the rim of a circle
const OUTLINE_M = 14; // width of the ring that stays at the origin
const LIFT_M = 3; // height of the drawing above the ground

type Opaque = THREE.MeshBasicMaterial & { userData: { opacity: number } };

function flat(opacity: number, color?: THREE.Color): Opaque {
  const m = new THREE.MeshBasicMaterial({ vertexColors: !color, color, transparent: true, opacity, depthTest: false, depthWrite: false, toneMapped: false, fog: false, side: THREE.DoubleSide });
  m.userData.opacity = opacity;
  return m as Opaque;
}

type Place = (lon: number, lat: number, lift: number) => [number, number, number];

/** `count` discs (or rings) in one geometry; set(i, centre, radius, colour) moves one of them. */
function makeDiscs(count: number, material: THREE.Material, order: number, place: Place, mPerLon: number, mPerLat: number, lift: number, ring = 0) {
  const tris = ring ? SEGMENTS * 2 : SEGMENTS;
  const pos = new Float32Array(count * tris * 9);
  const col = new Float32Array(count * tris * 9);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  const mesh = new THREE.Mesh(geo, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = order;
  const set = (i: number, centre: [number, number], radius: number, color: THREE.Color) => {
    let k = i * tris * 9;
    const r = Math.max(0, radius);
    const inner = ring ? Math.max(0, r - ring) : 0;
    const put = (lon: number, lat: number) => {
      const p = place(lon, lat, lift);
      pos[k] = p[0];
      pos[k + 1] = p[1];
      pos[k + 2] = p[2];
      col[k] = color.r;
      col[k + 1] = color.g;
      col[k + 2] = color.b;
      k += 3;
    };
    const at = (a: number, rad: number): [number, number] => [centre[0] + (Math.cos(a) * rad) / mPerLon, centre[1] + (Math.sin(a) * rad) / mPerLat];
    for (let s = 0; s < SEGMENTS; s++) {
      const o0 = at((s / SEGMENTS) * Math.PI * 2, r);
      const o1 = at(((s + 1) / SEGMENTS) * Math.PI * 2, r);
      if (ring) {
        const i0 = at((s / SEGMENTS) * Math.PI * 2, inner);
        const i1 = at(((s + 1) / SEGMENTS) * Math.PI * 2, inner);
        for (const q of [i0, o0, o1, i0, o1, i1]) put(q[0], q[1]);
      } else {
        for (const q of [centre, o0, o1]) put(q[0], q[1]);
      }
    }
  };
  const done = () => {
    geo.attributes.position.needsUpdate = true;
    geo.attributes.color.needsUpdate = true;
  };
  return { mesh, set, done };
}

interface Props {
  meta: CityMeta;
  flows: MoveFlow[];
  time: TimeOfDay;
  /** The building tiles of the generated city, for the roofs that turn green. */
  buildings?: MeshArrays[];
  /** True for a point on land the plan frees: its buildings leave and take no residents in. */
  freed?: (east: number, north: number) => boolean;
}

export function MovesScene({ meta, flows, time, buildings, freed }: Props) {
  const parts = useMemo(() => {
    const o = meta.frame.origin;
    const moves = createMoves(flows, o.m_per_deg_lon, o.m_per_deg_lat);
    const place: Place = (lon, lat, lift) => {
      const [x, z] = lonLatToWorld(meta, lon, lat);
      return [x, lift, z];
    };
    const hue = e1Set(time).hue;
    const linear = (hex: string) => new THREE.Color(hex);
    const C = { from: moves.flows.map((f) => linear(hue[f.hazard ?? "river"])), to: linear(hue.plan), white: new THREE.Color(1, 1, 1) };
    const group = new THREE.Group();
    const materials: Opaque[] = [];
    const material = (opacity: number, color?: THREE.Color) => {
      const m = flat(opacity, color);
      materials.push(m);
      return m;
    };
    const n = moves.flows.length;
    const discs = (count: number, opacity: number, order: number, lift: number, ring = 0) => makeDiscs(count, material(opacity), order, place, moves.mPerLon, moves.mPerLat, lift, ring);
    const outline = discs(n, 0.6, 40, LIFT_M, OUTLINE_M);
    const origin = discs(n, 0.45, 41, LIFT_M);
    const landing = discs(n, 0.45, 41, LIFT_M);
    const originRim = discs(n, 1, 42, LIFT_M, RING_M);
    const landingRim = discs(n, 1, 42, LIFT_M, RING_M);

    // lines: one ribbon per move, drawn up to the point the line has reached
    const ink = material(0.88, new THREE.Color(GOLDEN_CASING.color));
    const lines = moves.flows.map((f) => {
      const pos = new Float32Array((PATH_STEPS + 1) * 2 * 3);
      for (let k = 0; k <= PATH_STEPS; k++) {
        const u = k / PATH_STEPS;
        const a = moves.flowPoint(f, Math.max(0, u - 0.01));
        const b = moves.flowPoint(f, Math.min(1, u + 0.01));
        const c = moves.flowPoint(f, u);
        const dx = (b[0] - a[0]) * moves.mPerLon;
        const dy = (b[1] - a[1]) * moves.mPerLat;
        const len = Math.hypot(dx, dy) || 1;
        const ox = (-dy / len) * LINE_HALF_M;
        const oy = (dx / len) * LINE_HALF_M;
        pos.set(place(c[0] + ox / moves.mPerLon, c[1] + oy / moves.mPerLat, LIFT_M), k * 6);
        pos.set(place(c[0] - ox / moves.mPerLon, c[1] - oy / moves.mPerLat, LIFT_M), k * 6 + 3);
      }
      const index: number[] = [];
      for (let k = 0; k < PATH_STEPS; k++) index.push(k * 2, k * 2 + 1, k * 2 + 2, k * 2 + 1, k * 2 + 3, k * 2 + 2);
      const geo = new THREE.BufferGeometry();
      geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
      geo.setIndex(index);
      const mesh = new THREE.Mesh(geo, ink);
      mesh.frustumCulled = false;
      mesh.renderOrder = 43;
      group.add(mesh);
      // arrowhead at the destination
      const head = new THREE.BufferGeometry();
      const pts = [moves.atLanding(f, 0, 0), moves.atLanding(f, -HEAD_M, HEAD_M * 0.45), moves.atLanding(f, -HEAD_M * 0.72, 0), moves.atLanding(f, -HEAD_M, -HEAD_M * 0.45)].map((q) => place(q[0], q[1], LIFT_M));
      head.setAttribute("position", new THREE.BufferAttribute(new Float32Array(pts.flat()), 3));
      head.setIndex([0, 1, 2, 0, 2, 3]);
      const headMesh = new THREE.Mesh(head, ink);
      headMesh.frustumCulled = false;
      headMesh.renderOrder = 44;
      headMesh.visible = false;
      group.add(headMesh);
      return { mesh, headMesh };
    });

    const markCount = moves.flows.reduce((sum, f) => sum + f.leaves.length, 0);
    const rims = discs(markCount, 1, 45, LIFT_M + 1);
    const marks = discs(markCount, 1, 46, LIFT_M + 1);
    for (const d of [outline, origin, originRim, landing, landingRim, rims, marks]) group.add(d.mesh);
    group.visible = false;
    const roof = e1Set(time).plan.roof;
    const roofs = buildings?.length ? tintRoofs(buildings, moves, (lon, lat) => lonLatToLocal(meta, lon, lat), new THREE.Color(roof[0]), new THREE.Color(roof[1]), freed) : null;
    if (roofs) group.add(roofs.mesh);
    return { moves, group, C, materials, outline, origin, originRim, landing, landingRim, lines, rims, marks, roofs };
  }, [meta, flows, time, buildings, freed]);

  useEffect(
    () => () => {
      parts.group.traverse((obj) => {
        if (obj instanceof THREE.Mesh) obj.geometry.dispose();
      });
      for (const m of parts.materials) m.dispose();
      parts.roofs?.dispose();
    },
    [parts],
  );

  // The furthest position the clock has reached while the switch was on: the drawing fades from there.
  const reached = useRef(0);
  const mixed = useMemo(() => new THREE.Color(), []);

  useFrame(() => {
    const state = twin.get();
    const p = state.progress.moves ?? 0;
    const on = !!state.on.moves;
    if (on) reached.current = p;
    else if (p <= 0) reached.current = 0;
    const P = on ? p : reached.current;
    const fade = on || reached.current <= 0 ? 1 : p / reached.current;
    parts.group.visible = P > 0 && fade > 0;
    if (!parts.group.visible) return;
    for (const m of parts.materials) m.opacity = m.userData.opacity * fade;
    parts.roofs?.update(P, fade);
    let k = 0;
    parts.moves.stateAt(P).forEach((s, i) => {
      const f = parts.moves.flows[i];
      const from = parts.C.from[i];
      parts.outline.set(i, f.from, s.outline_m, from);
      parts.origin.set(i, f.from, s.origin_m, from);
      parts.originRim.set(i, f.from, s.origin_m, from);
      parts.landing.set(i, f.to, s.landing_m, parts.C.to);
      parts.landingRim.set(i, f.to, s.landing_m, parts.C.to);
      parts.lines[i].mesh.geometry.setDrawRange(0, Math.round(s.line * PATH_STEPS) * 6);
      parts.lines[i].headMesh.visible = s.head;
      for (const mark of s.marks) {
        mixed.copy(from).lerp(parts.C.to, mark.mix);
        parts.rims.set(k, mark.at, mark.on ? MARK_M * MARK_RIM : 0, parts.C.white);
        parts.marks.set(k, mark.at, mark.on ? MARK_M : 0, mixed);
        k++;
      }
    });
    for (const d of [parts.outline, parts.origin, parts.originRim, parts.landing, parts.landingRim, parts.rims, parts.marks]) d.done();
  });

  return <primitive object={parts.group} />;
}
