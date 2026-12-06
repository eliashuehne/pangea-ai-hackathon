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
  const palette = MODEL ? MODEL_COVER : COVER_COLORS;
  // Store raw sRGB bytes directly; tex.colorSpace = THREE.SRGBColorSpace handles linear conversion on upload.
  const baseR = palette.map((hex) => (hex >> 16) & 255);
  const baseG = palette.map((hex) => (hex >> 8) & 255);
  const baseB = palette.map((hex) => hex & 255);
  for (let i = 0; i < values.length; i++) {
    const cls = values[i] < palette.length ? values[i] : 0;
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

/** Decoded value of one grid byte: byte x scale + offset. */
export function gridValue(grid: Grid, byte: number): number {
  return byte * (grid.encoding.scale ?? 1) + (grid.encoding.offset ?? 0);
}

/**
 * Bilinear lookup of a grid's decoded value at a world position (X, Z); clamps at the edges.
 * Cells holding the `noData` byte are left out of the blend (the elevation grid has no value
 * outside the city boundary).
 */
export function gridSampler(grid: Grid, noData?: number): (x: number, z: number) => number {
  const [x0, z0, x1, z1] = worldExtent(grid);
  const { width: w, height: h, values } = grid;
  return (x, z) => {
    const fc = THREE.MathUtils.clamp(((x - x0) / (x1 - x0)) * w - 0.5, 0, w - 1);
    const fr = THREE.MathUtils.clamp(((z - z0) / (z1 - z0)) * h - 0.5, 0, h - 1);
    const c = Math.min(Math.floor(fc), w - 2), r = Math.min(Math.floor(fr), h - 2);
    const tc = fc - c, tr = fr - r;
    let sum = 0, weight = 0;
    for (const [rr, cc, k] of [[r, c, (1 - tc) * (1 - tr)], [r, c + 1, tc * (1 - tr)], [r + 1, c, (1 - tc) * tr], [r + 1, c + 1, tc * tr]]) {
      const b = values[rr * w + cc];
      if (b === noData) continue;
      sum += b * k;
      weight += k;
    }
    return gridValue(grid, weight > 0 ? sum / weight : noData ?? 0);
  };
}
