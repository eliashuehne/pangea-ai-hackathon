import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { api } from "./client";
import type { CityQuery, ProjectCreate, ProjectDetail, ProjectStatus } from "./types";

export const keys = {
  projects: ["projects"] as const,
  project: (id: string) => ["projects", id] as const,
  layers: (id: string) => ["projects", id, "layers"] as const,
  numbers: (id: string) => ["projects", id, "numbers"] as const,
  inventory: (id: string) => ["projects", id, "inventory"] as const,
  jobs: (id: string) => ["projects", id, "jobs"] as const,
  receipts: (id: string) => ["projects", id, "receipts"] as const,
  places: (q: string) => ["places", q] as const,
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

export function useProjects() {
  return useQuery({ queryKey: keys.projects, queryFn: api.listProjects });
}

// Polls every 2 s while the worker locates the city or imports data.
export function useProject(id: string) {
  return useQuery({
    queryKey: keys.project(id),
    queryFn: () => api.getProject(id),
    refetchInterval: (query) => (isBusy(query.state.data?.status) ? 2000 : false),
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
