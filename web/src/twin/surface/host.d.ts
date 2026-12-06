import type { LoggedCall, RegistryNumber, SurfaceHost } from "./index.js";

/** A receipt as GET /api/v1/projects/{id}/receipts lists it (web/src/app/api/types.ts). */
export interface SceneReceipt {
  call_id: string;
  tool: string;
  args: Record<string, unknown>;
  data_version: string | null;
  summary: string | null;
  ts_utc: string | null;
}

/** The state that Twin.tsx holds, as the surface reads it. */
export interface SceneState {
  scenario: "today" | "proposal";
  hazards: Record<"flood_river" | "flood_coast" | "wildfire", boolean>;
  view: { time: "day" | "golden" | "night"; model: "generated" | "photoreal" };
  groundMode: "map" | "photo";
  /** The world that shows: with overlays on, the scene can fall back from the 3D tiles to the generated city. */
  activeKind: "generated" | "photoreal";
  /** True when the aerial photo is the ground that shows. */
  photoGround: boolean;
  /** True when the 3D tiles can be chosen (a Cesium ion token is set). */
  photorealAvailable: boolean;
  loading: string[];
  error?: string;
}

export interface Scene {
  project: string;
  cityName: string;
  get(): SceneState;
  setScenario(scenario: "today" | "proposal"): void;
  setHazards(update: (current: SceneState["hazards"]) => SceneState["hazards"]): void;
  changeView(view: SceneState["view"]): void;
  setGroundMode(mode: "map" | "photo"): void;
  numbers(): RegistryNumber[] | undefined;
  receipts(): Promise<SceneReceipt[]>;
}

export function sceneHost(scene: Scene): SurfaceHost & { receipt(callId: string): Promise<LoggedCall | null> };
