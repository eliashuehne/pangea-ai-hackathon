import { AlertCircle, ArrowLeft, Download, Loader2, Search } from "lucide-react";
import { Link, useParams } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "../api/client";
import { useLocate, useProject, useProjectInvalidation, useStartImport } from "../api/hooks";
import type { ProjectDetail } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { CityImportProgress } from "./project/CityImportProgress";
import { LocateForm } from "./project/LocateForm";
import { ReadyPanel } from "./project/ReadyPanel";

// Setup view for projects without a viewer yet: the worker still has to find
// the city and import its data. Ready projects show the twin with the project
// data side panel instead.
export function ProjectRoute() {
  const { id = "" } = useParams();
  const project = useProject(id);
  useProjectInvalidation(id, project.data?.status, project.data?.revision);

  if (project.isPending) {
    return (
      <div className="grid gap-6" role="status" aria-label="Loading project">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-12" />
        <Skeleton className="h-48 rounded-xl" />
      </div>
    );
  }

  if (project.isError) {
    const missing = project.error instanceof ApiError && project.error.status === 404;
    return (
      <div className="grid gap-4">
        <Button asChild variant="ghost" size="sm" className="justify-self-start">
          <Link to="/"><ArrowLeft /> Projects</Link>
        </Button>
        <Alert variant="destructive">
          <AlertCircle />
          <AlertTitle>{missing ? "Unknown project" : "Could not load the project"}</AlertTitle>
          <AlertDescription>
            <p>{project.error.message}</p>
            {missing ? null : (
              <Button variant="outline" size="sm" onClick={() => void project.refetch()}>
                Retry
              </Button>
            )}
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  const data = project.data;
  const settingUp = data.status === "locating" || data.status === "importing";

  return (
    <div className="grid gap-6">
      <Button asChild variant="ghost" size="sm" className="justify-self-start">
        <Link to="/"><ArrowLeft /> Projects</Link>
      </Button>
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">{settingUp ? `Setting up ${data.name}` : data.name}</h1>
        <StatusBadge status={data.status} />
        {data.revision != null ? <Badge variant="secondary">Revision {data.revision}</Badge> : null}
        {data.place?.country && <p className="text-muted-foreground w-full text-sm">{data.place.country}</p>}
      </div>

      <StatusPanel project={data} />
    </div>
  );
}

export function StatusPanel({ project }: { project: ProjectDetail }) {
  switch (project.status) {
    case "new":
      return <NewPanel project={project} />;
    case "locating":
    case "importing":
      return <CityImportProgress key={project.id} project={project} />;
    case "not_found":
      return (
        <Card>
          <CardHeader>
            <Alert variant="destructive">
              <AlertCircle />
              <AlertTitle>The city was not found</AlertTitle>
              <AlertDescription>{project.message ?? "find_place returned no boundary for this query."}</AlertDescription>
            </Alert>
          </CardHeader>
          <CardContent>
            <LocateForm projectId={project.id} query={project.query} />
          </CardContent>
        </Card>
      );
    case "located":
      return <ImportCard project={project} />;
    case "ready":
      return <ReadyPanel project={project} />;
    case "failed":
      return (
        <>
          <FailedPanel project={project} />
          {project.latest_job?.import_progress && <CityImportProgress project={project} />}
        </>
      );
  }
}

function NewPanel({ project }: { project: ProjectDetail }) {
  const locate = useLocate(project.id);
  const query = project.query ?? { name: project.name };
  return (
    <Card>
      <CardHeader>
        <CardTitle>Find the city</CardTitle>
        <CardDescription>
          The worker looks up "{query.name}"
          {query.country ? ` in ${query.country}` : ""}
          {query.admin_level ? ` at admin level ${query.admin_level}` : ""} with find_place, then runs check_city on
          the boundary.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Button onClick={() => locate.mutate(query)} disabled={locate.isPending}>
          {locate.isPending ? <Loader2 className="animate-spin" /> : <Search />}
          Find city
        </Button>
      </CardContent>
    </Card>
  );
}

function ImportCard({ project }: { project: ProjectDetail }) {
  const start = useStartImport(project.id);
  const passes = project.check?.population_passes && project.check?.hazards_pass;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Import data</CardTitle>
        <CardDescription>
          The import exports the population and hazard grid and the OpenStreetMap layers for the boundary, then
          stores them as a new revision.
          {passes === false ? " The city does not meet both hackathon locks; the import still runs." : ""}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Button onClick={() => start.mutate()} disabled={start.isPending}>
          {start.isPending ? <Loader2 className="animate-spin" /> : <Download />}
          Import data
        </Button>
      </CardContent>
    </Card>
  );
}

function FailedPanel({ project }: { project: ProjectDetail }) {
  const start = useStartImport(project.id);
  const locate = useLocate(project.id);
  const message = project.message ?? project.latest_job?.message ?? "The job failed without a message.";
  const located = Boolean(project.place?.bbox?.length);
  return (
    <Card>
      <CardHeader>
        <Alert variant="destructive">
          <AlertCircle />
          <AlertTitle>
            {project.latest_job?.kind === "import" ? "The import failed" : "The city search failed"}
            {project.latest_job?.step ? ` at "${project.latest_job.step}"` : ""}
          </AlertTitle>
          <AlertDescription>
            <p className="break-words">{message}</p>
          </AlertDescription>
        </Alert>
      </CardHeader>
      <CardContent className="grid gap-6">
        <div className="flex flex-wrap gap-2">
          {located ? (
            <Button onClick={() => start.mutate()} disabled={start.isPending}>
              {start.isPending ? <Loader2 className="animate-spin" /> : <Download />}
              Retry import
            </Button>
          ) : null}
          <Button
            variant={located ? "outline" : "default"}
            onClick={() => locate.mutate(project.query ?? { name: project.name })}
            disabled={locate.isPending}
          >
            {locate.isPending ? <Loader2 className="animate-spin" /> : <Search />}
            Find city again
          </Button>
        </div>
        {located ? null : <LocateForm projectId={project.id} query={project.query} />}
      </CardContent>
    </Card>
  );
}
