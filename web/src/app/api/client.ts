import type { FeatureCollection } from "@/twin/api";
import type { ProposalFlight } from "./proposalFlight";
import type { SaveCityReadiness, SaveCityRun } from "./saveCity";
import type { Utopia, UtopiaPending } from "./utopia";
import type {
  AdminCleanupResult,
  AdminDeleteResult,
  AdminOverview,
  SaveCityLlmSettings,
  SaveCityLlmUpdate,
  ServerStatus,
  AssetList,
  CityQuery,
  Inventory,
  JobList,
  LayerList,
  NumberList,
  PlaceSuggestionList,
  ProjectCreate,
  ProjectDetail,
  ProjectList,
  ReceiptList,
} from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function isGatewayError(error: unknown): boolean {
  return error instanceof ApiError && [502, 503, 504].includes(error.status);
}

// FastAPI returns {detail: string} for HTTPException and {detail: [{msg, loc}]} for validation errors.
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

const enc = encodeURIComponent;

export const api = {
  getProposalFlight: (project: string, revision: number, proposal: string | null, signal?: AbortSignal, story: "default" | "read-smart" | "generate-smart" = "default") => {
    const params = new URLSearchParams({ revision: String(revision) });
    if (proposal) params.set("proposal", proposal);
    if (story === "read-smart") params.set("smart", "true");
    return request<ProposalFlight>(`/projects/${enc(project)}/planner/flight?${params}`, { signal, method: story === "generate-smart" ? "POST" : "GET" });
  },
  listProjects: () => request<ProjectList>("/projects"),
  getProject: (id: string) => request<ProjectDetail>(`/projects/${enc(id)}`),
  createProject: (body: ProjectCreate) =>
    request<ProjectDetail>("/projects", { method: "POST", body: JSON.stringify(body) }),
  locate: (id: string, body: CityQuery) =>
    request<ProjectDetail>(`/projects/${enc(id)}/locate?auto_import=true`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  startImport: (id: string) =>
    request<ProjectDetail>(`/projects/${enc(id)}/imports`, { method: "POST" }),
  getInventory: (id: string) => request<Inventory>(`/projects/${enc(id)}/inventory`),
  listAssets: (id: string) => request<AssetList>(`/projects/${enc(id)}/assets`),
  getStateLayer: (id: string, key: string, commit: string, signal?: AbortSignal) =>
    request<FeatureCollection>(`/projects/${enc(id)}/state/layers/${enc(key)}?ref=${enc(commit)}`, { signal }),
  getSaveCityReadiness: (id: string, revision: number, signal?: AbortSignal) =>
    request<SaveCityReadiness>(`/projects/${enc(id)}/save-city/readiness?revision=${revision}`, { signal }),
  getSaveCityRun: (id: string, runId?: string | null) =>
    request<SaveCityRun | null>(`/projects/${enc(id)}/save-city/runs/${runId ? enc(runId) : "latest"}`),
  startSaveCityRun: (id: string) =>
    request<SaveCityRun>(`/projects/${enc(id)}/save-city/runs`, { method: "POST" }),
  getUtopia: (id: string, signal?: AbortSignal) => request<Utopia | UtopiaPending>(`/projects/${enc(id)}/utopia`, { signal }),
  listJobs: (id: string) => request<JobList>(`/projects/${enc(id)}/jobs`),
  listLayers: (id: string) => request<LayerList>(`/projects/${enc(id)}/layers`),
  listNumbers: (id: string) => request<NumberList>(`/projects/${enc(id)}/numbers`),
  listReceipts: (id: string) => request<ReceiptList>(`/projects/${enc(id)}/receipts`),
  suggestPlaces: (q: string, includeSmall = false) =>
    request<PlaceSuggestionList>(`/places/suggest?q=${enc(q)}${includeSmall ? "&include_small=true" : ""}`),
  // Admin: refused (403) through the public link, see backend/twin_api/admin/access.py.
  adminOverview: () => request<AdminOverview>("/admin/overview", { signal: AbortSignal.timeout(45000) }),
  serverStatus: () => request<ServerStatus>("/admin/status", { signal: AbortSignal.timeout(8000) }),
  adminDeleteProject: (id: string) => request<AdminDeleteResult>(`/admin/projects/${enc(id)}`, { method: "DELETE" }),
  adminCleanup: () => request<AdminCleanupResult>("/admin/storage/cleanup", { method: "POST" }),
  adminLlmSettings: () => request<SaveCityLlmSettings>("/admin/llm"),
  updateAdminLlmSettings: (body: SaveCityLlmUpdate) =>
    request<SaveCityLlmSettings>("/admin/llm", { method: "PUT", body: JSON.stringify(body) }),
};
