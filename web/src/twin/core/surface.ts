// Where the surface of the twin mounts. The surface (one bar, one statement) is the file
// web/src/twin/surface/mount.tsx: its default export is a component that takes SurfaceMountProps.
// When that file exists, Twin.tsx renders it over the canvas and its own panels give way.
// Mode, switches, playback and the selection the surface reads from the store (core/store.ts); the props
// carry what only the scene knows.

import type { RegisterNumber } from "./numbers";
import type { ViewPreferences } from "../viewPreferences";

export interface SurfaceMountProps {
  project: string;
  cityName: string;
  /** Time of day and city model (generated or photoreal), with the scene's setter. */
  view: ViewPreferences;
  changeView(next: ViewPreferences): void;
  groundMode: "map" | "photo";
  setGroundMode(mode: "map" | "photo"): void;
  /** The world that shows: with overlays on, the scene can fall back from the 3D tiles to the generated city. */
  activeKind: "generated" | "photoreal";
  photoGround: boolean;
  photorealAvailable: boolean;
  /** Parts that are still loading, and an error text if loading failed. */
  loading: string[];
  error?: string;
  /** The verified numbers of the project as GET /numbers returns them. */
  numbers?: RegisterNumber[];
  /** The keys of the grids the project has (GET /city/grids), undefined while they load. */
  grids?: string[];
}

const found = import.meta.glob<{ default?: React.ComponentType<SurfaceMountProps> }>("../surface/mount.{ts,tsx}", { eager: true });

/** The surface component, or null while web/src/twin/surface/mount.tsx does not exist. */
export const SurfaceMount: React.ComponentType<SurfaceMountProps> | null = Object.values(found)[0]?.default ?? null;
