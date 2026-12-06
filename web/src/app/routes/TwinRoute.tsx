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

/** Lower case without accents, for comparing place names. */
function fold(text: string): string {
  return text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
}

function ProjectTwin({ project, search }: { project: ProjectDetail; search: string }) {
  const { id, name, query, place } = project;
  const city = query?.name ?? name;
  const bbox = place?.bbox;
  const candidates = useCityCenterCandidates(city, bbox?.length === 4);
  const country = fold(query?.country ?? "");
  // The geocoded point of the city itself, inside the project's box. Names are compared without accents
  // ("València" is "Valencia" in the geocoder); without an exact name, the most populous place in the box counts.
  const inBox = bbox?.length === 4 ? (candidates.data?.suggestions ?? []).filter((candidate) =>
    (!country || [fold(candidate.country), fold(candidate.country_code)].includes(country)) &&
    candidate.lon >= bbox[0] && candidate.lon <= bbox[2] &&
    candidate.lat >= bbox[1] && candidate.lat <= bbox[3]
  ) : [];
  const center = inBox.find((candidate) => fold(candidate.name) === fold(city)) ??
    [...inBox].sort((a, b) => b.population - a.population)[0];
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
