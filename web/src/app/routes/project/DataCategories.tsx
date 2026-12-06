import {
  Box, Building2, Check, ChevronRight, CloudLightning, Droplets, Factory, Hospital, Mountain, Route, TrainFront, Trees,
  Users, Waves, Zap, type LucideIcon,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Progress } from "@/components/ui/progress";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { ImportDataset, InventoryItem, InventorySource } from "../../api/types";

/** How far a dataset got for this project, in the words shown on the page. */
export type DatasetState = "stored" | "partial" | "catalogue" | "in_progress" | "skipped" | "not_found";

export interface DatasetRow {
  id: string;
  title: string;
  state: DatasetState;
  /** The stored item that holds this dataset, with its details and sources. */
  item?: InventoryItem;
  /** The import job's record: catalogue link, source and receipts. */
  match?: ImportDataset;
}

export interface CategoryTile {
  key: string;
  title: string;
  rows: DatasetRow[];
  /** Built from the other data (analyses, 3D city, plan); counted by item, not by checklist dataset. */
  derived?: boolean;
}

export const STATE_LABEL: Record<DatasetState, string> = {
  stored: "Stored",
  partial: "Partial coverage",
  catalogue: "Catalogue link only",
  in_progress: "Importing",
  skipped: "Skipped",
  not_found: "Not found",
};

const STATE_ORDER: DatasetState[] = ["stored", "partial", "in_progress", "catalogue", "skipped", "not_found"];

const ICONS: Record<string, LucideIcon> = {
  "Terrain and imagery": Mountain,
  "Roads and streets": Route,
  "Public transport": TrainFront,
  "Rivers and coast": Waves,
  "Drinking water and drainage": Droplets,
  "Electricity and energy": Zap,
  "Population and housing": Users,
  "Land use and buildings": Building2,
  "Parks and ecology": Trees,
  "Hazards and climate": CloudLightning,
  "Public services": Hospital,
  "Economy and utilities": Factory,
};

export const isCovered = (state: DatasetState) => state === "stored" || state === "partial";

export const stateFromItem = (status: string): DatasetState | null =>
  status === "available" ? "stored" : status === "partial" ? "partial" : null;

export const stateFromJob = (status: ImportDataset["status"]): DatasetState => ({
  imported: "stored",
  candidate: "catalogue",
  downloading: "in_progress",
  downloaded: "in_progress",
  planned: "in_progress",
  skipped: "skipped",
  unavailable: "not_found",
} as const)[status] ?? "not_found";

const SOURCE_LABELS: Record<string, string> = { osm: "OpenStreetMap", open_data: "Open data", derived: "Derived", imagery: "Imagery" };

/** Sources of a dataset: PangeAI first, every other source named as such. */
export function sourcesOf(row: DatasetRow): { pangeai: boolean; label: string }[] {
  const out = new Map<string, { pangeai: boolean; label: string }>();
  for (const source of row.item?.sources ?? []) {
    if (source.kind === "unknown" || source.kind === "derived") continue;  // our own analysis is not a source
    const pangeai = source.kind === "pangeai";
    const label = pangeai ? "PangeAI" : source.attribution || source.label || SOURCE_LABELS[source.kind] || source.kind;
    out.set(label, { pangeai, label });
  }
  const jobSource = row.match?.source;
  if (jobSource && !out.size) out.set(jobSource, { pangeai: /pangea/i.test(jobSource), label: jobSource });
  return [...out.values()].sort((a, b) => Number(b.pangeai) - Number(a.pangeai));
}

export const callIdsOf = (sources: InventorySource[] | undefined, extra: string[] = []) =>
  [...new Set([...(sources ?? []).flatMap((source) => source.call_ids), ...extra])];

/** A check mark for verified data; it opens the receipts. Unverified data shows nothing. */
export function VerifiedMark({ ids, known, onOpen, className }: {
  ids: string[];
  known: Set<string>;
  onOpen: (ids: string[]) => void;
  className?: string;
}) {
  const verified = ids.filter((id) => known.has(id));
  if (!verified.length) return null;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          type="button"
          onClick={(event) => { event.stopPropagation(); onOpen(verified); }}
          aria-label="Verified. Open the receipt"
          className={cn(
            "text-success hover:bg-success/10 focus-visible:ring-ring inline-flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-full outline-none focus-visible:ring-2",
            className,
          )}
        >
          <Check className="size-3.5" strokeWidth={3} aria-hidden />
        </button>
      </TooltipTrigger>
      <TooltipContent>Verified. Open the receipt</TooltipContent>
    </Tooltip>
  );
}

export function CategoryTiles({ tiles, onOpen }: { tiles: CategoryTile[]; onOpen: (key: string) => void }) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {tiles.map((tile) => {
        const Icon = ICONS[tile.title] ?? Box;
        const covered = tile.rows.filter((row) => isCovered(row.state));
        const share = tile.rows.length ? (covered.length / tile.rows.length) * 100 : 0;
        return (
          <button
            key={tile.key}
            type="button"
            onClick={() => onOpen(tile.key)}
            className="bg-card text-card-foreground hover:border-foreground/25 focus-visible:ring-ring group flex cursor-pointer flex-col gap-4 rounded-xl border p-4 text-left shadow-xs transition-colors outline-none focus-visible:ring-2"
          >
            <div className="flex items-start justify-between gap-3">
              <span className="bg-muted text-foreground flex size-9 items-center justify-center rounded-lg">
                <Icon className="size-4.5" aria-hidden />
              </span>
              <ChevronRight className="text-muted-foreground size-4 transition-transform group-hover:translate-x-0.5" aria-hidden />
            </div>
            <div className="grid gap-1">
              <p className="leading-tight font-medium">{tile.title}</p>
              <p className="text-muted-foreground text-sm">
                <span className="text-foreground text-lg font-semibold tabular-nums">{covered.length}</span>
                <span className="tabular-nums">/{tile.rows.length}</span> {tile.derived ? "ready" : "stored"}
              </p>
            </div>
            <Progress value={share} className="h-1.5" aria-label={`${covered.length} of ${tile.rows.length} ${tile.derived ? "ready" : "stored"}`} />
            <p className="text-muted-foreground line-clamp-2 min-h-10 text-xs leading-5">
              {covered.length ? covered.map((row) => row.title).join(", ") : "Nothing stored yet"}
            </p>
          </button>
        );
      })}
    </div>
  );
}

function StateBadge({ state }: { state: DatasetState }) {
  return (
    <Badge
      variant={isCovered(state) ? "secondary" : "outline"}
      className={cn(state === "not_found" || state === "skipped" ? "text-muted-foreground" : null)}
    >
      {STATE_LABEL[state]}
    </Badge>
  );
}

function SourceLine({ row }: { row: DatasetRow }) {
  const sources = sourcesOf(row);
  if (!sources.length) return null;
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {sources.map((source) => source.pangeai ? (
        <Badge key={source.label} className="bg-primary/10 text-foreground border-transparent">PangeAI</Badge>
      ) : (
        <span key={source.label} className="text-muted-foreground text-xs">Other source · {source.label}</span>
      ))}
    </span>
  );
}

export function CategoryDialog({ tile, onClose, known, onReceipts, renderDetails }: {
  tile: CategoryTile | undefined;
  onClose: () => void;
  known: Set<string>;
  onReceipts: (ids: string[]) => void;
  renderDetails: (row: DatasetRow) => React.ReactNode;
}) {
  const rows = [...(tile?.rows ?? [])].sort((a, b) => STATE_ORDER.indexOf(a.state) - STATE_ORDER.indexOf(b.state));
  const covered = rows.filter((row) => isCovered(row.state)).length;
  const Icon = (tile && ICONS[tile.title]) ?? Box;
  return (
    <Dialog open={!!tile} onOpenChange={(open) => { if (!open) onClose(); }}>
      {tile ? (
        <DialogContent className="max-h-[85vh] gap-5 overflow-y-auto sm:max-w-2xl">
          <DialogHeader>
            <div className="flex items-center gap-3">
              <span className="bg-muted flex size-9 items-center justify-center rounded-lg"><Icon className="size-4.5" aria-hidden /></span>
              <div className="grid gap-0.5 text-left">
                <DialogTitle>{tile.title}</DialogTitle>
                <DialogDescription>{covered} of {rows.length} {tile.derived ? "ready" : "stored for this city"}</DialogDescription>
              </div>
            </div>
          </DialogHeader>
          <ul className="divide-y rounded-lg border">
            {rows.map((row) => {
              const ids = callIdsOf(row.item?.sources, row.match?.receipt_ids);
              const details = row.item ? renderDetails(row) : null;
              const main = (
                <span className="grid min-w-0 flex-1 gap-1">
                  <span className="font-medium">{row.title}</span>
                  {row.item?.summary && isCovered(row.state) ? <span className="text-muted-foreground text-sm">{row.item.summary}</span> : null}
                  <SourceLine row={row} />
                </span>
              );
              // The check mark sits outside the expand trigger: a button may not hold another button.
              const aside = (
                <span className="flex shrink-0 items-center gap-1.5">
                  <VerifiedMark ids={ids} known={known} onOpen={onReceipts} />
                  <StateBadge state={row.state} />
                  {row.match?.url && row.state === "catalogue" ? (
                    <Button asChild variant="ghost" size="sm" className="-my-1"><a href={row.match.url} target="_blank" rel="noreferrer">Open</a></Button>
                  ) : null}
                </span>
              );
              return (
                <li key={row.id}>
                  {details ? (
                    <Collapsible>
                      <div className="hover:bg-muted/50 flex items-start gap-3 px-4 py-3">
                        <CollapsibleTrigger className="group focus-visible:ring-ring flex min-w-0 flex-1 cursor-pointer items-start gap-3 rounded-sm text-left outline-none focus-visible:ring-2">
                          <ChevronRight className="text-muted-foreground mt-0.5 size-4 shrink-0 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
                          {main}
                        </CollapsibleTrigger>
                        {aside}
                      </div>
                      <CollapsibleContent className="grid gap-3 px-4 pb-4 pl-11 text-sm">{details}</CollapsibleContent>
                    </Collapsible>
                  ) : (
                    <div className="flex items-start gap-3 px-4 py-3 pl-11">{main}{aside}</div>
                  )}
                </li>
              );
            })}
          </ul>
        </DialogContent>
      ) : null}
    </Dialog>
  );
}
