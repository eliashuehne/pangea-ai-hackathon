import { ionToken } from "../scene/GoogleTiles";
import type { WorldInfo } from "./types";

/** Base worlds this build can show. Photoreal needs VITE_CESIUM_ION_TOKEN and is hidden without it. */
export const WORLDS: WorldInfo[] = [
  { kind: "generated", label: "Generated", title: "Buildings, roads and trees from the PangeAI exports" },
  ...(ionToken ? [{ kind: "photoreal" as const, label: "Photoreal", title: "Google Photorealistic 3D Tiles via Cesium ion" }] : []),
];
