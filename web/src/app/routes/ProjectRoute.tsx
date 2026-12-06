import { useQueryClient } from "@tanstack/react-query";
import { AlertCircle, ArrowLeft, Download, Loader2, Search, SlidersHorizontal } from "lucide-react";
import { useEffect, useMemo } from "react";
import { Link, useParams } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError } from "../api/client";
import { keys, useLocate, useProject, useReceipts, useStartImport } from "../api/hooks";
import type { ProjectDetail, Receipt } from "../api/types";
import { StatusBadge } from "../components/StatusBadge";
import { Stepper } from "../components/Stepper";
import { DataOverview } from "./project/DataOverview";
import { CheckCard } from "./project/CheckCard";
import { CityCard } from "./project/CityCard";
import { LocateForm } from "./project/LocateForm";
import { ReadyPanel } from "./project/ReadyPanel";
import { ReceiptsSection } from "./project/ReceiptsSection";

export function ProjectRoute({ setup = false }: { setup?: boolean }) {
  const { id = "" } = useParams();
  const project = useProject(id);
  const status = project.data?.status;
  const receipts = useReceipts(id, project.isSuccess);
  const client = useQueryClient();

  // A status change means the worker wrote new receipts, layers or numbers.
  useEffect(() => {
    if (!status) return;
    void client.invalidateQueries({ queryKey: keys.receipts(id) });
    void client.invalidateQueries({ queryKey: keys.layers(id) });
    void client.invalidateQueries({ queryKey: keys.numbers(id) });
    void client.invalidateQueries({ queryKey: keys.inventory(id) });
    void client.invalidateQueries({ queryKey: keys.jobs(id) });
    void client.invalidateQueries({ queryKey: keys.projects, exact: true });
  }, [client, id, status, project.data?.revision]);

  const receiptMap = useMemo(
    () => new Map((receipts.data?.receipts ?? []).map((receipt) => [receipt.call_id, receipt])),
    [receipts.data],
  );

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
        <BackLink />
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
  const hasViewer = data.revision !== null || data.status === "ready";
  const failedKind = data.status === "failed" ? data.latest_job?.kind : undefined;

  return (
    <div className="grid gap-6">
      {setup || !hasViewer ? <BackLink /> : (
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="ghost" size="sm">
            <Link to={`/projects/${encodeURIComponent(id)}`}><ArrowLeft /> Back to viewer</Link>
          </Button>
          <Button asChild variant="ghost" size="sm">
            <Link to={`/projects/${encodeURIComponent(id)}/settings`}><SlidersHorizontal /> Rendering settings</Link>
          </Button>
        </div>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">{setup ? data.name : `${data.name} data overview`}</h1>
        <StatusBadge status={data.status} />
        {data.revision != null ? <Badge variant="secondary">Revision {data.revision}</Badge> : null}
        <span className="text-muted-foreground font-mono text-xs">{data.id}</span>
      </div>
      {setup ? null : <Stepper status={data.status} failedKind={failedKind} />}

      <StatusPanel project={data} receipts={receiptMap} />

      {!setup && (data.place || data.check) ? (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
          {data.place ? <CityCard place={data.place} receipts={receiptMap} /> : <div />}
          {data.check ? <CheckCard check={data.check} receipts={receiptMap} /> : null}
        </div>
      ) : null}

      {setup ? null : (
        <>
          <DataOverview project={data} />
          {receipts.isError ? <p role="alert">Could not load receipts.</p> : (
            <ReceiptsSection receipts={receipts.data?.receipts ?? []} loading={receipts.isPending} />
          )}
        </>
      )}
    </div>
  );
}

function BackLink() {
  return (
    <Button asChild variant="ghost" size="sm" className="justify-self-start">
      <Link to="/">
        <ArrowLeft /> Projects
      </Link>
    </Button>
  );
}

function StatusPanel({ project, receipts }: { project: ProjectDetail; receipts: Map<string, Receipt> }) {
  switch (project.status) {
    case "new":
      return <NewPanel project={project} />;
    case "locating":
      return (
        <Card>
          <CardContent className="flex items-center gap-3">
            <Loader2 className="size-5 animate-spin text-info" aria-hidden />
            <div role="status">
              <p className="font-medium">Preparing your city</p>
              <p className="text-muted-foreground text-sm">
                {project.latest_job?.message ?? "Finding the city boundary and checking the available data."}
              </p>
            </div>
          </CardContent>
        </Card>
      );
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
    case "importing":
      return <ImportingPanel project={project} />;
    case "ready":
      return <ReadyPanel project={project} receipts={receipts} />;
    case "failed":
      return <FailedPanel project={project} />;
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

function ImportingPanel({ project }: { project: ProjectDetail }) {
  const job = project.latest_job;
  const total = job?.steps_total ?? 0;
  const done = job?.steps_done ?? 0;
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Loader2 className="size-4 animate-spin text-info" aria-hidden /> Importing data
        </CardTitle>
        <CardDescription>
          {job?.state === "queued" ? "Waiting to start." : `Step ${Math.min(done + 1, total || 1)} of ${total || "?"}`}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3" role="status">
        <Progress value={percent} aria-label="Import progress" />
        <div className="flex justify-between gap-4 text-sm">
          <span>{job?.step ?? "Preparing city data"}</span>
          {total > 0 ? (
            <span className="text-muted-foreground tabular-nums">
              {done} / {total}
            </span>
          ) : null}
        </div>
        {job?.message ? <p className="text-muted-foreground text-sm">{job.message}</p> : null}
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
