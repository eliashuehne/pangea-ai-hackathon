// City Health API: types mirror backend/twin_api/health/models.py and the
// ref models in backend/twin_api/history/api.py. Hooks follow the patterns in
// src/app/api/hooks.ts (TanStack Query, ApiError, Sonner toasts).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { ApiError } from "../../app/api/client";

export type PillarKey =
  | "life_safety"
  | "lifelines"
  | "energy_grid"
  | "climate_heat"
  | "livability_carbon";

export interface HealthMetric {
  key: string;
  label: string;
  unit: string;
  available: boolean;
  unavailable_reason: string | null;
  baseline: number | null;
  current: number | null;
  delta: number | null;
  delta_pct: number | null;
  score: number | null;
  better: "higher" | "lower" | "equal" | "context";
  receipt_ids: string[];
  assumption_keys: string[];
  note: string | null;
}

export interface HealthPillar {
  key: PillarKey;
  label: string;
  weight: number;
  score: number | null;
  baseline_score: number | null;
  delta: number | null;
  data_coverage: number;
  summary: string;
  metrics: HealthMetric[];
}

export interface HealthLock {
  key: string;
  label: string;
  ok: boolean;
  value: number | null;
  limit: number | null;
  detail: string;
}

export interface HeadlineImpact {
  people_saved: number;
  people_saved_pct: number;
  exposed_baseline: number;
  exposed_current: number;
  buildings_protected: number;
  buildings_exposed_baseline: number;
  buildings_exposed_current: number;
  roads_connected_pct: number | null;
  clean_energy_ratio: number | null;
  green_delta_ha: number | null;
  mean_move_m: number;
  unplaced_residents: number;
}

export interface CityHealthEvaluation {
  project_id: string;
  ref: string;
  commit_hash: string | null;
  compare_to_ref: string;
  compare_to_commit: string | null;
  overall_score: number;
  baseline_overall_score: number | null;
  compliant_score: number;
  weighted_mean_score: number;
  bottleneck_pillar: string | null;
  bottleneck_score: number | null;
  locks_passed: boolean;
  locks: HealthLock[];
  headline_impact: HeadlineImpact;
  pillars: HealthPillar[];
  data_coverage: number;
  receipt_ids: string[];
  assumption_keys: string[];
  recipe: string;
  cached: boolean;
  evaluated_at: string;
}

export interface HealthRef {
  name: string;
  kind: "branch" | "tag";
  title: string | null;
  commit: string;
}

export interface RefList {
  refs: HealthRef[];
}

export interface AutoUtopiaResponse {
  project_id: string;
  branch: string;
  commit_hash: string;
  stats: Record<string, unknown>;
  evaluation: CityHealthEvaluation;
}

const enc = encodeURIComponent;

// Same response handling as app/api/client.ts: {detail} becomes the ApiError message.
function detailText(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const entry = item as { msg?: string; loc?: unknown[] };
        const field = entry.loc?.slice(1).join(".");
        return field ? `${field}: ${entry.msg}` : entry.msg;
      })
      .join("; ");
  }
  return `The API returned HTTP ${status}`;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new ApiError(response.status, detailText(body, response.status));
  }
  return body as T;
}

export const healthKeys = {
  refs: (id: string) => ["projects", id, "health", "refs"] as const,
  evaluations: (id: string) => ["projects", id, "health", "evaluation"] as const,
  evaluation: (id: string, ref: string, compareTo: string) =>
    ["projects", id, "health", "evaluation", ref, compareTo] as const,
};

export function useHealthRefs(project: string, enabled = true) {
  return useQuery({
    queryKey: healthKeys.refs(project),
    queryFn: () => request<RefList>(`/projects/${enc(project)}/health/refs`),
    enabled,
  });
}

// Evaluations are immutable per commit tree, so they never go stale.
export function useHealthEvaluation(project: string, ref: string, compareTo = "baseline") {
  return useQuery({
    queryKey: healthKeys.evaluation(project, ref, compareTo),
    queryFn: () =>
      request<CityHealthEvaluation>(
        `/projects/${enc(project)}/evaluations?ref=${enc(ref)}&compare_to=${enc(compareTo)}`,
      ),
    staleTime: Infinity,
    enabled: ref.length > 0,
  });
}

export function useAutoUtopia(project: string, onCommitted?: (branch: string) => void) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (sourceRef: string) =>
      request<AutoUtopiaResponse>(`/projects/${enc(project)}/proposals/auto`, {
        method: "POST",
        body: JSON.stringify({ source_ref: sourceRef, target_branch: "proposals/auto-utopia" }),
      }),
    onSuccess: (data) => {
      client.setQueryData(
        healthKeys.evaluation(project, data.branch, "baseline"),
        data.evaluation,
      );
      void client.invalidateQueries({ queryKey: healthKeys.refs(project) });
      void client.invalidateQueries({ queryKey: healthKeys.evaluations(project) });
      const saved = data.evaluation.headline_impact.people_saved;
      toast.success(
        `Utopia proposal on ${data.branch}: ${saved.toLocaleString("en-US")} residents moved out of hazard zones.`,
      );
      onCommitted?.(data.branch);
    },
    onError: (error) => {
      toast.error(
        error instanceof ApiError ? error.message : "Could not generate the utopia proposal",
      );
    },
  });
}

export function useCreateRef(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; start: string }) =>
      request<unknown>(`/projects/${enc(project)}/refs`, {
        method: "POST",
        body: JSON.stringify({
          name: body.name,
          kind: "branch",
          start: body.start,
          author: { kind: "human", name: "planner" },
        }),
      }),
    onSuccess: (_data, body) => {
      void client.invalidateQueries({ queryKey: healthKeys.refs(project) });
      toast.success(`Branch ${body.name} created.`);
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not create the branch");
    },
  });
}
