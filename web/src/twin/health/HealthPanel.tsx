// City health drawer of the 3D viewer. Opens on ?panel=health like
// ProjectDataPanel opens on ?panel=data. All numbers come from the
// /api/v1/projects/:id/evaluations endpoints (see backend/twin_api/health).

import { Fragment, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import {
  Accordion,
  AccordionContent,
  AccordionItem,
  AccordionTrigger,
} from "@/components/ui/accordion";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Progress } from "@/components/ui/progress";
import { Select as SelectPrimitive } from "radix-ui";
import {
  Select,
  SelectContent,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import {
  AlertCircle,
  Check,
  GitBranch,
  Loader2,
  Sparkles,
  X,
} from "lucide-react";
import { ApiError } from "../../app/api/client";
import { SidePanel } from "../SidePanel";
import {
  useAutoUtopia,
  useCreateRef,
  useHealthEvaluation,
  useHealthRefs,
  type CityHealthEvaluation,
  type HealthMetric,
} from "./api";

const int = (n: number) => Math.round(n).toLocaleString("en-US");
const num = (n: number, digits = 1) =>
  n.toLocaleString("en-US", { maximumFractionDigits: digits });

function Delta({ value, unit = "", invert = false }: { value: number | null; unit?: string; invert?: boolean }) {
  if (value == null) return null;
  const better = invert ? value < 0 : value > 0;
  const cls = value === 0 ? "text-muted-foreground" : better ? "text-emerald-600 dark:text-emerald-400" : "text-red-600 dark:text-red-400";
  return (
    <span className={cls}>
      {value > 0 ? "+" : ""}
      {num(value)}
      {unit}
    </span>
  );
}

function ReceiptChips({ ids }: { ids: string[] }) {
  const shown = ids.slice(0, 4);
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      {shown.map((id) => (
        <Badge key={id} variant="outline" className="font-mono text-[10px]">
          {id.length > 12 ? `${id.slice(0, 12)}...` : id}
        </Badge>
      ))}
      {ids.length > shown.length ? (
        <Badge variant="outline" className="text-[10px]">+{ids.length - shown.length}</Badge>
      ) : null}
    </span>
  );
}

function MetricRow({ metric }: { metric: HealthMetric }) {
  if (!metric.available) {
    return (
      <TableRow className="text-muted-foreground">
        <TableCell className="whitespace-normal">{metric.label}</TableCell>
        <TableCell colSpan={4} className="text-xs italic">
          {metric.unavailable_reason ?? "not available for this city"}
        </TableCell>
        <TableCell />
      </TableRow>
    );
  }
  const fmt = (v: number | null) => (v == null ? "-" : `${num(v)} ${metric.unit}`);
  return (
    <TableRow>
      <TableCell className="whitespace-normal">{metric.label}</TableCell>
      <TableCell className="text-right tabular-nums">{fmt(metric.baseline)}</TableCell>
      <TableCell className="text-right tabular-nums">{fmt(metric.current)}</TableCell>
      <TableCell className="text-right tabular-nums">
        <Delta value={metric.delta} invert={metric.better === "lower"} />
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {metric.score != null ? num(metric.score, 0) : "No data"}
      </TableCell>
      <TableCell><ReceiptChips ids={metric.receipt_ids} /></TableCell>
    </TableRow>
  );
}

function ScoreCard({ ev }: { ev: CityHealthEvaluation }) {
  const delta =
    ev.baseline_overall_score != null ? ev.overall_score - ev.baseline_overall_score : null;
  const bottleneck = ev.pillars.find((p) => p.key === ev.bottleneck_pillar);
  return (
    <Card>
      <CardContent className="grid gap-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0">
            <p className="text-muted-foreground text-xs tracking-wider uppercase">City health</p>
            <p className="text-5xl font-bold tabular-nums">{num(ev.overall_score)}</p>
            {delta != null && delta !== 0 ? (
              <p className="text-sm">
                was {num(ev.baseline_overall_score!)} <Delta value={delta} />
              </p>
            ) : null}
          </div>
          <div className="min-w-0 text-right text-sm">
            <p>
              Compliant score: <span className="font-semibold tabular-nums">{num(ev.compliant_score)}</span>
            </p>
            <p className="text-muted-foreground text-xs">0 while any lock fails</p>
            {bottleneck ? (
              <p className="text-muted-foreground mt-1 text-xs">
                Bottleneck: {bottleneck.label} ({num(ev.bottleneck_score ?? 0)})
              </p>
            ) : null}
          </div>
        </div>
        <div className="flex flex-wrap gap-2" role="list" aria-label="Health locks">
          {ev.locks.map((lock) => (
            <Tooltip key={lock.key}>
              <TooltipTrigger asChild>
                <Badge
                  role="listitem"
                  variant={lock.ok ? "secondary" : "destructive"}
                  className="cursor-help gap-1 whitespace-normal"
                >
                  {lock.ok ? <Check className="size-3" /> : <X className="size-3" />}
                  {lock.label}
                </Badge>
              </TooltipTrigger>
              <TooltipContent className="max-w-72">{lock.detail}</TooltipContent>
            </Tooltip>
          ))}
        </div>
      </CardContent>
    </Card>
  );
}

function PeopleSaved({ ev }: { ev: CityHealthEvaluation }) {
  const h = ev.headline_impact;
  const rows: [string, string][] = [];
  rows.push(["Residents in hazard zones", `${int(h.exposed_baseline)} to ${int(h.exposed_current)}`]);
  if (h.people_saved_pct != null) rows.push(["Share moved to safety", `${num(h.people_saved_pct)}%`]);
  if (h.mean_move_m) rows.push(["Mean move distance", `${num(h.mean_move_m / 1000)} km`]);
  if (h.unplaced_residents) rows.push(["Residents without new housing", int(h.unplaced_residents)]);
  rows.push(["Buildings protected", `${int(h.buildings_protected)} of ${int(h.buildings_exposed_baseline)}`]);
  if (h.roads_connected_pct != null) rows.push(["Residents on connected roads", `${num(h.roads_connected_pct)}%`]);
  if (h.clean_energy_ratio != null) rows.push(["Clean energy share", `${num(h.clean_energy_ratio * 100)}%`]);
  if (h.green_delta_ha != null) rows.push(["New green area", `${num(h.green_delta_ha)} ha`]);
  return (
    <Card>
      <CardContent className="grid gap-3">
        <p className="text-muted-foreground text-xs tracking-wider uppercase">People saved</p>
        <p className="text-4xl font-bold tabular-nums">{int(h.people_saved)}</p>
        <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 gap-y-1 text-sm">
          {rows.map(([k, v]) => (
            <Fragment key={k}>
              <dt className="text-muted-foreground min-w-0">{k}</dt>
              <dd className="text-right tabular-nums">{v}</dd>
            </Fragment>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function Pillars({ ev }: { ev: CityHealthEvaluation }) {
  return (
    <section className="grid gap-2">
      <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Pillars</h3>
      <Accordion type="multiple" className="w-full">
        {ev.pillars.map((p) => (
          <AccordionItem key={p.key} value={p.key}>
            <AccordionTrigger>
              <div className="grid w-full gap-1 pr-2">
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                  <span className="min-w-0 font-medium">{p.label}</span>
                  <span className="flex flex-wrap items-center gap-2">
                    <Badge variant="outline" className="text-[10px]">
                      weight {num(p.weight * 100, 0)}%
                    </Badge>
                    <Badge variant="outline" className="text-[10px]">
                      coverage {num(p.data_coverage * 100, 0)}%
                    </Badge>
                    <span className="text-sm font-semibold tabular-nums">
                      {p.score != null ? num(p.score) : "No data"}
                    </span>
                  </span>
                </div>
                <Progress value={p.score ?? 0} className="h-2" />
                {p.baseline_score != null && p.delta != null && p.delta !== 0 ? (
                  <span className="text-muted-foreground text-xs">
                    today {num(p.baseline_score)} <Delta value={p.delta} />
                  </span>
                ) : null}
              </div>
            </AccordionTrigger>
            <AccordionContent>
              <p className="text-muted-foreground mb-2 text-sm">{p.summary}</p>
              <div className="overflow-x-auto"><Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Metric</TableHead>
                    <TableHead className="text-right">Today</TableHead>
                    <TableHead className="text-right">This revision</TableHead>
                    <TableHead className="text-right">Delta</TableHead>
                    <TableHead className="text-right">Score</TableHead>
                    <TableHead>Receipts</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {p.metrics.map((m) => (
                    <MetricRow key={m.key} metric={m} />
                  ))}
                </TableBody>
              </Table></div>
            </AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
    </section>
  );
}

export function HealthPanel({ project }: { project: string }) {
  const [searchParams, setSearchParams] = useSearchParams();
  const open = searchParams.get("panel") === "health";

  const refs = useHealthRefs(project, open);
  const [ref, setRef] = useState("baseline");
  const [branchOpen, setBranchOpen] = useState(false);
  const [branchName, setBranchName] = useState("");

  const evaluation = useHealthEvaluation(project, ref, "baseline");
  const utopia = useAutoUtopia(project, (branch) => setRef(branch));
  const createRef = useCreateRef(project);

  const refList = useMemo(() => {
    const seen = new Set<string>();
    return (refs.data?.refs ?? []).filter((r) => (seen.has(r.name) ? false : (seen.add(r.name), true)));
  }, [refs.data]);
  const selected = refList.find((r) => r.name === ref);

  // Keep the select valid when the ref list changes (e.g. proposals/utopia appears).
  useEffect(() => {
    if (refList.length && !refList.some((r) => r.name === ref)) {
      setRef(refList[0].name);
    }
  }, [refList, ref]);

  const onOpenChange = (next: boolean) => {
    if (next) return;
    const params = new URLSearchParams(searchParams);
    params.delete("panel");
    setSearchParams(params, { replace: true });
  };

  const submitBranch = () => {
    const slug = branchName.trim().toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-+|-+$/g, "");
    if (!slug) return;
    createRef.mutate(
      { name: `proposals/${slug}`, start: selected?.commit ?? ref },
      { onSuccess: () => { setBranchOpen(false); setBranchName(""); } },
    );
  };

  const ev = evaluation.data;
  const evaluatedAt = ev ? new Date(ev.evaluated_at) : null;

  return (
    <SidePanel open={open} onOpenChange={onOpenChange} title="City health" widthClassName="max-w-2xl">
      <div className="grid gap-6">
        <div className="flex flex-wrap items-center gap-2">
          {refs.isPending ? (
            <Skeleton className="h-9 w-56" />
          ) : (
            <Select value={ref} onValueChange={setRef}>
              <SelectTrigger className="w-56" aria-label="Revision">
                <SelectValue placeholder="Pick a revision" />
              </SelectTrigger>
              <SelectContent>
                {refList.map((r) => (
                  // ItemText holds only the title, so the closed trigger shows
                  // the title alone; the ref name stays a muted suffix inside the
                  // dropdown item.
                  <SelectPrimitive.Item
                    key={r.name}
                    value={r.name}
                    textValue={r.name === "baseline" ? "Today (baseline)" : (r.title ?? r.name)}
                    className="focus:bg-accent focus:text-accent-foreground relative flex w-full cursor-default items-center gap-2 rounded-sm py-1.5 pr-8 pl-2 text-sm outline-hidden select-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50"
                  >
                    <SelectPrimitive.ItemText>
                      <span className="truncate">
                        {r.name === "baseline" ? "Today (baseline)" : (r.title ?? r.name)}
                      </span>
                    </SelectPrimitive.ItemText>
                    <span className="text-muted-foreground truncate text-xs">{r.name}</span>
                    <span className="absolute right-2 flex size-3.5 items-center justify-center">
                      <SelectPrimitive.ItemIndicator>
                        <Check className="size-4" />
                      </SelectPrimitive.ItemIndicator>
                    </span>
                  </SelectPrimitive.Item>
                ))}
              </SelectContent>
            </Select>
          )}
          <Button
            onClick={() => utopia.mutate(ref)}
            disabled={utopia.isPending || evaluation.isPending}
          >
            {utopia.isPending ? <Loader2 className="animate-spin" /> : <Sparkles />}
            {utopia.isPending ? "Simulating (about 10 s)" : "Simulate utopia"}
          </Button>
          <Popover open={branchOpen} onOpenChange={setBranchOpen}>
            <PopoverTrigger asChild>
              <Button variant="outline" size="sm">
                <GitBranch /> Branch from here
              </Button>
            </PopoverTrigger>
            <PopoverContent className="grid w-72 gap-2">
              <p className="text-sm font-medium">New branch under proposals/</p>
              <Input
                value={branchName}
                onChange={(e) => setBranchName(e.target.value)}
                placeholder="my-plan"
                onKeyDown={(e) => e.key === "Enter" && submitBranch()}
              />
              <Button size="sm" onClick={submitBranch} disabled={createRef.isPending || !branchName.trim()}>
                {createRef.isPending ? <Loader2 className="animate-spin" /> : null}
                Create branch
              </Button>
            </PopoverContent>
          </Popover>
        </div>

        {evaluation.isPending ? (
          <div className="grid gap-4" role="status" aria-label="Loading city health">
            <Skeleton className="h-40" />
            <Skeleton className="h-32" />
            <Skeleton className="h-56" />
          </div>
        ) : evaluation.isError ? (
          <Alert variant="destructive">
            <AlertCircle />
            <AlertTitle>
              {evaluation.error instanceof ApiError && evaluation.error.status === 422
                ? "No hazard grid yet"
                : "Could not evaluate city health"}
            </AlertTitle>
            <AlertDescription>
              {evaluation.error instanceof ApiError && evaluation.error.status === 422
                ? "This project has no hazard grid (grid.hazards) yet, so health metrics cannot be computed. Import the city data first."
                : evaluation.error.message}
            </AlertDescription>
          </Alert>
        ) : ev ? (
          <>
            <ScoreCard ev={ev} />
            <PeopleSaved ev={ev} />
            <Pillars ev={ev} />
            <footer className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 border-t pt-3 text-xs">
              <span>recipe {ev.recipe}</span>
              {evaluatedAt ? <span>evaluated {evaluatedAt.toLocaleString("en-US")}</span> : null}
              <Badge variant="outline" className="text-[10px]">{ev.cached ? "cached" : "computed"}</Badge>
              {ev.commit_hash ? (
                <span className="font-mono">commit {ev.commit_hash.slice(0, 10)}</span>
              ) : null}
            </footer>
          </>
        ) : null}
      </div>
    </SidePanel>
  );
}
