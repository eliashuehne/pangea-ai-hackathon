// Impact model API: /api/v1/projects/{id}/impact/... (design: docs/impact-model.md, section 7).
// Types follow contracts/examples/impact-*.json. The browser reads them from the API only.

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import type { Grid, GridJson } from "../api";

export type Ring = [number, number][];

/** GeoJSON geometry in longitude and latitude. Objects of the plan may be multipolygons. */
export type Geom =
  | { type: "Polygon"; coordinates: Ring[] }
  | { type: "MultiPolygon"; coordinates: Ring[][] };

export interface ObjectType {
  key: string;
  label: string;
  size_unit: string;
  default_size: number;
  min_size: number;
  allowed_in_zone: boolean;
  /** Footprint in hectares per unit of size (proposed field; the UI falls back to its own table). */
  ha_per_unit?: number | null;
}

export interface Group {
  key: string;
  label: string;
  weighted: boolean;
  default_weight: number | null;
}

export interface KpiLock {
  key: string;
  max?: number;
  min?: number;
  equals?: number;
}

export interface Calibration {
  module: string;
  module_value: number | null;
  model_value: number | null;
  note: string;
}

export type Better = "lower" | "higher" | "equal" | "none";

export interface KpiDef {
  key: string;
  group: string;
  label: string;
  unit: string;
  better: Better;
  phase: number;
  lock: KpiLock | null;
  receipt_ids: string[];
  assumption_keys: string[];
  available: boolean;
  unavailable_reason?: string;
  calibration?: Calibration;
  /** Reference that turns a change into score units; null when the parameter is not scored. */
  scale?: number | null;
  /** False for parameters that are shown but do not count in the score (safety, locks). */
  scored?: boolean;
  /** How the parameter is counted, in one or two sentences. */
  definition?: string;
}

export interface LockDef {
  key: string;
  label: string;
  rule: string;
}

export interface Assumption {
  key: string;
  value: number | null;
  unit: string;
  sentence: string;
  source: string;
  url: string | null;
  accessed: string | null;
}

export interface ImpactGridInfo {
  cell_m: number;
  cells: number;
  receipt_ids: string[];
  // Proposed frame of the 100 m cells (lon/lat grid of the engine's CityState).
  west?: number;
  north?: number;
  px_deg?: number;
  px_deg_lon?: number;
  px_deg_lat?: number;
  width?: number;
  height?: number;
  /** Area of one cell in ha (cells are square in degrees, so not exactly 1 ha). */
  cell_ha?: number;
}

export interface ImpactModel {
  illustrative?: boolean;
  project_id: string;
  baseline: { key: string; label: string; reference: string };
  grid: ImpactGridInfo;
  object_types: ObjectType[];
  action_kinds: string[];
  uses: string[];
  groups: Group[];
  kpis: KpiDef[];
  locks: LockDef[];
  assumptions: Assumption[];
}

export interface ImpactObject {
  id: string;
  type: string;
  label: string;
  size: number;
  size_unit: string;
  movable: boolean;
  source: string;
  geometry: Geom;
}

export interface ImpactObjects {
  illustrative?: boolean;
  project_id: string;
  objects: ImpactObject[];
}

export type ActionKind = "place" | "move" | "convert" | "remove";

export interface Action {
  id: string;
  kind: ActionKind;
  object_type: string;
  object_id: string | null;
  from: Geom | null;
  to: Geom | null;
  fill_origin: string | null;
  size: number | null;
  /** Target use of a convert action. */
  use?: string;
}

export type Weights = Record<string, number>;

export interface EvaluateRequest {
  baseline: string;
  actions: Action[];
  weights: Weights;
  include_cells: boolean;
}

export type Effect = "better" | "worse" | "same" | "unavailable";

export interface KpiResult {
  key: string;
  today: number | null;
  plan: number | null;
  scenario: number | null;
  delta: number | null;
  delta_pct: number | null;
  effect: Effect;
  lock_ok: boolean;
}

export interface LockResult {
  key: string;
  ok: boolean;
  value: number | null;
  limit: number | null;
  detail: string;
}

export interface Score {
  total: number | null;
  by_group: Record<string, number | null>;
  weights: Weights;
}

export interface Flow {
  from: [number, number];
  to: [number, number];
  residents: number;
}

export interface Relocations {
  residents: number;
  mean_distance_m: number | null;
  max_distance_m: number | null;
  flows: Flow[];
}

export interface ChangedCell {
  type: "Feature";
  geometry: Geom;
  properties: {
    x: number;
    y: number;
    use_before: string;
    use_after: string;
    residents_before: number;
    residents_after: number;
    green_share_before: number;
    green_share_after: number;
  };
}

export interface Evaluation {
  illustrative?: boolean;
  project_id: string;
  baseline: string;
  kpis: KpiResult[];
  locks: LockResult[];
  score: Score;
  relocations: Relocations;
  changed_cells: { type: "FeatureCollection"; features: ChangedCell[] } | null;
  explanations: string[];
  receipt_ids: string[];
  assumption_keys: string[];
  elapsed_ms: number;
}

export interface OptimizeRequest {
  baseline: string;
  object_type: string;
  size: number;
  move_object_id: string | null;
  weights: Weights;
  top_k: number;
  min_separation_m: number;
  exclude: Geom | null;
}

export interface Candidate {
  rank: number;
  score: number;
  locks_ok: boolean;
  geometry: Geom;
  verified: boolean;
  receipt: string | null;
  kpi_deltas: { key: string; delta: number }[];
}

/** Suitability grid: city-grids encoding; bytes 1 to 255 map linearly from score_min to score_max, 0 is not allowed. */
export interface SuitabilityJson extends Omit<GridJson, "encoding"> {
  encoding: { scale?: number; score_min?: number; score_max?: number };
}

export interface Optimization {
  illustrative?: boolean;
  project_id: string;
  object_type: string;
  size: number;
  weights: Weights;
  suitability: SuitabilityJson;
  candidates: Candidate[];
  method: { name: string; anchors_evaluated: number; elapsed_ms: number };
  receipt_ids: string[];
  /** Plain-language notes on the search, e.g. the lattice step or why no candidate exists. */
  notes?: string[];
}

export class ImpactApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ImpactApiError";
    this.status = status;
  }
}

const base = (project: string) => `/api/v1/projects/${encodeURIComponent(project)}/impact`;

async function call<T>(path: string, signal: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: { Accept: "application/json", ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = (payload as { detail?: unknown } | null)?.detail;
    const text = typeof detail === "string" ? detail : `${path.replace(/^.*\/impact\//, "impact/")} returned HTTP ${response.status}`;
    throw new ImpactApiError(response.status, text);
  }
  return payload as T;
}

/** Decodes a grid in the city-grids encoding (base64 bytes, row 0 north). */
export function decodeGrid({ data, ...grid }: GridJson): Grid {
  const bin = atob(data);
  const values = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) values[i] = bin.charCodeAt(i);
  return { ...grid, values };
}

const keys = {
  model: (p: string) => ["impact", p, "model"] as const,
  objects: (p: string) => ["impact", p, "objects"] as const,
  evaluate: (p: string, body: EvaluateRequest | null) => ["impact", p, "evaluate", body] as const,
  optimize: (p: string, body: OptimizeRequest | null) => ["impact", p, "optimize", body] as const,
};

// A 4xx answer does not change on retry; one retry for server errors.
const retry = (count: number, error: Error) => !(error instanceof ImpactApiError && error.status < 500) && count < 1;

export function useImpactModel(project: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.model(project),
    queryFn: ({ signal }) => call<ImpactModel>(`${base(project)}/model`, signal),
    enabled,
    staleTime: Infinity,
    retry,
  });
}

export function useImpactObjects(project: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.objects(project),
    queryFn: ({ signal }) => call<ImpactObjects>(`${base(project)}/objects`, signal),
    enabled,
    staleTime: Infinity,
    retry,
  });
}

/**
 * Evaluates a scenario. The caller passes an already debounced body; a new body
 * leaves the old query without observers, and TanStack aborts its request.
 * The last answer stays on screen while the next one loads.
 */
export function useEvaluation(project: string, body: EvaluateRequest | null) {
  return useQuery({
    queryKey: keys.evaluate(project, body),
    queryFn: ({ signal }) => call<Evaluation>(`${base(project)}/evaluate`, signal, body),
    enabled: body !== null,
    staleTime: Infinity,
    gcTime: 60_000,
    placeholderData: keepPreviousData,
    retry,
  });
}

/** Runs the optimizer for one request; the suitability grid comes back decoded. */
export function useOptimization(project: string, body: OptimizeRequest | null) {
  return useQuery({
    queryKey: keys.optimize(project, body),
    queryFn: async ({ signal }) => {
      const result = await call<Optimization>(`${base(project)}/optimize`, signal, body);
      return { ...result, grid: decodeGrid(result.suitability as GridJson) };
    },
    enabled: body !== null,
    staleTime: Infinity,
    retry,
  });
}
