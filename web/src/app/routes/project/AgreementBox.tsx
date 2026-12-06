import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { Comparison } from "../../api/types";

const VERDICT_LABEL: Record<string, string> = {
  agree: "agree",
  partial: "partial",
  disagree: "disagree",
  not_comparable: "not comparable",
};

const VERDICT_TONE: Record<string, string> = {
  agree: "border-success/40 bg-success/10 text-success",
  partial: "border-warning/40 bg-warning/10 text-warning",
  disagree: "border-destructive/40 bg-destructive/10 text-destructive",
  not_comparable: "border-border text-muted-foreground",
};

const SHORT_NAME: Record<string, string> = {
  pangeai: "PangeAI",
  lidar: "LiDAR",
  open_data: "Open data",
  osm: "OpenStreetMap",
};

const pct = (share: number) => `${Math.round(share * 100)} %`;
const gap = (v: number, unit: string) => `${v.toLocaleString(undefined, { maximumFractionDigits: 1 })} ${unit}`;

export function AgreementBox({ comparison }: { comparison: Comparison }) {
  const m = comparison.metrics;
  const verdict = comparison.verdict;
  const bias = m.bias ?? 0;
  const biasOverHalf = Math.abs(bias) > comparison.tolerance / 2;
  // bias is source 2 minus source 1: positive means source 2 reads higher.
  const higher = bias > 0 ? comparison.sources[1] : comparison.sources[0];

  return (
    <div className="rounded-md border border-border/70 bg-muted/20 px-3 py-2 text-sm">
      <p className="flex items-center gap-2 font-medium">
        Agreement:
        <Badge variant="outline" className={cn(VERDICT_TONE[verdict] ?? "border-border text-muted-foreground")}>
          {VERDICT_LABEL[verdict] ?? verdict}
        </Badge>
      </p>
      {m.cells_compared ? (
        <p>
          {pct(m.share_within ?? 0)} of {m.cells_compared.toLocaleString()} cells within{" "}
          {gap(comparison.tolerance, comparison.unit)} ({pct(m.coverage ?? 0)} of the city compared)
        </p>
      ) : null}
      {m.cells_compared ? (
        <p>
          Median gap {gap(m.median_abs_gap ?? 0, comparison.unit)}, 95 % of gaps under{" "}
          {gap(m.p95_abs_gap ?? 0, comparison.unit)}
        </p>
      ) : null}
      {biasOverHalf ? (
        <p>{(SHORT_NAME[higher.kind] ?? higher.label)} is {gap(Math.abs(bias), comparison.unit)} higher on average</p>
      ) : null}
      {comparison.note ? <p className="text-muted-foreground">{comparison.note}</p> : null}
      {comparison.worst.length ? (
        <details className="mt-1">
          <summary className="cursor-pointer text-muted-foreground">
            {comparison.worst.length} places with the largest gap
          </summary>
          <ul className="mt-1 grid gap-0.5 font-mono text-xs">
            {comparison.worst.map((spot, index) => (
              <li key={index} className="flex flex-wrap gap-x-3">
                <span>
                  {spot.lat.toFixed(4)}, {spot.lon.toFixed(4)}
                </span>
                {comparison.sources.map((source, i) => (
                  <span key={source.kind}>
                    {(SHORT_NAME[source.kind] ?? source.label)} {gap(spot.values[i] ?? 0, comparison.unit)}
                  </span>
                ))}
                <span>gap {gap(spot.gap, comparison.unit)}</span>
              </li>
            ))}
          </ul>
        </details>
      ) : null}
      {comparison.receipt_ids.length ? (
        <p className="mt-1 break-all font-mono text-xs text-muted-foreground">
          Receipts: {comparison.receipt_ids.join(", ")}
        </p>
      ) : null}
    </div>
  );
}
