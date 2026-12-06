import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { toast } from "sonner";
import { api, isGatewayError } from "./client";
import type { CityQuery, ProjectCreate, ProjectDetail, ProjectStatus, SaveCityLlmUpdate } from "./types";

export const keys = {
  projects: ["projects"] as const,
  project: (id: string) => ["projects", id] as const,
  layers: (id: string) => ["projects", id, "layers"] as const,
  numbers: (id: string) => ["projects", id, "numbers"] as const,
  inventory: (id: string) => ["projects", id, "inventory"] as const,
  jobs: (id: string) => ["projects", id, "jobs"] as const,
  receipts: (id: string) => ["projects", id, "receipts"] as const,
  places: (q: string) => ["places", q] as const,
  admin: ["admin", "overview"] as const,
};

// City suggestions for the new project search. Skips queries shorter than 2 characters.
export function usePlaceSuggestions(q: string) {
  const trimmed = q.trim();
  return useQuery({
    queryKey: keys.places(trimmed.toLowerCase()),
    queryFn: () => api.suggestPlaces(trimmed),
    enabled: trimmed.length >= 2,
    placeholderData: keepPreviousData,
    staleTime: 5 * 60 * 1000,
  });
}

const BUSY: ProjectStatus[] = ["locating", "importing"];

export function isBusy(status: ProjectStatus | undefined): boolean {
  return status !== undefined && BUSY.includes(status);
}

// Polls every 3 s while any project is being located or imported, so the gallery shows progress.
export function useProjects() {
  return useQuery({
    queryKey: keys.projects,
    queryFn: api.listProjects,
    refetchInterval: (query) => (query.state.data?.projects.some((p) => isBusy(p.status)) ? 3000 : false),
  });
}

export function useCityCenterCandidates(city: string, enabled: boolean) {
  return useQuery({
    queryKey: ["city-center", city],
    queryFn: () => api.suggestPlaces(city, true),
    enabled: enabled && city.trim().length >= 2,
    staleTime: Infinity,
    retry: false,
  });
}

// Polls every 2 s while the worker locates or imports a city.
export function useProject(id: string) {
  return useQuery({
    queryKey: keys.project(id),
    queryFn: () => api.getProject(id),
    refetchInterval: ({ state }) => {
      if (isGatewayError(state.error) && state.errorUpdateCount < 6) return 10000;
      return isBusy(state.data?.status) ? 2000 : false;
    },
  });
}

export function useLayers(id: string, enabled: boolean) {
  return useQuery({ queryKey: keys.layers(id), queryFn: () => api.listLayers(id), enabled });
}

export function useNumbers(id: string, enabled: boolean) {
  return useQuery({ queryKey: keys.numbers(id), queryFn: () => api.listNumbers(id), enabled });
}

export function useReceipts(id: string, enabled: boolean) {
  return useQuery({ queryKey: keys.receipts(id), queryFn: () => api.listReceipts(id), enabled });
}

// A status or revision change means the worker wrote new receipts, layers or
// numbers. Runs wherever project data is shown: the setup page and the
// viewer's project data panel.
export function useProjectInvalidation(id: string, status: ProjectStatus | undefined, revision: number | null | undefined) {
  const client = useQueryClient();
  useEffect(() => {
    if (!status) return;
    void client.invalidateQueries({ queryKey: keys.receipts(id) });
    void client.invalidateQueries({ queryKey: keys.layers(id) });
    void client.invalidateQueries({ queryKey: keys.numbers(id) });
    void client.invalidateQueries({ queryKey: keys.inventory(id) });
    void client.invalidateQueries({ queryKey: keys.jobs(id) });
    void client.invalidateQueries({ queryKey: keys.projects, exact: true });
  }, [client, id, status, revision]);
}

function onError(title: string) {
  return (error: Error) => toast.error(title, { description: error.message });
}

function useStoreProject() {
  const client = useQueryClient();
  return (project: ProjectDetail) => {
    client.setQueryData(keys.project(project.id), project);
    void client.invalidateQueries({ queryKey: keys.projects, exact: true });
  };
}

export function useCreateProject() {
  const store = useStoreProject();
  return useMutation({
    mutationFn: (body: ProjectCreate) => api.createProject(body),
    onSuccess: store,
    onError: onError("Could not create the project"),
  });
}

export function useLocate(id: string) {
  const store = useStoreProject();
  return useMutation({
    mutationFn: (body: CityQuery) => api.locate(id, body),
    onSuccess: store,
    onError: onError("Could not start the city search"),
  });
}

export function useStartImport(id: string) {
  const store = useStoreProject();
  return useMutation({
    mutationFn: () => api.startImport(id),
    onSuccess: store,
    onError: onError("Could not start the import"),
  });
}

export function useServerStatus() {
  return useQuery({ queryKey: ["admin", "status"], queryFn: api.serverStatus, retry: false });
}

export function useAdminOverview(enabled: boolean) {
  return useQuery({
    queryKey: keys.admin,
    queryFn: api.adminOverview,
    enabled,
    retry: false,
  });
}

export function useAdminDeleteProject() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.adminDeleteProject(id),
    onSuccess: (result) => {
      client.removeQueries({ queryKey: keys.project(result.project_id) });
      void client.invalidateQueries({ queryKey: keys.projects, exact: true });
      void client.invalidateQueries({ queryKey: keys.admin });
    },
    onError: onError("Could not delete the project"),
  });
}

export function useAdminCleanup() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: api.adminCleanup,
    onSuccess: () => void client.invalidateQueries({ queryKey: keys.admin }),
    onError: onError("Could not clean up files"),
  });
}

// Re-run the import of any project from the settings list.
export function useAdminStartImport() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.startImport(id),
    onSuccess: (project) => {
      client.setQueryData(keys.project(project.id), project);
      void client.invalidateQueries({ queryKey: keys.admin });
      void client.invalidateQueries({ queryKey: keys.projects, exact: true });
    },
    onError: onError("Could not start the import"),
  });
}

export function useAdminLlmSettings(enabled: boolean) {
  return useQuery({
    queryKey: ["admin", "llm"],
    queryFn: api.adminLlmSettings,
    enabled,
    retry: false,
  });
}

export function useUpdateAdminLlmSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: SaveCityLlmUpdate) => api.updateAdminLlmSettings(body),
    onSuccess: (data) => client.setQueryData(["admin", "llm"], data),
    onError: onError("Could not update planner model"),
  });
}
