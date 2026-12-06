import { Check, ChevronRight, Database, Download, Globe, MapPin, Search } from "lucide-react";
import { useId, useState } from "react";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Progress } from "@/components/ui/progress";
import type { CityBoundary, ImportDataset, ProjectDetail } from "../../api/types";

const PHASES = [
  { key: "discovery", label: "Find data sources", count: "checked", icon: Globe },
  { key: "download", label: "Download datasets", count: "processed", icon: Download },
  { key: "ingest", label: "Import into the city", count: "stages", icon: Database },
] as const;

const datasetStatus: Record<ImportDataset["status"], string> = {
  planned: "Source selected",
  candidate: "Catalogue link only",
  unavailable: "No usable source",
  downloading: "Downloading",
  downloaded: "Downloaded",
  imported: "Imported",
  skipped: "Skipped",
};

function boundaryFrame(boundary: CityBoundary | undefined | null, bbox: number[] | undefined | null) {
  const fallback = bbox?.length === 4
    ? [[[bbox[0], bbox[1]], [bbox[2], bbox[1]], [bbox[2], bbox[3]], [bbox[0], bbox[3]]]]
    : [];
  const rings = (boundary?.type === "Polygon" ? boundary.coordinates
    : boundary?.type === "MultiPolygon" ? boundary.coordinates.flat() : fallback)
    .map((ring) => ring.filter(([lon, lat]) => Number.isFinite(lon) && Number.isFinite(lat)))
    .filter((ring) => ring.length >= 3);
  if (!rings.length) return null;
  const [lon, lat] = rings[0][0];
  const aspect = Math.max(0.05, Math.cos(lat * Math.PI / 180));
  // Work in local angular coordinates so a boundary crossing 180° stays contiguous.
  const projectPoint = ([x, y]: number[]) => [(((x - lon + 540) % 360) - 180) * aspect, -y];
  const points = rings.map((ring) => ring.map(projectPoint));
  const [left, top, right, bottom] = points.flat().reduce(
    ([l, t, r, b], [x, y]) => [Math.min(l, x), Math.min(t, y), Math.max(r, x), Math.max(b, y)],
    [Infinity, Infinity, -Infinity, -Infinity],
  );
  if (right <= left || bottom <= top) return null;
  const scale = Math.min(330 / (right - left), 220 / (bottom - top));
  function path(ring: number[][], closed = false) {
    const shifted = ring.map(projectPoint);
    return shifted.map(([x, y], index) =>
      `${index ? "L" : "M"}${(240 + (x - (left + right) / 2) * scale).toFixed(2)} ${(144 + (y - (top + bottom) / 2) * scale).toFixed(2)}`,
    ).join(" ") + (closed ? " Z" : "");
  }
  return { outline: rings.map((ring) => path(ring, true)).join(" "), path };
}

function BoundaryPreview({ project }: { project: ProjectDetail }) {
  const frame = boundaryFrame(project.boundary_preview, project.place?.bbox);
  const lines = project.latest_job?.import_progress?.preview_lines;
  const clipId = useId();
  return (
    <div className="bg-muted/40 border-border relative grid min-h-52 place-items-center overflow-hidden border-t lg:border-t-0 lg:border-l">
      {frame ? (
        <>
          <svg role="img" aria-label={`${project.name} boundary`} viewBox="0 0 480 288" className="h-full min-h-52 w-full">
            <path className="stroke-border fill-none" d="M0 48h480M0 96h480M0 144h480M0 192h480M0 240h480M48 0v288M96 0v288M144 0v288M192 0v288M240 0v288M288 0v288M336 0v288M384 0v288M432 0v288" />
            <defs><clipPath id={clipId}><path d={frame.outline} clipRule="evenodd" /></clipPath></defs>
            <path d={frame.outline} fillRule="evenodd" className="fill-info/10" />
            <g clipPath={`url(#${clipId})`} fill="none" strokeLinecap="round" strokeLinejoin="round">
              {lines?.["features.roads"]?.length ? (
                <path d={lines["features.roads"].map((line) => frame.path(line)).join(" ")}
                  className="stroke-muted-foreground/65 stroke-[0.7]" />
              ) : null}
              {lines?.["features.waterways"]?.length ? (
                <path d={lines["features.waterways"].map((line) => frame.path(line)).join(" ")}
                  className="stroke-info/70 stroke-[1.15]" />
              ) : null}
            </g>
            <path d={frame.outline} className="fill-none stroke-info stroke-[1.5]" strokeLinejoin="round" />
          </svg>
          <span className="material absolute top-3 left-3 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium">
            <MapPin className="size-3" aria-hidden />
            {project.boundary_preview ? "Project boundary" : "Approximate extent"}
          </span>
        </>
      ) : (
        <p className="text-muted-foreground flex items-center gap-2 p-5 text-sm">
          <MapPin className="size-4 shrink-0" aria-hidden /> Boundary preview appears once the city is located.
        </p>
      )}
    </div>
  );
}

export function CityImportProgress({ project }: { project: ProjectDetail }) {
  const [filter, setFilter] = useState("");
  const job = project.latest_job;
  const report = job?.import_progress;
  const phase = report?.phase ?? (project.status === "locating" || job?.state === "queued" ? "discovery" : "download");
  const current = phase === "complete" ? PHASES.length : PHASES.findIndex((item) => item.key === phase);
  const phaseLabel = PHASES[current];
  const total = report?.total ?? 0;
  const completed = report?.completed ?? 0;
  const failed = job?.state === "failed";
  const action = job?.step === "find_place" ? "Finding the city boundary"
    : job?.step === "check_city" ? "Checking the city boundary"
    : job?.step ?? (job?.state === "queued" ? "Waiting for the import worker" : "Preparing city data");
  const rows = report?.datasets ?? [];
  const query = filter.trim().toLowerCase();
  const categories = new Map<string, ImportDataset[]>();
  for (const row of rows) {
    if (![row.title, row.category, row.source].some((value) => value?.toLowerCase().includes(query))) continue;
    const bucket = categories.get(row.category);
    if (bucket) bucket.push(row);
    else categories.set(row.category, [row]);
  }

  return (
    <div className="grid gap-5">
      <Card className="grid grid-cols-1 gap-0 overflow-hidden py-0 lg:grid-cols-[1fr_1fr]">
        <div className="grid content-start gap-4 p-5 sm:p-6">
          <ol aria-label="Setup stages" className="grid gap-1">
            {PHASES.map(({ key, label, icon: Icon }, index) => (
              <li key={key} aria-current={index === current ? "step" : undefined}
                className={`grid grid-cols-[auto_1fr_auto] items-center gap-2 rounded-lg p-2 text-sm ${index === current ? "bg-info/10 text-info" : ""}`}>
                <span className="border-border grid size-7 place-items-center rounded-full border">
                  {index < current ? <Check className="text-success size-4" aria-hidden /> : <Icon className="size-3.5" aria-hidden />}
                </span>
                <span className="font-medium">{label}</span>
                <span className="text-muted-foreground text-xs">
                  {index < current ? "Complete" : index === current ? failed ? "Stopped" : job?.state === "queued" ? "Queued" : "In progress" : "Waiting"}
                </span>
              </li>
            ))}
          </ol>
          <div className="border-border grid min-w-0 gap-2.5 border-t pt-4">
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <p className="font-medium" role="status">{action}</p>
              {total > 0 && <span className="text-muted-foreground font-mono text-xs">{completed} / {total} {phaseLabel?.count}</span>}
            </div>
            {total > 0 && <Progress aria-label="Current stage progress" value={Math.min(100, 100 * completed / total)} />}
            {job?.message && <p className="text-muted-foreground break-words text-xs" aria-live="polite">{job.message}</p>}
          </div>
        </div>
        <BoundaryPreview project={project} />
      </Card>
      {rows.length > 0 && (
        <Card className="gap-0 overflow-hidden py-0" aria-labelledby="city-checklist">
          <div className="border-border flex flex-wrap items-center justify-between gap-3 border-b px-5 py-4">
            <div>
              <h2 id="city-checklist" className="font-semibold tracking-tight">City data checklist</h2>
              <p className="text-muted-foreground text-xs">{rows.length} data types</p>
            </div>
            <label className="relative block w-full sm:w-56">
              <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2" aria-hidden />
              <Input type="search" aria-label="Find a data type" placeholder="Find a data type"
                className="pl-8" value={filter} onChange={(event) => setFilter(event.target.value)} />
            </label>
          </div>
          <div className="grid items-start sm:grid-cols-2">
            {[...categories].map(([category, datasets]) => (
              <details className="border-border group border-b sm:odd:border-r" key={category} open={query ? true : undefined}>
                <summary className="hover:bg-muted/45 flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm font-medium [&::-webkit-details-marker]:hidden">
                  <ChevronRight className="text-muted-foreground size-4 shrink-0 motion-safe:transition-transform group-open:rotate-90" aria-hidden />
                  {category}
                  <span className="text-muted-foreground ml-auto shrink-0 rounded-full border px-2 py-0.5 font-mono text-[10px]">
                    {datasets.filter((row) => !["skipped", "unavailable", "candidate"].includes(row.status)).length} / {datasets.length}
                  </span>
                </summary>
                <ul className="divide-border mx-4 divide-y px-1 pb-2 text-xs">
                  {datasets.map((row) => (
                    <li className="grid grid-cols-[1fr_auto] items-start gap-2 py-2" key={row.id}>
                      <div className="min-w-0">
                        <p className="break-words font-medium">{row.title}</p>
                        {row.url ? <a className="text-info break-words underline" href={row.url} target="_blank" rel="noreferrer">{row.source ?? "Open catalogue record"}</a>
                          : row.source ? <p className="text-muted-foreground break-words">{row.source}</p> : null}
                      </div>
                      <span className={row.status === "imported" ? "text-success" : "text-muted-foreground"}>{datasetStatus[row.status]}</span>
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </div>
          {!categories.size && <p className="text-muted-foreground px-5 py-4 text-sm">No matching data types.</p>}
          {!!report?.catalogues.length && (
            <details className="px-5 py-3 text-xs">
              <summary className="cursor-pointer font-medium">Public catalogues for this region</summary>
              <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
                {report.catalogues.map(({ title, url }) => (
                  <li key={url}><a className="text-info underline" href={url} target="_blank" rel="noreferrer">{title}</a></li>
                ))}
              </ul>
            </details>
          )}
        </Card>
      )}
    </div>
  );
}
