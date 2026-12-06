import { useEffect, useMemo } from 'react';
import * as THREE from 'three';
import { useFrame } from '@react-three/fiber';

// Draws the moves of a motion score (U1: circles and dots) in a React Three Fiber scene:
// the circle at each origin, the line with its arrowhead, the marks that travel along it, the circle
// at each landing point, and the cleared land as parkland.
//
// It knows nothing about the scene. The scene gives it `toScene`, which turns longitude, latitude and
// height into scene coordinates, and may give it `buildings`, an adapter that hides and tints the
// scene's own buildings (see worldBuildings.js for the model city).
//
// props
//   moves      the model from createMoves(file, score) in moves.js
//   toScene    (longitude, latitude, height_m) => [x, y, z]
//   layers     a ref whose .current holds the layer values of this frame, as PlaybackCamera's
//              onFrame reports them: { moves, affected, green, ... }
//   buildings  optional { update(P, layers) }: called every frame with the clock of the moves and the layer values
//   lift       height in metres at which the flat marks are drawn (default 3)
//
// Everything is drawn without a depth test, over the buildings, like a drawing on the city.

const SEGMENTS = 48; // of a circle
const PATH_STEPS = 40; // of a line
const LINE_HALF_M = 9; // half the width of a line
const HEAD_M = 95; // length of the arrowhead
const MARK_M = 44; // radius of a mark
const MARK_RIM = 1.28; // the white rim of a mark, as a multiple of its radius

const linear = (rgb) => new THREE.Color().setRGB(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, THREE.SRGBColorSpace);

function flatMaterial(opacity, order) {
  return new THREE.MeshBasicMaterial({ vertexColors: true, transparent: true, opacity, depthTest: false, depthWrite: false, toneMapped: false, fog: false, side: THREE.DoubleSide, userData: { order } });
}

/** `count` discs of SEGMENTS triangles each in one geometry; set(i, centre, radius, colour) moves one of them. */
function makeDiscs(count, material, order, moves, toScene, lift, ring = 0) {
  const tris = ring ? SEGMENTS * 2 : SEGMENTS;
  const pos = new Float32Array(count * tris * 9);
  const col = new Float32Array(count * tris * 9);
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  const mesh = new THREE.Mesh(geo, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = order;
  const put = (k, lon, lat) => {
    const p = toScene(lon, lat, lift);
    pos[k] = p[0];
    pos[k + 1] = p[1];
    pos[k + 2] = p[2];
  };
  const set = (i, centre, radius, color) => {
    let k = i * tris * 9;
    const r = Math.max(0, radius);
    const inner = ring ? Math.max(0, r - ring) : 0;
    for (let s = 0; s < SEGMENTS; s++) {
      const a0 = (s / SEGMENTS) * Math.PI * 2;
      const a1 = ((s + 1) / SEGMENTS) * Math.PI * 2;
      const at = (a, rad) => [centre[0] + (Math.cos(a) * rad) / moves.mPerLon, centre[1] + (Math.sin(a) * rad) / moves.mPerLat];
      const o0 = at(a0, r);
      const o1 = at(a1, r);
      if (ring) {
        const i0 = at(a0, inner);
        const i1 = at(a1, inner);
        for (const q of [i0, o0, o1, i0, o1, i1]) {
          put(k, q[0], q[1]);
          col[k] = color.r;
          col[k + 1] = color.g;
          col[k + 2] = color.b;
          k += 3;
        }
      } else {
        for (const q of [centre, o0, o1]) {
          put(k, q[0], q[1]);
          col[k] = color.r;
          col[k + 1] = color.g;
          col[k + 2] = color.b;
          k += 3;
        }
      }
    }
  };
  const done = () => {
    geo.attributes.position.needsUpdate = true;
    geo.attributes.color.needsUpdate = true;
  };
  return { mesh, set, done };
}

export function MovesLayer({ moves, toScene, layers, buildings, lift = 3 }) {
  const parts = useMemo(() => {
    if (!moves) return null;
    const n = moves.flows.length;
    const group = new THREE.Group();
    const C = { from: linear(moves.palette.from), to: linear(moves.palette.to), line: linear(moves.palette.line), white: new THREE.Color(1, 1, 1) };

    // cleared land: one picture on the ground, under everything else of this layer
    const park = moves.parkPicture(moves.palette.park);
    const [w, s, e, nn] = park.bounds;
    const tex = new THREE.CanvasTexture(park.canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    const quad = new THREE.BufferGeometry();
    const corners = [[w, nn], [e, nn], [e, s], [w, s]].map(([lon, lat]) => toScene(lon, lat, 0.35));
    quad.setAttribute('position', new THREE.BufferAttribute(new Float32Array(corners.flat()), 3));
    quad.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 1, 1, 1, 1, 0, 0, 0]), 2));
    quad.setIndex([0, 2, 1, 0, 3, 2]);
    const parkMesh = new THREE.Mesh(quad, new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0, depthWrite: false, toneMapped: false, side: THREE.DoubleSide }));
    parkMesh.frustumCulled = false;
    parkMesh.renderOrder = 4;
    group.add(parkMesh);

    const outline = makeDiscs(n, flatMaterial(0.6, 40), 40, moves, toScene, lift, 12);
    const origin = makeDiscs(n, flatMaterial(0.45, 41), 41, moves, toScene, lift);
    const landing = makeDiscs(n, flatMaterial(0.45, 41), 41, moves, toScene, lift);
    const landingRim = makeDiscs(n, flatMaterial(1, 42), 42, moves, toScene, lift, 14);
    const originRim = makeDiscs(n, flatMaterial(1, 42), 42, moves, toScene, lift, 14);

    // lines: one ribbon per flow, drawn up to the point the line has reached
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
        pos.set(toScene(c[0] + ox / moves.mPerLon, c[1] + oy / moves.mPerLat, lift), k * 6);
        pos.set(toScene(c[0] - ox / moves.mPerLon, c[1] - oy / moves.mPerLat, lift), k * 6 + 3);
      }
      const index = [];
      for (let k = 0; k < PATH_STEPS; k++) index.push(k * 2, k * 2 + 1, k * 2 + 2, k * 2 + 1, k * 2 + 3, k * 2 + 2);
      const geo = new THREE.BufferGeometry();
      geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
      geo.setIndex(index);
      const mesh = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color: C.line, transparent: true, opacity: 0.88, depthTest: false, depthWrite: false, toneMapped: false, fog: false, side: THREE.DoubleSide }));
      mesh.frustumCulled = false;
      mesh.renderOrder = 43;
      group.add(mesh);
      // arrowhead at the landing point
      const head = new THREE.BufferGeometry();
      const pts = [moves.atLanding(f, 0, 0), moves.atLanding(f, -HEAD_M, HEAD_M * 0.45), moves.atLanding(f, -HEAD_M * 0.72, 0), moves.atLanding(f, -HEAD_M, -HEAD_M * 0.45)].map((q) => toScene(q[0], q[1], lift));
      head.setAttribute('position', new THREE.BufferAttribute(new Float32Array(pts.flat()), 3));
      head.setIndex([0, 1, 2, 0, 2, 3]);
      const headMesh = new THREE.Mesh(head, mesh.material);
      headMesh.frustumCulled = false;
      headMesh.renderOrder = 44;
      headMesh.visible = false;
      group.add(headMesh);
      return { mesh, headMesh };
    });

    const markCount = moves.flows.reduce((sum, f) => sum + f.marks.length, 0);
    const rims = makeDiscs(markCount, flatMaterial(1, 45), 45, moves, toScene, lift + 1);
    const marks = makeDiscs(markCount, flatMaterial(1, 46), 46, moves, toScene, lift + 1);
    for (const d of [outline, origin, originRim, landing, landingRim, rims, marks]) group.add(d.mesh);
    return { group, C, parkMesh, tex, outline, origin, originRim, landing, landingRim, lines, rims, marks };
  }, [moves, toScene, lift]);

  useEffect(() => () => {
    if (!parts) return;
    parts.tex.dispose();
    parts.group.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
    });
  }, [parts]);

  useFrame(() => {
    if (!parts) return;
    const L = (layers && layers.current) || {};
    const P = L.moves || 0;
    const affected = moves.originsOf(L);
    parts.parkMesh.material.opacity = 0.92 * (L.green || 0);
    parts.parkMesh.visible = (L.green || 0) > 0;
    const state = moves.stateAt(P, affected);
    const mixed = new THREE.Color();
    let m = 0;
    state.forEach((s, i) => {
      const f = moves.flows[i];
      parts.outline.set(i, f.from, s.outline_m, parts.C.from);
      parts.origin.set(i, f.from, s.origin_m, parts.C.from);
      parts.originRim.set(i, f.from, s.origin_m, parts.C.from);
      parts.landing.set(i, f.to, s.landing_m, parts.C.to);
      parts.landingRim.set(i, f.to, s.landing_m, parts.C.to);
      parts.lines[i].mesh.geometry.setDrawRange(0, Math.round(s.line * PATH_STEPS) * 6);
      parts.lines[i].headMesh.visible = s.head;
      for (const mark of s.marks) {
        mixed.copy(parts.C.from).lerp(parts.C.to, mark.mix);
        parts.rims.set(m, mark.at, mark.on ? MARK_M * MARK_RIM : 0, parts.C.white);
        parts.marks.set(m, mark.at, mark.on ? MARK_M : 0, mixed);
        m++;
      }
    });
    for (const d of [parts.outline, parts.origin, parts.originRim, parts.landing, parts.landingRim, parts.rims, parts.marks]) d.done();
    if (buildings) buildings.update(P, L);
  });

  return parts ? <primitive object={parts.group} /> : null;
}
