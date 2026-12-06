import * as THREE from 'three';

// Adapter between the moves (moves.js) and the buildings of the model city (design-study/world).
// This file is specific to that scene. The world study draws all buildings as one mesh; each
// building owns a fixed stretch of its vertices (four per wall, then one per roof corner, in the order
// of the list). The adapter finds those stretches and changes heights and colours in place:
//
//   a building on cleared land   takes the colour of the zone (when the flood reaches it, or with the
//                                track `affected`), then sinks into the ground when the marks of its
//                                block leave, and is hidden
//   a building near a landing    takes the tint of the plan and grows when the marks arrive
//
// Another scene needs its own adapter with the same single method: update(P, layers).

const SINK = 0.014; // share of the clock a building takes to sink or to change
const HIDDEN_Y = -80; // sunk buildings wait below the ground

const smooth = (t) => t * t * (3 - 2 * t);
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const linearBytes = (rgb) => {
  const c = new THREE.Color().setRGB(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255, THREE.SRGBColorSpace);
  return [c.r * 255, c.g * 255, c.b * 255];
};

/**
 * @param world  the object from createWorld of the world study
 * @param data   the city data of the world study (data.buildings.buildings, data.meta.frame.origin)
 * @param moves  the model from createMoves
 */
export function createWorldBuildings(world, data, moves) {
  const list = data.buildings.buildings;
  const o = data.meta.frame.origin;
  // the same count of corners per building as the world study uses
  const items = [];
  let v = 0;
  for (let i = 0; i < list.length; i++) {
    const b = list[i];
    let n = (b.length - 1) >> 1;
    if (n > 1 && b[1] === b[1 + 2 * (n - 1)] && b[2] === b[2 + 2 * (n - 1)]) n--;
    if (n < 3) continue;
    let x = 0;
    let y = 0;
    for (let a = 0; a < n; a++) {
      x += b[1 + 2 * a];
      y += b[2 + 2 * a];
    }
    items.push({ start: v, n, h: b[0], centre: [o.lon + x / n / o.m_per_deg_lon, o.lat + y / n / o.m_per_deg_lat] });
    v += 5 * n;
  }
  const mesh = world.group.children.find((m) => m.isMesh && m.geometry.attributes.color && m.geometry.attributes.position.count === v);
  if (!mesh) {
    console.warn('[moves] the building mesh of the world study was not found; buildings stay as they are');
    return { update() {} };
  }
  const sun = world.group.children.find((m) => m.isDirectionalLight);
  const pos = mesh.geometry.attributes.position;
  const col = mesh.geometry.attributes.color;
  const col0 = col.array.slice();
  const zone = linearBytes(moves.palette.building_in_zone);
  const light = linearBytes(moves.palette.tint_light);
  const deep = linearBytes(moves.palette.tint_deep);

  const roles = moves.assign(items.map((it) => it.centre));
  const leaving = [];
  const tinted = [];
  items.forEach((it, i) => {
    const r = roles[i];
    if (!r) return;
    it.order = r.order;
    it.shown = -1; // last drawn state, so only changes are written
    it.role = r;
    it.marked = -1;
    if (r.kind === 'leave') leaving.push(it);
    else {
      it.degree = r.degree;
      // on the coloured roofs of this scene the light end of the tint reads as grey, so the range starts further in
      it.tint = light.map((c, k) => c + (deep[k] - c) * (0.35 + 0.65 * r.degree));
      tinted.push(it);
    }
  });

  const setTop = (it, y) => {
    const a = pos.array;
    for (let w = 0; w < it.n; w++) {
      a[(it.start + 4 * w + 2) * 3 + 1] = y;
      a[(it.start + 4 * w + 3) * 3 + 1] = y;
    }
    for (let r = 0; r < it.n; r++) a[(it.start + 4 * it.n + r) * 3 + 1] = y;
  };
  const setBase = (it, y) => {
    const a = pos.array;
    for (let w = 0; w < it.n; w++) {
      a[(it.start + 4 * w) * 3 + 1] = y;
      a[(it.start + 4 * w + 1) * 3 + 1] = y;
    }
  };
  const setColour = (it, target, k) => {
    const a = col.array;
    const from = it.start * 3;
    const to = (it.start + 5 * it.n) * 3;
    for (let p = from; p < to; p += 3) {
      a[p] = col0[p] + (target[0] - col0[p]) * k;
      a[p + 1] = col0[p + 1] + (target[1] - col0[p + 1]) * k;
      a[p + 2] = col0[p + 2] + (target[2] - col0[p + 2]) * k;
    }
  };
  const touch = (it) => pos.addUpdateRange(it.start * 3, 5 * it.n * 3);

  function update(P, layers) {
    let moved = false;
    let coloured = false;
    for (const it of leaving) {
      const e = clamp01((P - it.order) / SINK);
      if (e !== it.shown) {
        it.shown = e;
        if (e >= 1) {
          setTop(it, HIDDEN_Y);
          setBase(it, HIDDEN_Y);
        } else {
          setBase(it, 0);
          setTop(it, it.h * (1 - smooth(e)));
        }
        touch(it);
        moved = true;
      }
      const mark = 0.86 * moves.markedShare(it.role, layers || {});
      if (mark !== it.marked && e < 1) {
        it.marked = mark;
        setColour(it, zone, mark);
        coloured = true;
      }
    }
    for (const it of tinted) {
      const e = clamp01((P - it.order) / SINK);
      if (e === it.shown) continue;
      it.shown = e;
      const k = smooth(e);
      setTop(it, it.h * (1 + 0.22 * (0.4 + 0.6 * it.degree) * k));
      setColour(it, it.tint, 0.92 * k);
      touch(it);
      moved = true;
      coloured = true;
    }
    if (moved) {
      pos.needsUpdate = true;
      if (sun) sun.shadow.needsUpdate = true; // the world study renders its shadow map only on demand
    }
    if (coloured) col.needsUpdate = true;
  }

  return { update, counts: { buildings: items.length, leaving: leaving.length, tinted: tinted.length } };
}
