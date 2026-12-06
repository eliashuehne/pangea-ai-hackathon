// Every layer, number and receipt comes from the API (/api/v1/...).

export interface CityMeta {
  project: string;
  boundary_ref: string;
  frame: {
    origin: { lon: number; lat: number; m_per_deg_lon: number; m_per_deg_lat: number };
  };
  extent: [number, number, number, number];
  parts: Record<string, { count: number; receipt_ids: string[] }>;
}

export interface CityBuildings {
  receipt_ids: string[];
  count: number;
  floor_height_m: number;
  buildings: number[][];
}

export interface RoadClass {
  name: string;
  width_m: number;
  drivable: boolean;
  walkable: boolean;
}

export interface CityRoads {
  receipt_ids: string[];
  classes: RoadClass[];
  roads: number[][];
  waterways: number[][];
}

export interface CityTrees {
  receipt_ids: string[];
  count: number;
  trees: number[][];
}

export interface GridJson {
  key: string;
  width: number;
  height: number;
  extent: [number, number, number, number];
  unit: string;
  encoding: { scale?: number; offset?: number; classes?: string[] };
  receipt_ids: string[];
  note: string;
  data: string;
}

export interface Grid extends Omit<GridJson, "data"> {
  values: Uint8Array;
}

export interface CityOrtho {
  attribution: string;
  licence: string;
  images: { file: string; bounds_lonlat: [number, number, number, number]; width: number; height: number; m_per_px: number }[];
}

export interface NumberEntry {
  id: string;
  value: number | string | null;
  unit: string;
  text: string;
  verified: boolean;
  call_id: string | null;
}

export interface Feature {
  type: "Feature";
  properties: Record<string, unknown>;
  geometry: { type: string; coordinates: unknown };
}

export interface FeatureCollection {
  type: "FeatureCollection";
  features: Feature[];
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { headers: { Accept: "application/json" }, signal });
  if (!response.ok) throw new Error(`${path} returned HTTP ${response.status}`);
  return (await response.json()) as T;
}

export function twinDataPath(project: string): string {
  const path = `/api/v1/projects/${encodeURIComponent(project)}`;
  const revision = typeof window === "undefined" ? null :
    new URLSearchParams(window.location.search).get("save_city_baseline");
  return revision && /^[1-9]\d*$/.test(revision) ? `${path}/save-city/baseline/${revision}` : path;
}

const base = twinDataPath;

export const getCityMeta = (p: string, s?: AbortSignal) => getJson<CityMeta>(`${base(p)}/city/meta`, s);
export const getBuildings = (p: string, s?: AbortSignal) =>
  getJson<CityBuildings>(`${base(p)}/city/buildings`, s);
export const getRoads = (p: string, s?: AbortSignal) => getJson<CityRoads>(`${base(p)}/city/roads`, s);
export const getTrees = (p: string, s?: AbortSignal) => getJson<CityTrees>(`${base(p)}/city/trees`, s);

export const getOrtho = (p: string, s?: AbortSignal) => getJson<CityOrtho>(`${base(p)}/city/ortho`, s);
export const orthoUrl = (p: string, file: string) => `${base(p)}/city/ortho/${encodeURIComponent(file)}`;

export async function getGrids(project: string, signal?: AbortSignal): Promise<Record<string, Grid>> {
  const { grids } = await getJson<{ grids: GridJson[] }>(`${base(project)}/city/grids`, signal);
  const out: Record<string, Grid> = {};
  for (const { data, ...grid } of grids) {
    const bin = atob(data);
    const values = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) values[i] = bin.charCodeAt(i);
    out[grid.key] = { ...grid, values };
  }
  return out;
}

export async function getNumbers(project: string, signal?: AbortSignal): Promise<NumberEntry[]> {
  const { numbers } = await getJson<{ numbers: NumberEntry[] }>(
    `${base(project)}/numbers?verified_only=true`,
    signal,
  );
  return numbers;
}

export const getLayer = (project: string, key: string, signal?: AbortSignal, proposal?: string | null) => {
  const override = proposal ?? (typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("proposal"));
  const query = override && key.startsWith("plan.") ? `?proposal=${encodeURIComponent(override)}` : "";
  return getJson<FeatureCollection>(`${base(project)}/layers/${encodeURIComponent(key)}${query}`, signal);
};
