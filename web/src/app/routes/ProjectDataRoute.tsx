import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Progress } from "@/components/ui/progress";
import { api } from "../api/client";
import { keys, useProject, useReceipts } from "../api/hooks";
import { useSaveCityReadiness, useSaveCityRun, type BandStats, type LayerInspection } from "../api/saveCity";
import type { ImportDataset, InventoryItem, ProjectAsset, Receipt } from "../api/types";
import { AgreementBox } from "./project/AgreementBox";
import {
  CategoryDialog, CategoryTiles, VerifiedMark, isCovered, stateFromItem, stateFromJob, type CategoryTile, type DatasetRow,
} from "./project/DataCategories";
import { inventoryPreview, labelForStatus, projectTwinPath } from "./project/saveCityPresentation";

/** The receipts behind a verified check mark: tool, what it returned, source version and time. */
function ReceiptsDialog({ ids, receipts, onClose }: { ids: string[]; receipts: Receipt[]; onClose: () => void }) {
  const shown = ids.flatMap((id) => receipts.find((receipt) => receipt.call_id === id) ?? []);
  return (
    <Dialog open={ids.length > 0} onOpenChange={(open) => { if (!open) onClose(); }}>
      {ids.length ? (
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>{shown.length === 1 ? "Receipt" : `${shown.length} receipts`}</DialogTitle>
            <DialogDescription>The recorded calls that this data comes from.</DialogDescription>
          </DialogHeader>
          <ul className="grid gap-3">
            {shown.map((receipt) => (
              <li key={receipt.call_id} className="bg-muted/50 grid gap-1 rounded-lg p-3 text-sm">
                <p className="font-medium">{receipt.tool}</p>
                <p>{receipt.summary ?? "No summary recorded."}</p>
                <p className="text-muted-foreground text-xs">
                  {[receipt.data_version, receipt.ts_utc ? new Date(receipt.ts_utc).toLocaleString() : null].filter(Boolean).join(" · ") || "Source version unknown"}
                </p>
                <p className="text-muted-foreground font-mono text-[11px]">Call {receipt.call_id}</p>
              </li>
            ))}
          </ul>
        </DialogContent>
      ) : null}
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

type Asset = ProjectAsset & { band_stats?: Record<string, BandStats> };

/** What a stored dataset holds: sources with licence, coverage, fields and bands, and a link into the twin. */
function DatasetDetails({ item, project, assets, layerInspection }: {
  item: InventoryItem;
  project: string;
  assets: Map<string, Asset>;
  layerInspection?: Record<string, LayerInspection>;
}) {
  const preview = inventoryPreview(project, item);
  const sources = item.sources.filter((source) => source.kind !== "unknown");
  return (
    <>
      {item.details.length ? (
        <ul className="text-muted-foreground grid gap-1">{item.details.map((detail) => <li key={detail}>{detail}</li>)}</ul>
      ) : null}
      {sources.length ? (
        <ul className="grid gap-1">
          {sources.map((source, index) => (
            <li key={`${source.label}:${index}`}>
              <span className="font-medium">{source.label}</span>
              {source.license || source.attribution ? (
                <span className="text-muted-foreground"> · {[source.license, source.attribution].filter(Boolean).join(" · ")}</span>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
      {item.asset_keys.map((key) => {
        const asset = assets.get(key);
        return asset ? <AssetMetadata key={key} asset={asset} /> : null;
      })}
      {item.layer_keys.map((layer) => <VectorFields key={layer} layer={layer} inspection={layerInspection?.[layer]} />)}
      {(item.comparisons ?? []).map((comparison) => <AgreementBox key={comparison.key} comparison={comparison} />)}
      {preview ? <Button asChild variant="outline" size="sm" className="w-fit"><Link to={preview}>Open in twin <ArrowUpRight /></Link></Button> : null}
    </>
  );
}

const DERIVED = "derived";

export function ProjectDataRoute() {
  const { id = "" } = useParams();
  const project = useProject(id);
  const revision = project.data?.revision ?? null;
  const [params, setParams] = useSearchParams();
  const [receiptIds, setReceiptIds] = useState<string[]>([]);
  const inventory = useQuery({ queryKey: [...keys.inventory(id), revision], queryFn: () => api.getInventory(id), enabled: project.isSuccess });
  const layers = useQuery({ queryKey: [...keys.layers(id), revision], queryFn: () => api.listLayers(id), enabled: revision != null });
  const assets = useQuery({ queryKey: ["projects", id, "assets", revision], queryFn: () => api.listAssets(id), enabled: revision != null });
  const receipts = useReceipts(id, project.isSuccess);
  const readiness = useSaveCityReadiness(id, revision);
  const run = useSaveCityRun(id, revision != null);
  const report = readiness.data?.revision === revision ? readiness.data : null;
  const baseline = report?.inventory ?? (inventory.data?.revision === revision ? inventory.data : undefined);
  const categories = inventory.data?.categories ?? [];
  const jobs = useQuery({
    queryKey: ["projects", id, "jobs", revision],
    queryFn: () => api.listJobs(id),
    enabled: revision != null && baseline?.source === "postgis",
  });
  const importJob = jobs.data?.jobs.find((job) => job.kind === "import" && job.revision === revision && job.state === "succeeded");
  const known = useMemo(() => new Set((receipts.data?.receipts ?? []).map((receipt) => receipt.call_id)), [receipts.data]);
  const assetMap = useMemo(() => {
    const map = new Map<string, Asset>();
    if (!report?.assets) for (const asset of assets.data?.assets ?? []) map.set(asset.key, asset);
    for (const asset of Object.values(report?.assets ?? {})) {
      if (!map.has(asset.key)) map.set(asset.key, {
        ...asset,
        href: `/api/v1/projects/${encodeURIComponent(id)}/assets/${encodeURIComponent(asset.key)}?v=${encodeURIComponent(asset.sha256)}`,
      });
    }
    return map;
  }, [assets.data, id, report]);
  const tiles = useMemo<CategoryTile[]>(() => {
    const items = (baseline?.topics ?? []).flatMap((topic) => topic.items);
    const byDataset = new Map<string, InventoryItem>();
    for (const item of items) {
      for (const datasetId of item.dataset_ids ?? []) {
        const seen = byDataset.get(datasetId);
        if (!seen || (stateFromItem(item.status) && !stateFromItem(seen.status))) byDataset.set(datasetId, item);
      }
    }
    const matches = new Map<string, ImportDataset>((importJob?.import_progress?.datasets ?? []).map((dataset) => [dataset.id, dataset]));
    const out: CategoryTile[] = categories.map((category) => ({
      key: category.title,
      title: category.title,
      rows: category.dataset_ids.map((datasetId, index): DatasetRow => {
        const item = byDataset.get(datasetId);
        const match = matches.get(datasetId);
        const state = (item && stateFromItem(item.status)) ?? (match ? stateFromJob(match.status) : "not_found");
        return { id: datasetId, title: category.dataset_titles[index] ?? datasetId, state, item, match };
      }),
    }));
    // Analyses, the 3D city, the plan and stored layers outside the checklist.
    const derived: DatasetRow[] = items
      .filter((item) => !item.dataset_ids?.length)
      .map((item) => ({ id: item.key, title: item.title, state: stateFromItem(item.status) ?? "not_found", item }));
    const listedLayers = new Set(items.flatMap((item) => item.layer_keys));
    const listedAssets = new Set(items.flatMap((item) => item.asset_keys));
    for (const layer of report?.layers ? Object.values(report.layers) : (layers.data?.layers ?? [])) {
      if (listedLayers.has(layer.key) || !layer.available) continue;
      derived.push({ id: `layer:${layer.key}`, title: layer.title, state: "stored", item: {
        key: `layer:${layer.key}`, title: layer.title, status: "available", summary: null, details: [],
        sources: [{ kind: "unknown", label: "Layer", license: null, attribution: null, call_ids: layer.receipt_ids }],
        layer_keys: [layer.key], asset_keys: [], bytes: null,
      } });
    }
    for (const asset of assetMap.values()) {
      if (listedAssets.has(asset.key) || asset.kind === "thumbnail" || asset.key === "thumbnail") continue;
      derived.push({ id: `asset:${asset.key}`, title: asset.title, state: "stored", item: {
        key: `asset:${asset.key}`, title: asset.title, status: "available", summary: null, details: [],
        sources: [{ kind: "unknown", label: "Asset", license: null, attribution: null, call_ids: asset.receipt_ids }],
        layer_keys: [], asset_keys: [asset.key], bytes: asset.bytes,
      } });
    }
    if (derived.length) out.push({ key: DERIVED, title: "Analysis and 3D city", rows: derived, derived: true });
    return out;
  }, [baseline, categories, importJob, report, layers.data, assetMap]);
  const checklist = tiles.filter((tile) => !tile.derived).flatMap((tile) => tile.rows);
  const stored = checklist.filter((row) => isCovered(row.state)).length;
  const open = tiles.find((tile) => tile.key === params.get("category"));
  const openCategory = (key: string | null) => setParams((next) => {
    if (key) next.set("category", key); else next.delete("category");
    return next;
  }, { replace: true, preventScrollReset: true });
  const tileOf = (datasetId: string) => tiles.find((tile) => tile.rows.some((row) => row.id === datasetId || row.item?.dataset_ids?.includes(datasetId)));
  const manifest = run.data?.manifest;
  const canPlay = !!manifest?.scenes.length;
  const replay = new URLSearchParams({ changes: "play" });
  if (run.data) {
    replay.set("save_city_run", run.data.id);
    replay.set("save_city_baseline", String(run.data.baseline_revision));
  }
  return (
    <div className="grid gap-8">
      <header className="grid gap-4">
        <Button asChild variant="ghost" size="sm" className="-ml-2 w-fit"><Link to={projectTwinPath(id)}><ArrowLeft /> Back to twin</Link></Button>
        <div className="grid gap-1">
          <h1 className="text-3xl font-semibold tracking-tight">Data</h1>
          <p className="text-muted-foreground">{project.data?.name ?? id}</p>
        </div>
        {checklist.length ? (
          <div className="grid max-w-md gap-2">
            <p className="text-sm"><span className="font-semibold tabular-nums">{stored}</span> of <span className="tabular-nums">{checklist.length}</span> checklist datasets stored</p>
            <Progress value={(stored / checklist.length) * 100} className="h-1.5" aria-label={`${stored} of ${checklist.length} datasets stored`} />
          </div>
        ) : null}
      </header>
      {project.isError ? <p role="alert">{project.error.message}</p> : null}
      {project.isPending ? <p role="status">Loading project…</p> : null}
      {project.isSuccess && revision == null ? <p role="status">This project has no imported baseline.</p> : null}
      {revision != null ? (
        <>
          <section aria-labelledby="datasets-heading" className="grid gap-4">
            <h2 id="datasets-heading" className="sr-only">Datasets by category</h2>
            {inventory.isPending && !baseline ? <p role="status">Loading datasets…</p> : null}
            {inventory.isError && !baseline ? <p role="alert">Could not load the baseline inventory.</p> : null}
            <CategoryTiles tiles={tiles} onOpen={openCategory} />
          </section>
          <div className="grid gap-4">
            <Card>
              <CardHeader>
                <CardTitle>What this data supports</CardTitle>
                <CardDescription>Planning checks on the stored data.</CardDescription>
              </CardHeader>
              <CardContent>
                {readiness.isPending ? <p role="status">Checking the stored data…</p> : null}
                {readiness.isError || (readiness.isSuccess && !report) ? <p role="status" className="text-muted-foreground text-sm">Readiness is unavailable for this revision.</p> : null}
                <ul className="grid gap-x-8 md:grid-cols-2">
                  {report?.steps.map((step) => {
                    const linked = [...new Set((step.dataset_ids ?? []).flatMap((datasetId) => tileOf(datasetId) ?? []))];
                    return (
                      <li key={step.key} className="grid content-start gap-1.5 border-b py-3 text-sm">
                        <div className="flex items-center justify-between gap-2">
                          <p className="flex items-center gap-1.5 font-medium">
                            {step.label}
                            <VerifiedMark ids={step.receipt_ids ?? []} known={known} onOpen={setReceiptIds} />
                          </p>
                          <Badge variant="outline">{labelForStatus(step.status)}</Badge>
                        </div>
                        {step.reason ? <p className="text-muted-foreground">{step.reason}</p> : null}
                        {linked.length ? (
                          <div className="flex flex-wrap gap-1.5">
                            {linked.map((tile) => (
                              <Button key={tile.key} variant="secondary" size="sm" className="h-6 px-2 text-xs" onClick={() => openCategory(tile.key)}>{tile.title}</Button>
                            ))}
                          </div>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </CardContent>
            </Card>
            {run.data ? (
              <Card>
                <CardHeader>
                  <CardTitle>Proposal evidence</CardTitle>
                  <CardDescription>{labelForStatus(run.data.status)}</CardDescription>
                </CardHeader>
                <CardContent className="grid gap-4">
                  {manifest?.warnings?.map((warning) => <p key={warning} className="text-muted-foreground text-sm">{warning}</p>)}
                  {run.data.comparison ? (
                    <section className="grid gap-3 text-sm" aria-label="Draft comparison">
                      <div>
                        <h3 className="font-medium">Draft comparison</h3>
                        <p className="text-muted-foreground">{run.data.comparison.decision}</p>
                      </div>
                      <ul className="divide-y">
                        {run.data.comparison.candidates.map((candidate) => (
                          <li key={candidate.id} className="grid gap-1 py-3">
                            <p className="flex items-center gap-1.5 font-medium">
                              {candidate.label}
                              {candidate.id === run.data?.comparison?.selected ? <Badge variant="secondary">Selected</Badge> : null}
                              <VerifiedMark ids={candidate.receipt_ids} known={known} onOpen={setReceiptIds} />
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
                              }).filter(([key]) => candidate.metrics[key] != null).map(([key, label]) => (
                                <div key={key} className="contents">
                                  <dt className="text-muted-foreground">{label}</dt>
                                  <dd className="text-right tabular-nums">{Math.round(candidate.metrics[key] ?? 0).toLocaleString()}{key.endsWith("_m") ? " m" : ""}</dd>
                                </div>
                              ))}
                            </dl>
                          </li>
                        ))}
                      </ul>
                    </section>
                  ) : null}
                  {manifest?.scenes.map((scene) => (
                    <section key={scene.id} className="grid gap-1 text-sm">
                      <p className="flex items-center gap-1.5 font-medium">{scene.title}<VerifiedMark ids={scene.receipt_ids} known={known} onOpen={setReceiptIds} /></p>
                      <p className="text-muted-foreground">{scene.caption}</p>
                    </section>
                  ))}
                  {run.data.error ? <p className="text-muted-foreground text-sm">{run.data.error}</p> : null}
                  {canPlay ? <Button asChild variant="outline" className="w-fit"><Link to={`${projectTwinPath(id)}?${replay}`}>Play changes <ArrowUpRight /></Link></Button> : null}
                </CardContent>
              </Card>
            ) : null}
          </div>
        </>
      ) : null}
      <CategoryDialog
        tile={open}
        onClose={() => openCategory(null)}
        known={known}
        onReceipts={setReceiptIds}
        renderDetails={(row) => row.item ? <DatasetDetails item={row.item} project={id} assets={assetMap} layerInspection={report?.layers} /> : null}
      />
      <ReceiptsDialog ids={receiptIds} receipts={receipts.data?.receipts ?? []} onClose={() => setReceiptIds([])} />
    </div>
  );
}
