import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import { keys } from "../../api/hooks";
import type { ProjectDetail } from "../../api/types";
import { formatTime } from "../../lib/format";
import { PanelSection } from "./PanelSection";

export function ImportHistory({ project }: { project: ProjectDetail }) {
  const jobs = useQuery({
    queryKey: keys.jobs(project.id),
    queryFn: () => api.listJobs(project.id),
    enabled: project.latest_job !== null,
  });

  return (
    <PanelSection title="Import history">
      {project.latest_job === null ? <p className="text-muted-foreground text-sm">No import jobs recorded.</p> : null}
      {project.latest_job && jobs.isPending ? <p role="status">Loading import history…</p> : null}
      {jobs.isError ? <p role="alert">Could not load import history.</p> : null}
      {jobs.data ? (
        <ul className="divide-y">
          {jobs.data.jobs.filter((job) => job.kind === "import").map((job) => (
            <li key={job.id} className="flex flex-wrap justify-between gap-3 py-3 text-sm">
              <span className="capitalize">{job.state}{job.revision === null ? "" : ` · Revision ${job.revision}`}</span>
              <time className="text-muted-foreground" dateTime={job.created_at}>{formatTime(job.created_at)}</time>
            </li>
          ))}
          {jobs.data.jobs.every((job) => job.kind !== "import") ? <li>No import jobs recorded.</li> : null}
        </ul>
      ) : null}
    </PanelSection>
  );
}
