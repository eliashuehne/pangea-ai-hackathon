import { useLayoutEffect } from "react";
import { useLocation, useParams } from "react-router";
import { Twin } from "@/twin/Twin";
import { startFromUrl } from "@/twin/core/expose";
import { twin } from "@/twin/core/store";
import { view } from "@/twin/core/view";
import "@/twin/twin.css";
import { useProject } from "../api/hooks";
import { ProjectRoute } from "./ProjectRoute";

function ProjectTwin({ id, name, search }: { id: string; name: string; search: string }) {
  useLayoutEffect(() => {
    // A Data overview preview can open a different twin state without reloading the app.
    view.release();
    twin.select(null);
    twin.set({ mode: "today", on: Object.fromEntries(twin.controls().map(({ id }) => [id, false])) }, { instant: true });
    startFromUrl(search);
  }, [search]);
  return <Twin project={id} name={name} />;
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
    return <ProjectTwin key={`${id}:${baseline ?? data.revision}:${sceneSearch}`} id={id} name={data.name} search={sceneSearch} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6">
      <ProjectRoute />
    </main>
  );
}
