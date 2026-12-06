import { skipToken, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FeatureCollection } from "@/twin/api";
import { api, ApiError } from "./client";
import type { Inventory, LayerInfo, ProjectAsset } from "./types";

export interface SaveCityStep {
  key: string;
  label: string;
  status: string;
  reason?: string | null;
  receipt_ids?: string[];
  outputs?: string[];
  missing_inputs?: string[];
  dataset_ids?: string[];
}

export interface LayerInspection extends LayerInfo {
  feature_count: number | null;
  usable_features: number | null;
  geometry_types: string[];
  extent: number[] | null;
  field_counts: Record<string, number>;
}

export interface BandStats {
  status: "measured" | "unknown" | "unavailable";
  valid_cells: number | null;
  no_data_cells: number | null;
  zero_cells: number | null;
}

export interface SaveCityReadiness {
  project_id: string;
  revision: number;
  boundary_ref?: string | null;
  can_start?: boolean;
  inventory: Inventory;
  steps: SaveCityStep[];
  layers?: Record<string, LayerInspection>;
  assets?: Record<string, Omit<ProjectAsset, "href"> & { band_stats: Record<string, BandStats> }>;
}

export interface SaveCityScene {
  id: string;
  title: string;
  caption: string;
  bbox: [west: number, south: number, east: number, north: number];
  features: FeatureCollection;
  receipt_ids: string[];
  on?: string[];
  mode?: "today" | "plan";
}

export interface SaveCityManifest {
  baseline_commit: string;
  proposal_commit: string;
  warnings?: string[];
  scenes: SaveCityScene[];
}

export interface DraftComparison {
  selected: string | null;
  decision: string;
  priorities: string[];
  candidates: Array<{
    id: string;
    label: string;
    status: "modeled" | "partial" | "rejected";
    reason: string | null;
    metrics: Record<string, number | null>;
    exposure_regressions: string[];
    receipt_ids: string[];
  }>;
}

export interface SaveCityRun {
  id: string;
  project_id: string;
  baseline_revision: number;
  status: "queued" | "running" | "completed" | "failed";
  steps: SaveCityStep[];
  manifest: SaveCityManifest | null;
  error: string | null;
  comparison?: DraftComparison | null;
  can_recompare?: boolean;
}

export const activeRun = (run: SaveCityRun | null | undefined) => run?.status === "queued" || run?.status === "running";

const readinessKey = (id: string, revision: number | null | undefined) => ["projects", id, "save-city", "readiness", revision];
const runKey = (id: string, runId?: string | null) => ["projects", id, "save-city", "run", runId ?? "latest"];

export function useSaveCityReadiness(id: string, revision: number | null | undefined) {
  return useQuery({
    queryKey: readinessKey(id, revision),
    queryFn: revision == null ? skipToken : ({ signal }) => api.getSaveCityReadiness(id, revision, signal),
  });
}

export function useSaveCityRun(id: string, enabled: boolean, runId?: string | null) {
  return useQuery({
    queryKey: runKey(id, runId),
    queryFn: async () => {
      try {
        return await api.getSaveCityRun(id, runId);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled,
    refetchInterval: (query) => activeRun(query.state.data) ? 1800 : false,
  });
}

export function useStartSaveCityRun(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () => api.startSaveCityRun(id),
    onMutate: () => client.cancelQueries({ queryKey: runKey(id) }),
    onSuccess: (run) => client.setQueryData(runKey(id), run),
  });
}
