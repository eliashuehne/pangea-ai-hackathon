// Masks for the zone material (zoneMaterial.ts): a smoothed 0..1 field per zone as a one-channel byte
// texture, linearly filtered, row 0 in the north like the API grids (scene/textures.ts). The shape of a zone
// is where the field is at or above OUTLINE_LEVEL (code.ts), so the edge is smooth and single cells drop out.
import * as THREE from "three";
import type { Grid } from "../api";

/** Binomial blur (1 2 1) of a field, `passes` times in x and y. */
function blur(src: Float32Array, w: number, h: number, passes: number): Float32Array {
  const a = Float32Array.from(src);
  const b = new Float32Array(w * h);
  for (let p = 0; p < passes; p++) {
    for (let y = 0; y < h; y++)
      for (let x = 0; x < w; x++) {
        const i = y * w + x;
        b[i] = ((x > 0 ? a[i - 1] : a[i]) + 2 * a[i] + (x < w - 1 ? a[i + 1] : a[i])) / 4;
      }
    for (let y = 0; y < h; y++)
      for (let x = 0; x < w; x++) {
        const i = y * w + x;
        a[i] = ((y > 0 ? b[i - w] : b[i]) + 2 * b[i] + (y < h - 1 ? b[i + w] : b[i])) / 4;
      }
  }
  return a;
}

function byteTexture(values: Uint8Array, w: number, h: number): THREE.DataTexture {
  const tex = new THREE.DataTexture(values, w, h, THREE.RedFormat, THREE.UnsignedByteType);
  tex.magFilter = THREE.LinearFilter;
  tex.minFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

/**
 * The zone of an API grid: cells above `threshold` (in the grid's bytes; 0 = any share or depth), blurred
 * `passes` times. For a flood depth grid this is the flooded area; the depth itself goes to the material as
 * the grid's own byte texture.
 */
export function zoneMask(grid: Grid, { threshold = 0, passes = 1 }: { threshold?: number; passes?: number } = {}): THREE.DataTexture {
  const { width: w, height: h, values } = grid;
  const f = new Float32Array(w * h);
  for (let i = 0; i < f.length; i++) f[i] = values[i] > threshold ? 1 : 0;
  const s = blur(f, w, h, passes);
  const out = new Uint8Array(w * h);
  for (let i = 0; i < out.length; i++) out[i] = Math.round(Math.min(1, s[i]) * 255);
  return byteTexture(out, w, h);
}

/**
 * The zone of polygons (the city for heat, the freed land of the plan): rings in world metres (x east,
 * y north), drawn into a field of `cell` metres over `extent` = [x0, y0, x1, y1] and blurred once. Returns
 * the texture and its extent for worldExtent-style use: [x0, zNorth, x1, zSouth] = [x0, -y1, x1, -y0].
 */
export function polygonMask(polygons: [number, number][][][], extent: [number, number, number, number], cell = 25): { mask: THREE.DataTexture; extent: [number, number, number, number] } {
  const [x0, y0, x1, y1] = extent;
  const w = Math.max(2, Math.ceil((x1 - x0) / cell));
  const h = Math.max(2, Math.ceil((y1 - y0) / cell));
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const g = canvas.getContext("2d")!;
  g.fillStyle = "#fff";
  g.beginPath();
  for (const rings of polygons)
    for (const ring of rings)
      ring.forEach(([x, y], i) => {
        const px = ((x - x0) / (x1 - x0)) * w;
        const py = ((y1 - y) / (y1 - y0)) * h; // row 0 in the north
        if (i === 0) g.moveTo(px, py);
        else g.lineTo(px, py);
      });
  g.fill("evenodd");
  const rgba = g.getImageData(0, 0, w, h).data;
  const f = new Float32Array(w * h);
  for (let i = 0; i < f.length; i++) f[i] = rgba[i * 4] / 255;
  const s = blur(f, w, h, 1);
  const out = new Uint8Array(w * h);
  for (let i = 0; i < out.length; i++) out[i] = Math.round(Math.min(1, s[i]) * 255);
  return { mask: byteTexture(out, w, h), extent: [x0, -y1, x1, -y0] };
}
