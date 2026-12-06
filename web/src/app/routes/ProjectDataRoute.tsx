import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowUpRight, ChevronRight, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api } from "../api/client";
import { keys, useProject, useReceipts } from "../api/hooks";
import { useSaveCityReadiness, useSaveCityRun, type BandStats, type LayerInspection } from "../api/saveCity";
import type { ImportDataset, InventoryItem, ProjectAsset, Receipt } from "../api/types";
import { AgreementBox } from "./project/AgreementBox";
import { inventoryPreview, labelForStatus, projectTwinPath, receiptAnchor, searchTerms } from "./project/saveCityPresentation";

function ReceiptLinks({ ids }: { ids?: string[] }) {
  if (!ids?.length) return <span className="text-muted-foreground">Receipt unavailable</span>;
  return (
    <span className="flex flex-wrap gap-x-3 gap-y-1">
      {[...new Set(ids)].map((id) => (
        <Link key={id} to={{ hash: receiptAnchor(id) }} className="text-primary break-all underline underline-offset-2">
          {id}
        </Link>
      ))}
    </span>
  );
}

function ReceiptDialog({ receipts, loading }: { receipts: Receipt[]; loading: boolean }) {
  const location = useLocation();
  const { hash } = location;
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const path = `/projects/${encodeURIComponent(id)}/data`;
  const receipt = receipts.find((item) => `#${receiptAnchor(item.call_id)}` === hash);
  const open = hash.startsWith("#receipt-");
  return (
    <Dialog open={open} onOpenChange={(next) => { if (!next) void navigate(path, { replace: true, preventScrollReset: true }); }}>
      {open ? <DialogContent showCloseButton={false}>
        <DialogHeader>
          <DialogTitle>{receipt?.tool ?? "Source receipt"}</DialogTitle>
          <DialogDescription className="break-all">
            {receipt?.call_id ?? hash.slice("#receipt-".length)}
          </DialogDescription>
        </DialogHeader>
        {receipt ? (
          <div className="grid gap-2 text-sm">
            <p>{receipt.summary ?? "No summary recorded."}</p>
            <p className="text-muted-foreground">{receipt.data_version ?? "Source version unknown"}{receipt.ts_utc ? ` · ${receipt.ts_utc}` : ""}</p>
          </div>
        ) : <p role="status">{loading ? "Loading receipt…" : "Receipt details unavailable for this project."}</p>}
        <Button asChild variant="outline" className="justify-self-end"><Link to={path} replace preventScrollReset>Close</Link></Button>
      </DialogContent> : null}
    </Dialog>
  );
}

const describeBounds = (extent: number[] | null | undefined) =>
  extent?.length === 4 ? `Bounds ${extent.map((value) => value.toFixed(4)).join(", ")}` : "Coverage unknown";

function VectorFields({ layer, inspection }: { layer: string; inspection?: LayerInspection }) {
  if (!inspection) return <p className="text-muted-foreground">Coverage and fields unreported for {layer}.</p>;
  const fields = Object.entries(inspection.field_counts).sort(([a], [b]) => a.localeCompare(b));
  const count = inspection.feature_count;
  return (
    <div className="grid gap-1">
      <p className="font-medium break-all">{layer}</p>
      <p className="text-muted-foreground">
        {count == null ? "Feature count unknown" : `${count.toLocaleString()} features`}
        {inspection.usable_features != null ? ` · ${inspection.usable_features.toLocaleString()} usable` : ""}
        {inspection.geometry_types.length ? ` · ${inspection.geometry_types.join(", ")}` : ""}
      </p>
      <p className="text-muted-foreground">{describeBounds(inspection.extent)}</p>
      {fields.length ? (
        <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1">
          {fields.map(([field, populated]) => (
            <div key={field} className="contents">
              <dt className="break-all">{field}</dt>
              <dd className="text-muted-foreground tabular-nums">{populated.toLocaleString()}{count != null ? ` / ${count.toLocaleString()}` : ""} populated</dd>
            </div>
          ))}
        </dl>
      ) : <p className="text-muted-foreground">Field coverage unreported.</p>}
    </div>
  );
}

function AssetMetadata({ asset }: { asset: ProjectAsset & { band_stats?: Record<string, BandStats> } }) {
  const { bands, cell_m: cell, extent, crs, width, height, nodata } = asset.meta;
  return (
    <div className="grid gap-1">
      <p className="font-medium">{asset.title}</p>
      <p className="text-muted-foreground">
        {cell != null ? `${cell} m cells` : "Resolution unknown"}
        {width && height ? ` · ${width} × ${height} cells` : ""}
        {crs ? ` · ${crs}` : ""}
      </p>
      <p className="text-muted-foreground">
        {describeBounds(extent ? [extent.west, extent.south, extent.east, extent.north] : null)}
      </p>
      {bands?.length ? (
        <ul className="grid gap-1">
          {bands.map((band, index) => (
            <li key={`${band.layer}:${index}`}>
              <span className="break-all">{band.layer}</span>{" "}
              <span className="text-muted-foreground">({[band.unit ?? "unit unknown", band.aggregation].filter(Boolean).join(", ")})</span>
              {(() => {
                const stats = asset.band_stats?.[band.layer];
                return <p className="text-muted-foreground">
                  {stats?.status === "measured"
                    ? `${stats.valid_cells?.toLocaleString() ?? "Unknown"} valid · ${stats.zero_cells?.toLocaleString() ?? "unknown"} zero · ${stats.no_data_cells?.toLocaleString() ?? "unknown"} no data`
                    : "No-data coverage unknown"}
                </p>;
              })()}
            </li>
          ))}
        </ul>
      ) : <p className="text-muted-foreground">Bands or fields unreported.</p>}
      {asset.kind === "grid" ? <p className="text-muted-foreground">No-data value {nodata ?? "unknown"}.</p> : null}
      <a href={asset.href} className="text-primary w-fit underline underline-offset-2">Open stored asset</a>
    </div>
  );
}

function InventoryEntry({ item, project, assets, layerInspection, revision, version, catalogueMatches }: {
  item: InventoryItem;
  project: string;
  assets: Map<string, ProjectAsset & { band_stats?: Record<string, BandStats> }>;
  layerInspection?: Record<string, LayerInspection>;
  revision: number | null;
  version: string | null;
  catalogueMatches: ImportDataset[];
}) {
  const preview = inventoryPreview(project, item);
  const title = item.key === "population" ? "Population grid" : item.title;
  const types = [...new Set(item.sources.filter((source) => source.kind !== "unknown").map((source) => source.kind === "derived" ? "Derived" : "Source data"))];
  return (
    <Collapsible className="border-b last:border-0">
      <CollapsibleTrigger className="group focus-visible:ring-ring flex w-full cursor-pointer items-center gap-3 rounded-md py-3 text-left outline-none focus-visible:ring-2">
        <ChevronRight className="text-muted-foreground size-4 shrink-0 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
        <span className="min-w-0 flex-1 font-medium">{title}</span>
        <span className="flex shrink-0 flex-wrap gap-1">
          <Badge variant={item.status === "available" ? "secondary" : "outline"}>{labelForStatus(item.status)}</Badge>
          {catalogueMatches.some((match) => match.status !== "imported") ? <Badge variant="outline">Catalogue match</Badge> : null}
        </span>
      </CollapsibleTrigger>
      <CollapsibleContent className="text-sm grid gap-4 pb-4 pl-7">
        {item.summary ? <p>{item.summary}</p> : null}
        {catalogueMatches.length ? (
          <ul className="grid gap-1">
            {catalogueMatches.map((match) => (
              <li key={match.id}>
                <a href={match.url ?? undefined} className="text-primary underline underline-offset-2">
                  {match.title} catalogue record
                </a>
                {match.source ? <span className="text-muted-foreground"> · {match.source}</span> : null}
              </li>
            ))}
          </ul>
        ) : null}
        <p className="text-muted-foreground">
          {[types.join(" / "), revision != null ? `Revision ${revision}` : "Revision unknown", version ?? "Source version unknown"].filter(Boolean).join(" · ")}
        </p>
        {item.details.length ? (
          <ul className="text-muted-foreground grid gap-1">
            {item.details.map((detail) => <li key={detail}>{detail}</li>)}
          </ul>
        ) : <p className="text-muted-foreground">Coverage and scale unreported.</p>}
        {item.sources.length ? item.sources.map((source, index) => (
          <div key={`${source.label}:${index}`} className="grid gap-1">
            <p>
              <span className="font-medium">{source.label}</span>{" "}
              <span className="text-muted-foreground">{[source.license, source.attribution].filter(Boolean).join(" · ") || "· Attribution unreported"}</span>
            </p>
            <ReceiptLinks ids={source.call_ids} />
          </div>
        )) : <p className="text-muted-foreground">Stored provenance unreported.</p>}
        {item.asset_keys.map((key) => {
          const asset = assets.get(key);
          return asset ? <AssetMetadata key={key} asset={asset} /> : null;
        })}
        {item.layer_keys.map((layer) => <VectorFields key={layer} layer={layer} inspection={layerInspection?.[layer]} />)}
        {item.layer_keys.length === 0 && item.asset_keys.length === 0 ? <p className="text-muted-foreground">Field and band metadata unreported.</p> : null}
        {(item.comparisons ?? []).map((comparison) => <AgreementBox key={comparison.key} comparison={comparison} />)}
        {preview ? <Button asChild variant="outline" size="sm" className="w-fit"><Link to={preview}>Open in twin <ArrowUpRight /></Link></Button> : null}
      </CollapsibleContent>
    </Collapsible>
  );
}

export function ProjectDataRoute() {
  const { id = "" } = useParams();
  const project = useProject(id);
  const revision = project.data?.revision ?? null;
  const [filter, setFilter] = useState("");
  const inventory = useQuery({ queryKey: [...keys.inventory(id), revision], queryFn: () => api.getInventory(id), enabled: project.isSuccess });
  const layers = useQuery({ queryKey: [...keys.layers(id), revision], queryFn: () => api.listLayers(id), enabled: revision != null });
  const assets = useQuery({ queryKey: ["projects", id, "assets", revision], queryFn: () => api.listAssets(id), enabled: revision != null });
  const receipts = useReceipts(id, project.isSuccess);
  const readiness = useSaveCityReadiness(id, revision);
  const run = useSaveCityRun(id, revision != null);
  const report = readiness.data?.revision === revision ? readiness.data : null;
  const baseline = report?.inventory ?? (inventory.data?.revision === revision ? inventory.data : undefined);
  const jobs = useQuery({
    queryKey: ["projects", id, "jobs", revision],
    queryFn: () => api.listJobs(id),
    enabled: revision != null && baseline?.source === "postgis",
  });
  const matches = new Map<string, ImportDataset>();
  const importJob = jobs.data?.jobs.find((job) => job.kind === "import" && job.revision === revision && job.state === "succeeded");
  for (const dataset of importJob?.import_progress?.datasets ?? []) {
    if (dataset.url) matches.set(dataset.id, dataset);
  }
  const assetMap = useMemo(() => {
    const map = new Map<string, ProjectAsset & { band_stats?: Record<string, BandStats> }>();
    if (!report?.assets) for (const asset of assets.data?.assets ?? []) map.set(asset.key, asset);
    for (const asset of Object.values(report?.assets ?? {})) {
      if (!map.has(asset.key)) map.set(asset.key, {
        ...asset,
        href: `/api/v1/projects/${encodeURIComponent(id)}/assets/${encodeURIComponent(asset.key)}?v=${encodeURIComponent(asset.sha256)}`,
      });
    }
    return map;
  }, [assets.data, id, report]);
  const topics = useMemo(() => {
    const current = baseline?.topics ?? [];
    const known = current.flatMap((topic) => topic.items);
    const layerKeys = new Set(known.flatMap((item) => item.layer_keys));
    const assetKeys = new Set(known.flatMap((item) => item.asset_keys));
    const additional: InventoryItem[] = [];
    for (const layer of report?.layers ? Object.values(report.layers) : (layers.data?.layers ?? [])) {
      if (layerKeys.has(layer.key) || !layer.available) continue;
      additional.push({
        key: `layer:${layer.key}`, title: layer.title, status: "available", summary: layer.key,
        details: [], sources: [{ label: "Layer provenance", kind: "unknown", license: null, attribution: null, call_ids: layer.receipt_ids }],
        layer_keys: [layer.key], asset_keys: [], bytes: null,
      });
    }
    for (const asset of assetMap.values()) {
      if (assetKeys.has(asset.key) || asset.kind === "thumbnail" || asset.key === "thumbnail") continue;
      additional.push({
        key: `asset:${asset.key}`, title: asset.title, status: "available", summary: asset.key,
        details: [asset.media_type], sources: [{ label: "Asset provenance", kind: "unknown", license: null, attribution: null, call_ids: asset.receipt_ids }],
        layer_keys: [], asset_keys: [asset.key], bytes: asset.bytes,
      });
    }
    return additional.length ? [...current, { key: "additional", title: "Additional layers and assets", items: additional }] : current;
  }, [baseline, layers.data, assetMap, report]);
  const itemsByDataset = new Map<string, InventoryItem>();
  for (const topic of topics) {
    for (const item of topic.items) {
      for (const datasetId of item.dataset_ids ?? []) itemsByDataset.set(datasetId, item);
    }
  }
  const matchesFor = (item: InventoryItem) => (item.dataset_ids ?? []).flatMap((datasetId) => matches.get(datasetId) ?? []);
  const term = filter.trim().toLowerCase();
  const shown = topics.map((topic) => ({
    ...topic,
    items: topic.items.filter((item) => {
      const catalogueMatches = matchesFor(item);
      if (!term) return !topic.key.startsWith("dataset:") || item.status !== "missing" || catalogueMatches.length > 0;
      return [
        topic.title, item.title, item.key, item.summary, searchTerms[item.key],
        ...(item.dataset_ids ?? []),
        ...item.sources.map((source) => source.label),
        ...catalogueMatches.map((match) => match.source),
      ].join(" ").toLowerCase().includes(term);
    }),
  })).filter((topic) => topic.items.length);
  const manifest = run.data?.manifest;
  const canPlay = !!manifest?.scenes.length;
  const replay = new URLSearchParams({ changes: "play" });
  if (run.data) {
    replay.set("save_city_run", run.data.id);
    replay.set("save_city_baseline", String(run.data.baseline_revision));
  }
  return (
    <div className="grid gap-7">
      <header className="grid gap-3 border-b pb-6">
        <Button asChild variant="ghost" size="sm" className="-ml-2 w-fit"><Link to={projectTwinPath(id)}><ArrowLeft /> Back to twin</Link></Button>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold tracking-tight">Data overview</h1>
            <p className="text-muted-foreground mt-1">{project.data?.name ?? id}{revision != null ? ` · Baseline revision ${revision}` : ""}</p>
          </div>
          {baseline?.data_version ? <Badge variant="outline">{baseline.data_version}</Badge> : null}
        </div>
      </header>
      {project.isError ? <p role="alert">{project.error.message}</p> : null}
      {project.isPending ? <p role="status">Loading project…</p> : null}
      {project.isSuccess && revision == null ? <p role="status">This project has no imported baseline.</p> : null}
      {revision != null ? (
        <div className="grid items-start gap-7 md:grid-cols-[minmax(0,1fr)_minmax(16rem,0.65fr)]">
          <section aria-labelledby="datasets-heading" className="grid min-w-0 gap-4">
            <h2 id="datasets-heading" tabIndex={-1} className="text-xl font-semibold tracking-tight">Baseline datasets</h2>
            <div className="relative">
              <Search className="text-muted-foreground absolute top-2.5 left-3 size-4" aria-hidden />
              <Input type="search" aria-label="Search datasets" placeholder="Search datasets" value={filter} onChange={(event) => setFilter(event.target.value)} className="pl-9" />
            </div>
            {inventory.isPending && !baseline ? <p role="status">Loading datasets…</p> : null}
            {inventory.isError && !baseline ? <p role="alert">Could not load the baseline inventory.</p> : null}
            {(layers.isError || assets.isError) && baseline ? <p role="status">Some additional layers or assets could not be loaded.</p> : null}
            {baseline && shown.length === 0 ? <p role="status">No datasets match your filter.</p> : null}
            {shown.map((topic) => (
              <Card key={topic.key} className="gap-2 py-4">
                <CardHeader><CardTitle>{topic.title}</CardTitle></CardHeader>
                <CardContent>
                  {topic.items.map((item) => <InventoryEntry key={item.key} item={item} project={id} assets={assetMap} layerInspection={report?.layers} revision={revision} version={baseline?.data_version ?? null} catalogueMatches={matchesFor(item)} />)}
                </CardContent>
              </Card>
            ))}
          </section>
          <aside className="grid min-w-0 gap-4">
            <Card>
              <CardHeader>
                <CardTitle>What this data supports</CardTitle>
                <CardDescription>Planning checks for baseline revision {revision}.</CardDescription>
              </CardHeader>
              <CardContent>
                {readiness.isPending ? <p role="status">Checking the stored data…</p> : null}
                {readiness.isError || (readiness.isSuccess && !report) ? <p role="status">Readiness is unavailable for this revision.</p> : null}
                <ul className="divide-y">
                  {report?.steps.map((step) => (
                    <li key={step.key} className="grid gap-1.5 py-3 text-sm first:pt-0 last:pb-0">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <p className="font-medium">{step.label}</p>
                        <Badge variant="outline">{labelForStatus(step.status)}</Badge>
                      </div>
                      {step.reason ? <p className="text-muted-foreground">{step.reason}</p> : null}
                      {step.dataset_ids?.length ? (
                        <div className="flex flex-wrap gap-x-3 gap-y-1">
                          {[...new Set(step.dataset_ids.flatMap((datasetId) => itemsByDataset.get(datasetId) ?? []))].map((item) => (
                            <a key={item.key} href="#datasets-heading" onClick={() => setFilter(item.title)} className="text-primary underline underline-offset-2">
                              {item.title}
                            </a>
                          ))}
                        </div>
                      ) : null}
                      {step.outputs?.length ? <p className="text-muted-foreground">Supported outputs · {step.outputs.join(", ")}</p> : null}
                      {step.receipt_ids?.length ? <ReceiptLinks ids={step.receipt_ids} /> : null}
                    </li>
                  ))}
                </ul>
              </CardContent>
            </Card>
            {run.data ? (
              <Card>
                <CardHeader>
                  <CardTitle>Proposal evidence</CardTitle>
                  <CardDescription>Based on revision {run.data.baseline_revision} · {labelForStatus(run.data.status)}</CardDescription>
                </CardHeader>
                <CardContent className="grid gap-4">
                  {manifest?.warnings?.map((warning) => <p key={warning} className="text-muted-foreground text-sm">{warning}</p>)}
                  {run.data.comparison ? (
                    <section className="grid gap-3 text-sm" aria-label="Draft comparison">
                      <div>
                        <h2 className="font-medium">Draft comparison</h2>
                        <p className="text-muted-foreground">{run.data.comparison.decision}</p>
                      </div>
                      <ol className="list-decimal space-y-1 pl-5 text-muted-foreground">
                        {run.data.comparison.priorities.map((priority) => <li key={priority}>{priority}</li>)}
                      </ol>
                      <ul className="divide-y">
                        {run.data.comparison.candidates.map((candidate) => (
                          <li key={candidate.id} className="grid gap-1 py-3">
                            <p className="font-medium">
                              {candidate.label}
                              {candidate.id === run.data?.comparison?.selected ? " · Selected" : ""}
                              {candidate.status === "partial" ? " · Partial" : candidate.status === "rejected" ? " · Rejected" : ""}
                            </p>
                            {candidate.reason ? <p className="text-muted-foreground">{candidate.reason}</p> : null}
                            <dl className="grid grid-cols-[1fr_auto] gap-x-3 gap-y-1">
                              {Object.entries({
                                unplaced_residents: "Residents left unplaced",
                                unknown_residents: "Residents with unknown hazard coverage",
                                residents_connected: "Residents connected in modeled flood",
                                residents_with_flood_park_access: "Residents with park access in modeled flood",
                                residents_with_park_access: "Residents with modeled park access",
                                mean_move_m: "Mean move distance",
                                crossing_exposed_m: "Crossing length exposed to modeled flood",
                              }).map(([key, label]) => (
                                <div key={key} className="contents">
                                  <dt className="text-muted-foreground">{label}</dt>
                                  <dd className="text-right font-mono">
                                    {candidate.metrics[key] == null ? "Unavailable" :
                                      `${Math.round(candidate.metrics[key]).toLocaleString()}${key.endsWith("_m") ? " m" : ""}`}
                                  </dd>
                                </div>
                              ))}
                            </dl>
                            {candidate.receipt_ids.length ? <ReceiptLinks ids={candidate.receipt_ids} /> : null}
                          </li>
                        ))}
                      </ul>
                    </section>
                  ) : null}
                  {manifest?.scenes.map((scene) => (
                    <section key={scene.id} className="grid gap-1 text-sm">
                      <p className="font-medium">{scene.title}</p>
                      <p className="text-muted-foreground">{scene.caption}</p>
                      {scene.receipt_ids.length ? <ReceiptLinks ids={scene.receipt_ids} /> : null}
                    </section>
                  ))}
                  {run.data.steps.length ? (
                    <details className="text-sm">
                      <summary className="cursor-pointer font-medium">Run steps</summary>
                      <ul className="mt-3 grid gap-2">
                        {run.data.steps.map((step) => (
                          <li key={step.key}>
                            <p>{step.label} · {labelForStatus(step.status)}</p>
                            {step.reason ? <p className="text-muted-foreground">{step.reason}</p> : null}
                            {step.receipt_ids?.length ? <ReceiptLinks ids={step.receipt_ids} /> : null}
                          </li>
                        ))}
                      </ul>
                    </details>
                  ) : null}
                  {run.data.error ? <p className="text-muted-foreground text-sm">{run.data.error}</p> : null}
                  {canPlay ? <Button asChild variant="outline" className="w-fit"><Link to={`${projectTwinPath(id)}?${replay}`}>Play changes <ArrowUpRight /></Link></Button> : null}
                </CardContent>
              </Card>
            ) : null}
          </aside>
        </div>
      ) : null}
      <ReceiptDialog receipts={receipts.data?.receipts ?? []} loading={receipts.isFetching} />
    </div>
  );
}
