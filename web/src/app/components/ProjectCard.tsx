import { useState } from "react";
import { ArrowUpRight, Box, Loader2, RotateCcw, ShieldAlert, Users } from "lucide-react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { cn } from "@/lib/utils";
import { isBusy, useStartImport } from "../api/hooks";
import type { ProjectSummary } from "../api/types";
import { formatAgo, formatResidents } from "../lib/format";
import { StatusBadge } from "./StatusBadge";

// One city in the projects gallery: a photo of the city, name and country, status, headline numbers.
export function ProjectCard({ project }: { project: ProjectSummary }) {
  const href = `/projects/${encodeURIComponent(project.id)}`;
  const [photoFailed, setPhotoFailed] = useState(false);
  return (
    <article className="group bg-card relative flex h-full flex-col overflow-hidden rounded-[20px] shadow-[0_1px_2px_rgba(15,23,42,0.06),0_0_0_0.5px_rgba(0,0,0,0.08)] transition-[transform,box-shadow] duration-200 ease-(--ease-o2) focus-within:ring-ring/60 focus-within:ring-[3px] hover:-translate-y-0.5 hover:shadow-[0_2px_4px_rgba(15,23,42,0.07),0_14px_38px_rgba(15,23,42,0.2),0_0_0_0.5px_rgba(0,0,0,0.08)] dark:shadow-[0_0_0_1px_rgba(255,255,255,0.08)]">
      <div className="bg-muted relative aspect-[16/10] overflow-hidden">
        <CityPhoto project={project} failed={photoFailed} onFail={() => setPhotoFailed(true)} />
        <span className="material-strong absolute top-3 left-3 rounded-full px-2.5 py-1">
          <StatusBadge status={project.status} />
        </span>
      </div>

      <div className="flex flex-1 flex-col gap-4 p-5">
        <div className="min-w-0">
          <h2 className="truncate text-lg leading-tight font-semibold tracking-tight">
            {/* The link covers the whole card; buttons below sit above it. */}
            <Link to={href} className="outline-none after:absolute after:inset-0 after:content-['']">
              {project.name}
            </Link>
          </h2>
          <p className="text-muted-foreground mt-0.5 truncate text-sm">{project.country ?? "Country not known yet"}</p>
        </div>

        <Body project={project} />

        <div className="text-muted-foreground mt-auto flex items-center justify-between gap-3 text-xs">
          {/* The photo credit sits here, below the photo, so nothing is printed on the photo itself. */}
          <div className="grid min-w-0 gap-0.5">
            {project.updated_at ? <span className="truncate">Updated {formatAgo(project.updated_at)}</span> : null}
            {photoFailed ? null : <span className="truncate text-[11px] opacity-80">Photo: Wikimedia Commons</span>}
          </div>
          {project.status === "ready" && project.revision != null ? (
            <Button asChild size="sm" variant="secondary" className="relative z-10 h-7 rounded-full px-3 text-xs">
              <Link to={`${href}/twin`}>
                <Box /> Open 3D twin
              </Link>
            </Button>
          ) : (
            <ArrowUpRight className="size-4 opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
          )}
        </div>
      </div>
    </article>
  );
}

// The city's title photo from Wikimedia Commons, looked up by the API. Without one, the twin's 3D preview or a placeholder.
function CityPhoto({ project, failed, onFail }: { project: ProjectSummary; failed: boolean; onFail: () => void }) {
  const photo = `/api/v1/places/photo?q=${encodeURIComponent(project.name)}${project.country ? `&country=${encodeURIComponent(project.country)}` : ""}`;
  const imageClass = "size-full object-cover transition-transform duration-500 ease-(--ease-o2) group-hover:scale-[1.03]";
  if (!failed) {
    return (
      <img
        src={photo}
        alt={`Photo of ${project.name}`}
        loading="lazy"
        onError={onFail}
        className={imageClass}
      />
    );
  }
  if (project.thumbnail) return <img src={project.thumbnail} alt={`3D view of ${project.name}`} loading="lazy" className={imageClass} />;
  return <Placeholder project={project} />;
}

function Body({ project }: { project: ProjectSummary }) {
  const job = project.job;
  if (isBusy(project.status)) {
    const total = job?.steps_total ?? 0;
    const done = job?.steps_done ?? 0;
    const percent = total > 0 ? Math.round((done / total) * 100) : 0;
    const label =
      project.status === "locating"
        ? "Finding the boundary and checking hazards"
        : job?.state === "queued"
          ? "Waiting for the worker"
          : total > 0
            ? `Step ${Math.min(done + 1, total)} of ${total}${job?.step ? `: ${job.step}` : ""}`
            : "Preparing the import";
    return (
      <div className="grid gap-2" role="status">
        <Progress value={project.status === "locating" ? 15 : percent} aria-label="Progress" className="bg-muted h-1.5" />
        <p className="text-muted-foreground truncate text-xs">{label}</p>
      </div>
    );
  }
  if (project.status === "failed" || project.status === "not_found") {
    return <FailedBody project={project} />;
  }
  if (project.residents == null && project.hazards_passing == null) {
    return (
      <p className="text-muted-foreground text-sm">
        {project.status === "located" ? "City checked. Import its data to build the twin." : "Open to find the city."}
      </p>
    );
  }
  const receipt = project.check_call_id ? `check_city, receipt ${project.check_call_id}` : undefined;
  return (
    <dl className="flex flex-wrap gap-x-5 gap-y-2 text-sm">
      {project.residents != null ? (
        <div className="flex items-center gap-1.5" title={receipt}>
          <Users className="text-muted-foreground size-4" aria-hidden />
          <dt className="sr-only">Residents</dt>
          <dd>{formatResidents(project.residents)}</dd>
        </div>
      ) : null}
      {project.hazards_passing != null ? (
        <div className="flex items-center gap-1.5" title={receipt}>
          <ShieldAlert className="text-muted-foreground size-4" aria-hidden />
          <dt className="sr-only">Hazards</dt>
          <dd>
            {project.hazards_passing} {project.hazards_passing === 1 ? "hazard" : "hazards"} at threshold
          </dd>
        </div>
      ) : null}
    </dl>
  );
}

function FailedBody({ project }: { project: ProjectSummary }) {
  const retry = useStartImport(project.id);
  const message = project.message ?? project.job?.message ?? (project.status === "not_found" ? "The city was not found." : "The job failed.");
  // An import can start again from here; a failed city search needs the form on the project page.
  const canImport = project.status === "failed" && project.job?.kind === "import";
  return (
    <div className="flex items-start justify-between gap-3">
      <p className="text-destructive line-clamp-2 text-sm">{message}</p>
      {canImport ? (
        <Button
          size="sm"
          variant="outline"
          className="relative z-10 h-7 shrink-0 rounded-full px-3 text-xs"
          disabled={retry.isPending}
          onClick={() => retry.mutate()}
        >
          {retry.isPending ? <Loader2 className="animate-spin" /> : <RotateCcw />} Retry
        </Button>
      ) : null}
    </div>
  );
}

// A quiet skyline drawn from the project id, until the twin has captured a preview.
function Placeholder({ project }: { project: ProjectSummary }) {
  let seed = 0;
  for (const ch of project.id) seed = (seed * 31 + ch.charCodeAt(0)) >>> 0;
  const rand = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);
  const bars: { x: number; w: number; h: number }[] = [];
  for (let x = 0; x < 320; ) {
    const w = 10 + rand() * 22;
    bars.push({ x, w, h: 24 + rand() * rand() * 120 });
    x += w + 3;
  }
  const ready = project.status === "ready";
  return (
    <div className="from-muted to-background relative size-full bg-gradient-to-b">
      <svg viewBox="0 0 320 200" preserveAspectRatio="xMidYMax slice" className="absolute inset-0 size-full" aria-hidden>
        {bars.map((b, i) => (
          <rect key={i} x={b.x} y={200 - b.h} width={b.w} height={b.h} rx={1.5} className="fill-foreground/[0.07]" />
        ))}
      </svg>
      <p
        className={cn(
          "text-muted-foreground absolute inset-x-0 bottom-3 px-4 text-center text-xs",
          !ready && "sr-only",
        )}
      >
        The preview appears once the 3D twin has been opened.
      </p>
    </div>
  );
}
