import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { toast } from "sonner";
import { ApiError } from "./client";
import { keys } from "./hooks";
import type { ProjectDetail } from "./types";

export type ProposalKind = "quick" | "smart" | "v0e" | "save_city" | "auto" | "manual";
export type PlannerMode = "quick" | "smart";
export type PlannerRunStatus = "queued" | "running" | "completed" | "failed";

export interface ProposalAuthor {
  kind: string;
  name: string;
}

export interface ScorecardMetrics {
  residents_exposed_before: number;
  residents_exposed_after: number;
  residents_moved: number;
  unplaced_residents: number;
  mean_move_m: number | null;
  max_move_m: number | null;
  road_connected_pct: number | null;
  park_access_pct: number | null;
  shelter_access_pct: number | null;
  transit_access_pct: number | null;
  heat_unshaded_residents: number | null;
  green_delta_ha: number;
  clean_power_mwp: number;
  flood_storage_m3: number;
}

export interface Scorecard {
  proposal_ref: string;
  commit_hash: string;
  baseline_commit: string;
  overall_score: number;
  compliant: boolean;
  weights: Record<string, number>;
  metrics: ScorecardMetrics;
  receipt_ids: string[];
  limitations: string[];
  evaluated_at: string;
}

export interface ProposalSummary {
  ref: string;
  commit: string;
  title: string | null;
  message: string;
  kind: ProposalKind;
  author: ProposalAuthor;
  created_at: string;
  selected: boolean;
  strategy_name?: string | null;
  explanation?: string | null;
  scorecard: Scorecard | null;
}

export interface ProposalList {
  selected_proposal: string | null;
  proposals: ProposalSummary[];
}

export interface PlannerRun {
  id: string;
  project_id: string;
  mode: PlannerMode;
  status: PlannerRunStatus;
  step_index: number;
  steps_total: number;
  step_label: string | null;
  proposals: string[];
  summary: string | null;
  error: string | null;
  raw?: { background?: boolean } | null;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface ChatMapAction {
  type: "show_hazard";
  layer: "river" | "coast" | "fire" | "landslide" | "liquefaction";
}

export interface ChatResponse {
  reply: string;
  tools_used: string[];
  receipt_ids: string[];
  mode: "llm" | "deterministic";
  map_actions?: ChatMapAction[];
}

const enc = encodeURIComponent;

// Mirrors request() in ./client (not exported there): maps FastAPI {detail} onto ApiError.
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

export const plannerApi = {
  listProposals: (id: string) =>
    request<ProposalList>(`/projects/${enc(id)}/planner/proposals`),
  evaluateProposal: (id: string, body: { ref: string; force?: boolean }) =>
    request<Scorecard>(`/projects/${enc(id)}/planner/proposals/evaluate`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  startRun: (id: string, mode: PlannerMode) =>
    request<PlannerRun>(`/projects/${enc(id)}/planner/runs`, {
      method: "POST",
      body: JSON.stringify({ mode }),
    }),
  getLatestRun: (id: string) =>
    request<PlannerRun | null>(`/projects/${enc(id)}/planner/runs/latest`),
  selectProposal: (id: string, selectedProposal: string | null) =>
    request<ProjectDetail>(`/projects/${enc(id)}`, {
      method: "PATCH",
      body: JSON.stringify({ selected_proposal: selectedProposal }),
    }),
  chat: (id: string, messages: ChatMessage[]) =>
    request<ChatResponse>(`/projects/${enc(id)}/planner/chat`, {
      method: "POST",
      body: JSON.stringify({ messages }),
    }),
};

export const plannerKeys = {
  proposals: (id: string) => ["projects", id, "planner", "proposals"] as const,
  latestRun: (id: string) => ["projects", id, "planner", "runs", "latest"] as const,
};

export const activePlannerRun = (run: PlannerRun | null | undefined): boolean =>
  run?.status === "queued" || run?.status === "running";

export function useProposals(id: string, enabled = true) {
  return useQuery({
    queryKey: plannerKeys.proposals(id),
    queryFn: () => plannerApi.listProposals(id),
    enabled,
  });
}

export function useLatestPlannerRun(id: string, enabled = true) {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: plannerKeys.latestRun(id),
    queryFn: async () => {
      try {
        return await plannerApi.getLatestRun(id);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404) return null;
        throw error;
      }
    },
    enabled,
    refetchInterval: (q) => (activePlannerRun(q.state.data) ? 2000 : false),
  });

  const prev = useRef<{ id: string; status: PlannerRunStatus } | null>(null);
  useEffect(() => {
    const run = query.data;
    if (!run) return;
    const changed =
      prev.current !== null &&
      (prev.current.id !== run.id || prev.current.status !== run.status);
    prev.current = { id: run.id, status: run.status };
    if (changed && run.status === "completed") {
      void client.invalidateQueries({ queryKey: plannerKeys.proposals(id) });
      void client.invalidateQueries({ queryKey: keys.project(id) });
      void client.invalidateQueries({ queryKey: keys.layers(id) });
      void client.invalidateQueries({ queryKey: keys.numbers(id) });
    }
  }, [client, id, query.data]);

  return query;
}

export function useStartPlannerRun(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (mode: PlannerMode) => plannerApi.startRun(id, mode),
    onMutate: () => client.cancelQueries({ queryKey: plannerKeys.latestRun(id) }),
    onSuccess: (run) => {
      client.setQueryData(plannerKeys.latestRun(id), run);
      if (run.status === "completed") {
        void client.invalidateQueries({ queryKey: plannerKeys.proposals(id) });
        void client.invalidateQueries({ queryKey: keys.project(id) });
      }
    },
    onError: (error) => {
      toast.error("Could not start planner run", {
        description: error instanceof ApiError ? error.message : String(error),
      });
    },
  });
}

export function useEvaluateProposal(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { ref: string; force?: boolean }) =>
      plannerApi.evaluateProposal(id, body),
    onSuccess: (scorecard) => {
      client.setQueryData<ProposalList>(plannerKeys.proposals(id), (current) => {
        if (!current) return current;
        return {
          ...current,
          proposals: current.proposals.map((p) =>
            p.ref === scorecard.proposal_ref ? { ...p, scorecard } : p,
          ),
        };
      });
      void client.invalidateQueries({ queryKey: plannerKeys.proposals(id) });
    },
    onError: (error) => {
      toast.error("Could not evaluate proposal", {
        description: error instanceof ApiError ? error.message : String(error),
      });
    },
  });
}

export function useSelectProposal(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (selectedProposal: string | null) =>
      plannerApi.selectProposal(id, selectedProposal),
    onSuccess: (project) => {
      client.setQueryData(keys.project(id), project);
      void client.invalidateQueries({ queryKey: keys.projects, exact: true });
      void client.invalidateQueries({ queryKey: keys.project(id) });
      void client.invalidateQueries({ queryKey: keys.layers(id) });
      void client.invalidateQueries({ queryKey: keys.numbers(id) });
      void client.invalidateQueries({ queryKey: plannerKeys.proposals(id) });
      void client.invalidateQueries({ queryKey: ["projects", id, "proposal-layer"] });
    },
    onError: (error) => {
      toast.error("Could not select proposal", {
        description: error instanceof ApiError ? error.message : String(error),
      });
    },
  });
}

export function useCityChat(id: string) {
  return useMutation({
    mutationFn: (messages: ChatMessage[]) => plannerApi.chat(id, messages),
  });
}
