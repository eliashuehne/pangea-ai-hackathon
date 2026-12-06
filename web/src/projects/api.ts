export interface Project {
  id: string;
  name: string;
  boundary_ref: string;
}

export async function getProjects(signal: AbortSignal): Promise<Project[]> {
  const response = await fetch("/api/v1/projects", {
    headers: { Accept: "application/json" },
    signal,
  });
  if (!response.ok) {
    throw new Error(`Projects request returned HTTP ${response.status}`);
  }

  const { projects }: { projects: Project[] } = await response.json();
  if (!Array.isArray(projects)) {
    throw new Error("Projects response did not contain a list");
  }

  return projects;
}
