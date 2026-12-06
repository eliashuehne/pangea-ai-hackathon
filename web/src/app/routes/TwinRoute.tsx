import { useLayoutEffect } from "react";
import { useLocation, useParams } from "react-router";
import { Twin } from "@/twin/Twin";
import { startFromUrl } from "@/twin/core/expose";
import { twin } from "@/twin/core/store";
import { view } from "@/twin/core/view";
import "@/twin/twin.css";
import { Layout } from "../Layout";
import { useCityCenterCandidates, useProject } from "../api/hooks";
import type { ProjectDetail } from "../api/types";
import { ProjectRoute } from "./ProjectRoute";

function ProjectTwin({ project, search }: { project: ProjectDetail; search: string }) {
  const { id, name, query, place } = project;
  const city = query?.name ?? name;
  const bbox = place?.bbox;
  const candidates = useCityCenterCandidates(city, bbox?.length === 4);
  const country = query?.country?.toLowerCase();
  const center = bbox?.length === 4 ? candidates.data?.suggestions.find((candidate) =>
    candidate.name.toLowerCase() === city.toLowerCase() &&
    (!country || [candidate.country.toLowerCase(), candidate.country_code.toLowerCase()].includes(country)) &&
    candidate.lon >= bbox[0] && candidate.lon <= bbox[2] &&
    candidate.lat >= bbox[1] && candidate.lat <= bbox[3]
  ) : undefined;
  useLayoutEffect(() => {
    // A Data overview preview can open a different twin state without reloading the app.
    view.release();
    twin.select(null);
    twin.set({ mode: "today", on: Object.fromEntries(twin.controls().map(({ id }) => [id, false])) }, { instant: true });
    startFromUrl(search);
  }, [search]);
  if (bbox?.length === 4 && candidates.isLoading) {
    return <div className="grid min-h-svh place-items-center" role="status">Finding the city center…</div>;
  }
  return <Twin project={id} name={name} center={center} revision={project.revision} />;
}

export function TwinRoute() {
  const { id = "" } = useParams();
  const { search } = useLocation();
  const { data } = useProject(id);
  if (data && (data.status === "ready" || data.revision !== null)) {
    const params = new URLSearchParams(search);
    const baseline = params.get("save_city_baseline");
    const state = new URLSearchParams(search);
    state.delete("panel");
    state.delete("changes");
    state.delete("save_city_run");
    const sceneSearch = state.toString();
    return <ProjectTwin key={`${id}:${baseline ?? data.revision}:${sceneSearch}`} project={data} search={sceneSearch} />;
  }

  return (
    <Layout>
      <ProjectRoute />
    </Layout>
  );
}
