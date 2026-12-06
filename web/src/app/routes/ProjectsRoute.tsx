import { AlertCircle, ArrowRight, FolderPlus, MapPin, Plus } from "lucide-react";
import { Link } from "react-router";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { useCityMeta, useProject, useProjects } from "../api/hooks";
import type { ProjectSummary } from "../api/types";
import { CityPreview } from "../components/CityPreview";
import { StatusBadge } from "../components/StatusBadge";

const enc = encodeURIComponent;
const count = new Intl.NumberFormat("en-US");

function isReady(project: ProjectSummary): boolean {
  return project.status === "ready" && project.revision !== null;
}

export function ProjectsRoute() {
  const projects = useProjects();

  if (projects.isPending) {
    return (
      <div className="grid gap-10 lg:grid-cols-[1fr_0.8fr]" role="status" aria-label="Loading projects">
        <div className="grid content-center gap-4">
          <Skeleton className="h-3 w-32" />
          <Skeleton className="h-14 w-2/3" />
          <Skeleton className="h-20 w-full max-w-md" />
          <Skeleton className="h-9 w-52" />
        </div>
        <Skeleton className="aspect-[3/4] w-full rounded-2xl" />
      </div>
    );
  }

  if (projects.isError) {
    return (
      <Alert variant="destructive">
        <AlertCircle />
        <AlertTitle>Could not load projects</AlertTitle>
        <AlertDescription>
          <p>{projects.error.message}</p>
          <Button variant="outline" size="sm" onClick={() => void projects.refetch()}>
            Retry
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  const all = projects.data.projects;
  const featured = all.find(isReady) ?? all[0];
  const rest = all.filter((project) => project.id !== featured?.id);

  if (!featured) {
    return <EmptyAtlas />;
  }

  return (
    <div className="grid gap-16">
      <CityHero project={featured} />
      <section aria-labelledby="projects-heading">
        <div className="border-t pt-8">
          <h2 id="projects-heading" className="text-lg font-semibold tracking-tight">
            Projects
          </h2>
          <p className="text-muted-foreground mt-1 text-sm">Each project is one city with its own data import.</p>
        </div>
        <ul className={cn("mt-6 grid gap-5", tiles(rest.length + 1))} role="list">
          {rest.map((project) => (
            <ProjectCard key={project.id} project={project} />
          ))}
          <NewProjectTile />
        </ul>
      </section>
    </div>
  );
}

function CityHero({ project }: { project: ProjectSummary }) {
  const ready = isReady(project);
  const detail = useProject(project.id);
  const meta = useCityMeta(project.id, ready);

  const residents = detail.data?.check?.residents ?? null;
  const buildings = meta.data?.parts.buildings?.count ?? null;
  const trees = meta.data?.parts.trees?.count ?? null;
  const bbox = detail.data?.place?.bbox ?? null;
  const site = bbox && bbox.length === 4 ? formatSite(bbox) : null;

  return (
    <section className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,0.82fr)] lg:items-center lg:gap-14">
      <div>
        <p className="text-muted-foreground font-mono text-[11px] tracking-[0.22em] uppercase">Utopia vs the Earth</p>
        <h1 className="mt-4 text-5xl leading-[0.95] font-semibold tracking-tighter sm:text-6xl">{project.name}</h1>
        <p className="text-muted-foreground mt-5 max-w-prose text-[15px] leading-relaxed">
          {ready ? (
            <>
              Every building, street and tree of {project.name} in one three-dimensional twin, next to the plan that keeps
              {residents != null ? ` ${count.format(Math.round(residents))} residents` : " its residents"} inside the city
              boundary and out of the counted hazard zones.
            </>
          ) : (
            <>
              This project has no imported data yet. Open it to find the city boundary, check the hazards and start the
              import.
            </>
          )}
        </p>

        <dl className="mt-8 grid max-w-md grid-cols-3 gap-6 border-t pt-6">
          <Figure label="Residents" value={residents} />
          <Figure label="Buildings" value={buildings} />
          <Figure label="Trees" value={trees} />
        </dl>

        <div className="mt-9 flex flex-wrap items-center gap-3">
          <Button asChild size="lg">
            <Link to={`/projects/${enc(project.id)}`}>
              {ready ? "Open the twin" : "Open the project"} <ArrowRight />
            </Link>
          </Button>
          {ready && detail.data?.revision != null ? (
            <span className="text-muted-foreground font-mono text-[11px] tracking-wide">
              revision {detail.data.revision} · every number carries a PangeAI call id
            </span>
          ) : null}
        </div>
      </div>

      <figure className="relative m-0">
        <div className="ring-foreground/10 bg-muted relative aspect-[3/4] overflow-hidden rounded-2xl shadow-xl shadow-black/10 ring-1">
          {ready ? (
            <CityPreview projectId={project.id} name={project.name} position="50% 48%" eager />
          ) : (
            <NoDataPlate />
          )}
          {site ? (
            <p className="bg-background/85 text-foreground absolute bottom-3 left-3 flex items-center gap-1.5 rounded-full px-2.5 py-1 font-mono text-[11px] backdrop-blur-sm">
              <MapPin className="size-3" aria-hidden /> {site}
            </p>
          ) : null}
        </div>
        <figcaption className="text-muted-foreground mt-3 font-mono text-[11px]">
          {ready ? "Aerial image: PNOA orthophoto, IGN Spain, CC BY 4.0" : "No aerial image imported yet"}
        </figcaption>
      </figure>
    </section>
  );
}

function Figure({ label, value }: { label: string; value: number | null }) {
  return (
    <div>
      <dt className="text-muted-foreground font-mono text-[10px] tracking-[0.16em] uppercase">{label}</dt>
      <dd className="mt-1.5 text-2xl font-semibold tracking-tight tabular-nums">{value != null ? count.format(Math.round(value)) : "–"}</dd>
    </div>
  );
}

function ProjectCard({ project }: { project: ProjectSummary }) {
  const ready = isReady(project);
  const meta = useCityMeta(project.id, ready);
  const parts = meta.data?.parts;

  const facts = ready
    ? [
        parts?.buildings ? `${count.format(parts.buildings.count)} buildings` : null,
        parts?.roads ? `${count.format(parts.roads.count)} roads` : null,
        parts?.trees ? `${count.format(parts.trees.count)} trees` : null,
      ].filter(Boolean)
    : [];

  return (
    <li>
      <Link
        to={`/projects/${enc(project.id)}`}
        className="group focus-visible:ring-ring focus-visible:ring-offset-background block rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-offset-2"
      >
        <article className="bg-card group-hover:border-foreground/20 h-full overflow-hidden rounded-2xl border transition-colors">
          <div className="bg-muted relative aspect-[16/10] overflow-hidden">
            {ready ? (
              <CityPreview
                projectId={project.id}
                name={project.name}
                className="transition-transform duration-[900ms] ease-out group-hover:scale-[1.04]"
              />
            ) : (
              <NoDataPlate />
            )}
            <div className="absolute inset-x-3 top-3 flex items-start justify-between gap-2">
              <StatusBadge status={project.status} />
              {project.revision != null ? (
                <span className="bg-background/85 text-foreground rounded-full px-2 py-0.5 font-mono text-[10px] backdrop-blur-sm">
                  rev {project.revision}
                </span>
              ) : null}
            </div>
          </div>
          <div className="p-4">
            <h3 className="text-base font-semibold tracking-tight">{project.name}</h3>
            <p className={cn("text-muted-foreground mt-1.5 font-mono text-[11px] leading-relaxed")}>
              {ready
                ? facts.length > 0
                  ? facts.join(" · ")
                  : "Loading layers"
                : project.status === "failed"
                  ? "Import stopped. Open the project to try again."
                  : "No data imported yet. Open the project to continue."}
            </p>
          </div>
        </article>
      </Link>
    </li>
  );
}

// A city without a built city part: hairlines and a label instead of a photo.
function NoDataPlate() {
  return (
    <div className="hatch grid size-full place-items-center" aria-hidden>
      <span className="bg-background/70 text-muted-foreground rounded-full px-2.5 py-1 font-mono text-[10px] tracking-[0.14em] uppercase backdrop-blur-sm">
        No data
      </span>
    </div>
  );
}

// Two tiles fill one row; three or more share rows of three on wide screens.
function tiles(n: number): string {
  return n >= 3 ? "sm:grid-cols-2 xl:grid-cols-3" : "sm:grid-cols-2";
}

function NewProjectTile() {
  return (
    <li>
      <Link
        to="/new"
        className="group hover:border-primary/50 hover:bg-accent/40 focus-visible:ring-ring focus-visible:ring-offset-background flex h-full min-h-[220px] flex-col items-center justify-center gap-2 rounded-2xl border border-dashed p-6 text-center outline-none transition-colors focus-visible:ring-2 focus-visible:ring-offset-2"
      >
        <span className="bg-secondary text-secondary-foreground group-hover:bg-primary group-hover:text-primary-foreground flex size-10 items-center justify-center rounded-full transition-colors">
          <Plus className="size-5" aria-hidden />
        </span>
        <span className="mt-1 text-sm font-medium">Add a city</span>
        <span className="text-muted-foreground max-w-[24ch] text-xs leading-relaxed">
          Find the boundary, check the hazards, import the data.
        </span>
      </Link>
    </li>
  );
}

function EmptyAtlas() {
  return (
    <section className="grid justify-items-center gap-5 py-24 text-center">
      <FolderPlus className="text-muted-foreground size-9" aria-hidden />
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">No projects yet</h1>
        <p className="text-muted-foreground mx-auto mt-2 max-w-sm text-sm">
          Add a city to find its boundary, check the worst cases and import its buildings, streets and trees.
        </p>
      </div>
      <Button asChild size="lg">
        <Link to="/new">
          <Plus /> New city
        </Link>
      </Button>
    </section>
  );
}

// The centre of the boundary box as degrees and minutes, e.g. 39°25′ N 0°21′ W.
function formatSite(bbox: number[]): string {
  const [west, south, east, north] = bbox;
  const lat = (south + north) / 2;
  const lon = (west + east) / 2;
  return `${degrees(lat, "N", "S")} ${degrees(lon, "E", "W")}`;
}

function degrees(value: number, positive: string, negative: string): string {
  const whole = Math.floor(Math.abs(value));
  const minutes = Math.round((Math.abs(value) - whole) * 60);
  const suffix = value >= 0 ? positive : negative;
  return minutes === 60 ? `${whole + 1}°00′ ${suffix}` : `${whole}°${String(minutes).padStart(2, "0")}′ ${suffix}`;
}
