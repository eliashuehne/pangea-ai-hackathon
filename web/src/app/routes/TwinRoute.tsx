import { useParams } from "react-router";
import { Twin } from "@/twin/Twin";
import "@/twin/twin.css";
import { useProject } from "../api/hooks";
import { ProjectRoute } from "./ProjectRoute";

export function TwinRoute() {
  const { id = "" } = useParams();
  const { data } = useProject(id);
  if (data && (data.status === "ready" || data.revision !== null)) {
    return <Twin key={`${id}:${data.revision}`} project={id} name={data.name} />;
  }

  return (
    <main className="mx-auto w-full max-w-4xl px-4 py-8 sm:px-6">
      <ProjectRoute setup />
    </main>
  );
}
