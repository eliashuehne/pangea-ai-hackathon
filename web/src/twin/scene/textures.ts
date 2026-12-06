import * as THREE from "three";
import type { Grid } from "../api";
import { MODEL, MODEL_COVER } from "../look";

/** World-space extent (x0, zNorth, x1, zSouth) of a grid; row 0 of the texture is north. */
export function worldExtent(grid: Grid): [number, number, number, number] {
  const [x0, y0, x1, y1] = grid.extent;
  return [x0, -y1, x1, -y0];
}

/** One-channel texture of the raw bytes, linearly filtered. */
export function byteTexture(grid: Grid): THREE.DataTexture {
  const tex = new THREE.DataTexture(grid.values, grid.width, grid.height, THREE.RedFormat, THREE.UnsignedByteType);
  tex.magFilter = THREE.LinearFilter;
  tex.minFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

// Ground colours per land cover class (index 0 = no data).
const COVER_COLORS = [
  0xc9c1ae, // none
  0x4a6436, // tree cover
  0x7b8551, // shrubland
  0x8e9b5a, // grassland
  0x8f9a55, // cropland (huerta)
  0xb3ab9e, // built-up
  0xcdbf9f, // bare / beach
  0x3f6670, // water
  0x667f5e, // wetland
];

/** Colour texture of the dominant land cover class, with a little per-cell variation. */
export function coverTexture(grid: Grid): THREE.DataTexture {
  const { width, height, values } = grid;
  const rgba = new Uint8Array(width * height * 4);
  const cols = (MODEL ? MODEL_COVER : COVER_COLORS).map((hex) => new THREE.Color(hex));
  const baseR = cols.map((c) => c.r * 255);
  const baseG = cols.map((c) => c.g * 255);
  const baseB = cols.map((c) => c.b * 255);
  for (let i = 0; i < values.length; i++) {
    const cls = values[i] < cols.length ? values[i] : 0;
    // Fast integer hash instead of Math.sin across 1.4M+ cells.
    let h = Math.imul(i ^ 0x9e3779b9, 0x85ebca6b);
    h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
    const unit = ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    const j = MODEL ? 0.985 + unit * 0.03 : 0.93 + unit * 0.12;
    const o = i * 4;
    rgba[o] = Math.min(255, baseR[cls] * j);
    rgba[o + 1] = Math.min(255, baseG[cls] * j);
    rgba[o + 2] = Math.min(255, baseB[cls] * j);
    rgba[o + 3] = 255;
  }
  const tex = new THREE.DataTexture(rgba, width, height, THREE.RGBAFormat);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.magFilter = THREE.LinearFilter;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.generateMipmaps = true;
  tex.anisotropy = 8;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.needsUpdate = true;
  return tex;
}
