import type { Grid } from "../api";

/**
 * The base world is the city the overlays stand on. Every provider fills the
 * same slot behind one interface; hazards, the proposal, cars and people,
 * lights and the panels do not know which one runs.
 *
 * - generated: buildings, roads, trees, ground and sea built from the PangeAI
 *   exports and served by our API. Flat ground at y = 0, lit by the scene sun.
 * - photoreal: Google Photorealistic 3D Tiles streamed at runtime through a
 *   Cesium ion token. One textured mesh with real terrain and baked daylight.
 */
export type WorldKind = "generated" | "photoreal";

export interface WorldInfo {
  kind: WorldKind;
  label: string;
  title: string;
}

/** What overlays may ask of the running base world. */
export interface World {
  kind: WorldKind;
  /** True when the ground has real heights (overlays must sit on surfaceY). */
  terrain: boolean;
  /**
   * Height of the ground in the scene at world (x, z); 0 on flat ground. On the photoreal tiles
   * this is the height above sea level minus the fall of the globe away from the tiles' anchor
   * (2.5 m at the old town of Valencia), see tilesSurface in scene/terrain.
   */
  surfaceY: (x: number, z: number) => number;
}

export const FLAT_WORLD: World = { kind: "generated", terrain: false, surfaceY: () => 0 };

/** Bilinear ground height from an elevation grid (bytes x scale + offset, rows north to south). */
export function elevationSampler(grid: Grid | undefined): ((x: number, z: number) => number) | null {
  if (!grid) return null;
  const [x0, y0, x1, y1] = grid.extent;
  const zN = -y1;
  const zS = -y0;
  const scale = grid.encoding.scale ?? 1;
  const offset = (grid.encoding as { offset?: number }).offset ?? 0;
  const { width: w, height: h, values } = grid;
  const at = (c: number, r: number) => values[Math.min(h - 1, Math.max(0, r)) * w + Math.min(w - 1, Math.max(0, c))] * scale + offset;
  return (x, z) => {
    const fx = ((x - x0) / (x1 - x0)) * w - 0.5;
    const fy = ((z - zN) / (zS - zN)) * h - 0.5;
    const c = Math.floor(fx);
    const r = Math.floor(fy);
    const tx = fx - c;
    const ty = fy - r;
    const top = at(c, r) * (1 - tx) + at(c + 1, r) * tx;
    const bottom = at(c, r + 1) * (1 - tx) + at(c + 1, r + 1) * tx;
    return Math.max(0, top * (1 - ty) + bottom * ty);
  };
}
