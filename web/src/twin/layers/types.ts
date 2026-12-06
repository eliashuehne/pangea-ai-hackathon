// What a layer of the twin is. A layer is a folder web/src/twin/layers/<id>/ whose index.tsx (or index.ts)
// default-exports a LayerDef. The scene finds it by itself (registry.ts): no other file changes.

import type * as THREE from "three";
import type { CityMeta, Grid } from "../api";
import type { MeshArrays } from "../geometry.worker";
import type { Numbers } from "../core/numbers";
import type { Control } from "../core/store";
import type { TimeOfDay } from "../scene/Atmosphere";

/** What the scene hands to every layer. Mode, switches and playback values come from the store (core/store.ts). */
export interface LayerContext {
  project: string;
  meta: CityMeta;
  /** The grids of GET /city/grids, by key. A layer checks that the grid it needs is there. */
  grids?: Partial<Record<string, Grid>>;
  /** The number register of the project with the rule for backed numbers. */
  numbers: Numbers;
  /** The point the camera looks at, in scene coordinates. For level of detail. */
  target: React.RefObject<THREE.Vector3>;
  revision?: number | null;
  previewPose?: { pos: THREE.Vector3; target: THREE.Vector3 } | null;
  time: TimeOfDay;
  /** True while the city generated from the exports shows; false on the photoreal tiles. */
  generated: boolean;
  /** The building tiles of the generated city, once loaded and while it shows; undefined on the photoreal tiles. */
  buildings?: MeshArrays[];
}

export interface LayerDef {
  id: string;
  /** Draw order among the layers, lower first (default 100). */
  order?: number;
  /** The switches of the layer, registered in the store when the app loads. */
  controls?: Control[];
  /** Drawn inside the canvas, after the base world. */
  Scene?: React.ComponentType<LayerContext>;
  /** Drawn over the canvas as HTML. Rare: cards, captions and switches belong to the surface. */
  Overlay?: React.ComponentType<LayerContext>;
}
