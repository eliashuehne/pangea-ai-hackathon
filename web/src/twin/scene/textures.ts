import * as THREE from "three";
import type { Grid } from "../api";
import { MODEL, MODEL_COVER, MODEL_SURROUND } from "../look";

/** World-space extent (x0, zNorth, x1, zSouth) of a grid; row 0 of the texture is north. */
export function worldExtent(grid: Grid): [number, number, number, number] {
  const [x0, y0, x1, y1] = grid.extent;
  return [x0, -y1, x1, -y0];
}

/**
 * Metres over which ground and sea of the model look fade into the haze beyond a grid:
 * MODEL_SURROUND.fade times the mean side of the grid, and not past the end of the ground plate.
 */
export function hazeWidth(grid: Grid, plate = 90_000): number {
  const [x0, zN, x1, zS] = worldExtent(grid);
  const room = plate / 2 - Math.max(Math.abs(x0), Math.abs(x1), Math.abs(zN), Math.abs(zS));
  return Math.max(1000, Math.min(MODEL_SURROUND.fade * Math.sqrt((x1 - x0) * (zS - zN)), room));
}

/**
 * Display repair for seams in a grid. An export in several tiles can leave a row without values
 * between two tiles, and a row or column without values at the grid's edge (the 20 m grids of
 * Valencia: rows 0 and 806, column 0). Such a line showed as a stripe across the sea and the city.
 * A row or column that holds only zeros takes its cells from its neighbours: `pick` of the two
 * neighbours, or the one neighbour at an edge. Returns the grid's own values when nothing is empty.
 */
export function bridgeEmptyLines(grid: Grid, pick: (before: number, after: number) => number): Uint8Array {
  const { width: w, height: h, values } = grid;
  const emptyRow = (r: number, v: Uint8Array) => {
    for (let c = 0; c < w; c++) if (v[r * w + c]) return false;
    return true;
  };
  const emptyCol = (c: number, v: Uint8Array) => {
    for (let r = 0; r < h; r++) if (v[r * w + c]) return false;
    return true;
  };
  let out = values;
  const writable = () => (out === values ? (out = values.slice()) : out);
  for (let r = 0; r < h; r++) {
    if (!emptyRow(r, values)) continue;
    const before = r > 0 && !emptyRow(r - 1, values) ? r - 1 : -1;
    const after = r < h - 1 && !emptyRow(r + 1, values) ? r + 1 : -1;
    if (before < 0 && after < 0) continue;
    const o = writable();
    for (let c = 0; c < w; c++) {
      const a = before >= 0 ? values[before * w + c] : values[after * w + c];
      const b = after >= 0 ? values[after * w + c] : a;
      o[r * w + c] = pick(a, b);
    }
  }
  const rows = out;
  for (let c = 0; c < w; c++) {
    if (!emptyCol(c, rows)) continue;
    const before = c > 0 && !emptyCol(c - 1, rows) ? c - 1 : -1;
    const after = c < w - 1 && !emptyCol(c + 1, rows) ? c + 1 : -1;
    if (before < 0 && after < 0) continue;
    const o = writable();
    for (let r = 0; r < h; r++) {
      const a = before >= 0 ? rows[r * w + before] : rows[r * w + after];
      const b = after >= 0 ? rows[r * w + after] : a;
      o[r * w + c] = pick(a, b);
    }
  }
  return out;
}

/** One-channel texture of the raw bytes, linearly filtered. `values` replaces the grid's bytes (same size). */
export function byteTexture(grid: Grid, values: Uint8Array = grid.values): THREE.DataTexture {
  const tex = new THREE.DataTexture(values, grid.width, grid.height, THREE.RedFormat, THREE.UnsignedByteType);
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
  const { width, height } = grid;
  // A line without a class between two tiles takes the class of the line before it.
  const values = bridgeEmptyLines(grid, (before) => before);
  const rgba = new Uint8Array(width * height * 4);
  // The texture is read as sRGB. THREE.Color holds linear values, so writing them into the texture
  // darkens and saturates a colour once more; the photoreal colours were chosen by eye that way and
  // stay as they are. The model look writes the sRGB values of its palette, so a class shows the
  // colour the look names, and it finds the colour by the class name of the grid, so a grid with
  // another class list keeps its colours.
  const names = grid.encoding.classes ?? ["none"];
  const cols = MODEL
    ? names.map((name) => new THREE.Color(MODEL_COVER[name] ?? MODEL_COVER.none).convertLinearToSRGB())
    : COVER_COLORS.map((hex) => new THREE.Color(hex));
  // Index of the class "none" (no data): 0 in the grids of the API.
  const none = Math.max(0, names.indexOf("none"));
  const baseR = cols.map((c) => c.r * 255);
  const baseG = cols.map((c) => c.g * 255);
  const baseB = cols.map((c) => c.b * 255);
  for (let i = 0; i < values.length; i++) {
    const cls = values[i] < cols.length ? values[i] : none;
    // Fast integer hash instead of Math.sin across 1.4M+ cells.
    let h = Math.imul(i ^ 0x9e3779b9, 0x85ebca6b);
    h = Math.imul(h ^ (h >>> 13), 0xc2b2ae35);
    const unit = ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    const j = MODEL ? 0.985 + unit * 0.03 : 0.93 + unit * 0.12;
    const o = i * 4;
    rgba[o] = Math.min(255, baseR[cls] * j);
    rgba[o + 1] = Math.min(255, baseG[cls] * j);
    rgba[o + 2] = Math.min(255, baseB[cls] * j);
    // Model look: a cell without a class lets the surroundings show (scene/Ground.tsx).
    rgba[o + 3] = MODEL && cls === none ? 0 : 255;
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
