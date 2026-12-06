import {
  AlertCircle,
  Check,
  GitCompareArrows,
  Loader2,
  Play,
  Sparkles,
  Zap,
} from "lucide-react";
import { useEffect, useId, useMemo, useState } from "react";
import { toast } from "sonner";
import {
  activePlannerRun,
  useEvaluateProposal,
  useLatestPlannerRun,
  useProposals,
  useSelectProposal,
  useStartPlannerRun,
  type PlannerRun,
  type ProposalKind,
  type ProposalSummary,
  type Scorecard,
} from "@/app/api/planner";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Separator } from "@/components/ui/separator";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";
import { twin, useTwin } from "../core/store";
import { SidePanel } from "../SidePanel";

const SELECT_CLASS =
  "border-input bg-background text-foreground focus-visible:ring-ring h-9 w-full rounded-md border px-3 text-sm focus-visible:ring-2";

const KIND_LABELS: Record<ProposalKind, string> = {
  quick: "Default",
  smart: "Smart",
  v0e: "Baseline v0e",
  save_city: "Save the city",
  auto: "Auto",
  manual: "Custom",
};

const fmtInt = (n: number) => Math.round(n).toLocaleString("en-US");
const fmtNum = (n: number, digits = 1) =>
  n.toLocaleString("en-US", { maximumFractionDigits: digits });

function proposalLabel(p: ProposalSummary): string {
  return p.title?.trim() ? p.title : p.ref;
}

function formatRunStep(run: PlannerRun): string {
  if (run.step_label) {
    if (/^step\s+\d+/i.test(run.step_label) || run.steps_total <= 0) {
      return run.step_label;
    }
    return `Step ${run.step_index} of ${run.steps_total}: ${run.step_label}`;
  }
  if (run.status === "queued") return "Queued, waiting for worker…";
  if (run.steps_total > 0) {
    return `Step ${run.step_index} of ${run.steps_total}`;
  }
  return "Running planner…";
}

interface ComparisonMetricDef {
  key: string;
  label: string;
  unit: string;
  digits: number;
  better: "higher" | "lower" | "context";
  read: (s: Scorecard) => number | null;
}

const COMPARISON_METRICS: ComparisonMetricDef[] = [
  {
    key: "overall_score",
    label: "Overall score",
    unit: "/100",
    digits: 1,
    better: "higher",
    read: (s) => s.overall_score,
  },
  {
    key: "residents_exposed_after",
    label: "Residents exposed (after)",
    unit: "",
    digits: 0,
    better: "lower",
    read: (s) => s.metrics.residents_exposed_after,
  },
  {
    key: "residents_moved",
    label: "Residents moved",
    unit: "",
    digits: 0,
    better: "context",
    read: (s) => s.metrics.residents_moved,
  },
  {
    key: "unplaced_residents",
    label: "Unplaced residents",
    unit: "",
    digits: 0,
    better: "lower",
    read: (s) => s.metrics.unplaced_residents,
  },
  {
    key: "mean_move_m",
    label: "Mean move distance",
    unit: "m",
    digits: 0,
    better: "lower",
    read: (s) => s.metrics.mean_move_m,
  },
  {
    key: "max_move_m",
    label: "Max move distance",
    unit: "m",
    digits: 0,
    better: "lower",
    read: (s) => s.metrics.max_move_m,
  },
  {
    key: "road_connected_pct",
    label: "Road connected",
    unit: "%",
    digits: 1,
    better: "higher",
    read: (s) => s.metrics.road_connected_pct,
  },
  {
    key: "park_access_pct",
    label: "Park access",
    unit: "%",
    digits: 1,
    better: "higher",
    read: (s) => s.metrics.park_access_pct,
  },
  {
    key: "shelter_access_pct",
    label: "Shelter access",
    unit: "%",
    digits: 1,
    better: "higher",
    read: (s) => s.metrics.shelter_access_pct,
  },
  {
    key: "transit_access_pct",
    label: "Transit access",
    unit: "%",
    digits: 1,
    better: "higher",
    read: (s) => s.metrics.transit_access_pct,
  },
  {
    key: "heat_unshaded_residents",
    label: "Unshaded hot residents",
    unit: "",
    digits: 0,
    better: "lower",
    read: (s) => s.metrics.heat_unshaded_residents,
  },
  {
    key: "green_delta_ha",
    label: "Green space delta",
    unit: "ha",
    digits: 1,
    better: "higher",
    read: (s) => s.metrics.green_delta_ha,
  },
  {
    key: "clean_power_mwp",
    label: "Clean power",
    unit: "MWp",
    digits: 1,
    better: "higher",
    read: (s) => s.metrics.clean_power_mwp,
  },
  {
    key: "flood_storage_m3",
    label: "Flood storage",
    unit: "m³",
    digits: 0,
    better: "higher",
    read: (s) => s.metrics.flood_storage_m3,
  },
];

function formatValue(val: number | null, unit: string, digits: number): string {
  if (val == null) return "—";
  const text = digits === 0 ? fmtInt(val) : fmtNum(val, digits);
  return unit ? `${text} ${unit}` : text;
}

function DeltaCell({
  a,
  b,
  unit,
  digits,
  better,
}: {
  a: number | null;
  b: number | null;
  unit: string;
  digits: number;
  better: "higher" | "lower" | "context";
}) {
  if (a == null || b == null) {
    return <span className="text-muted-foreground">—</span>;
  }
  const diff = b - a;
  const rounded = digits === 0 ? Math.round(diff) : Number(diff.toFixed(digits));
  if (rounded === 0) {
    return <span className="text-muted-foreground">0</span>;
  }
  const isBetter =
    better === "context" ? null : better === "higher" ? diff > 0 : diff < 0;
  const cls =
    isBetter === null
      ? "text-muted-foreground"
      : isBetter
        ? "text-emerald-600 dark:text-emerald-400"
        : "text-red-600 dark:text-red-400";
  const text = digits === 0 ? fmtInt(diff) : fmtNum(diff, digits);
  return (
    <span className={cn("font-medium", cls)}>
      {diff > 0 ? `+${text}` : text}
      {unit ? ` ${unit}` : ""}
    </span>
  );
}

export function ProposalPanel({
  project,
  open,
  onOpenChange,
}: {
  project: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const idPrefix = useId();
  const twinMode = useTwin((s) => s.mode);
  const twinProposal = useTwin((s) => s.proposal);

  const proposalsQuery = useProposals(project, open);
  const latestRunQuery = useLatestPlannerRun(project, open);
  const startRun = useStartPlannerRun(project);
  const evaluateMutation = useEvaluateProposal(project);
  const selectProposal = useSelectProposal(project);

  const [evaluatingRef, setEvaluatingRef] = useState<string | null>(null);
  const [selectingRef, setSelectingRef] = useState<string | null>(null);
  const [leftRef, setLeftRef] = useState<string>("");
  const [rightRef, setRightRef] = useState<string>("");

  const proposals = proposalsQuery.data?.proposals ?? [];
  const activeSelectedRef =
    proposalsQuery.data?.selected_proposal ??
    proposals.find((p) => p.selected)?.ref ??
    null;

  useEffect(() => {
    if (!proposals.length) {
      setLeftRef("");
      setRightRef("");
      return;
    }
    const valid = (ref: string) => proposals.some((p) => p.ref === ref);
    setLeftRef((prev) => {
      if (valid(prev)) return prev;
      return activeSelectedRef && valid(activeSelectedRef)
        ? activeSelectedRef
        : proposals[0].ref;
    });
    setRightRef((prev) => {
      if (valid(prev)) return prev;
      const other = proposals.find(
        (p) => p.ref !== (activeSelectedRef ?? proposals[0].ref),
      );
      return other?.ref ?? proposals[0].ref;
    });
  }, [proposals, activeSelectedRef]);

  const leftProposal = useMemo(
    () => proposals.find((p) => p.ref === leftRef) ?? null,
    [proposals, leftRef],
  );
  const rightProposal = useMemo(
    () => proposals.find((p) => p.ref === rightRef) ?? null,
    [proposals, rightRef],
  );

  const latestRun = latestRunQuery.data ?? null;
  const runBusy = activePlannerRun(latestRun) || startRun.isPending;
  const runPct =
    latestRun && latestRun.steps_total > 0
      ? Math.min(100, Math.max(0, (latestRun.step_index / latestRun.steps_total) * 100))
      : 0;

  const handleEvaluate = (ref: string) => {
    setEvaluatingRef(ref);
    evaluateMutation.mutate(
      { ref },
      {
        onSettled: () => setEvaluatingRef((cur) => (cur === ref ? null : cur)),
      },
    );
  };

  const handleSelect = (p: ProposalSummary) => {
    setSelectingRef(p.ref);
    selectProposal.mutate(p.ref, {
      onSuccess: () => {
        twin.setProposal(p.ref);
        twin.set({ mode: "plan" });
        toast.success(`Active plan set to ${proposalLabel(p)}`);
      },
      onSettled: () => setSelectingRef((cur) => (cur === p.ref ? null : cur)),
    });
  };

  return (
    <SidePanel
      open={open}
      onOpenChange={onOpenChange}
      title="Proposals"
      titleId="surface-proposals-title"
      widthClassName="max-w-2xl"
    >
      <div className="grid gap-6">
        {/* 1. Planner runner */}
        <section className="grid gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold">Generate city plans</h3>
              <p className="text-muted-foreground text-xs">
                Compute a fast balanced plan or explore multiple adaptive strategies with Smart mode.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={runBusy}
              onClick={() => startRun.mutate("quick")}
            >
              {startRun.isPending && startRun.variables === "quick" ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Zap />
              )}
              Generate Default Plan
            </Button>
            <Button
              size="sm"
              disabled={runBusy}
              onClick={() => startRun.mutate("smart")}
            >
              {startRun.isPending && startRun.variables === "smart" ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Sparkles />
              )}
              Generate Smart Plans
            </Button>
          </div>

          {runBusy && latestRun ? (
            <Card className="gap-2 rounded-xl py-3">
              <CardContent className="grid gap-2 px-4">
                <div className="flex items-center justify-between gap-2 text-xs">
                  <span className="flex items-center gap-1.5 font-medium">
                    <Loader2 className="size-3.5 animate-spin" />
                    {formatRunStep(latestRun)}
                  </span>
                  <Badge variant="secondary" className="text-[10px] capitalize">
                    {latestRun.mode}
                  </Badge>
                </div>
                <Progress value={runPct} />
              </CardContent>
            </Card>
          ) : null}

          {latestRun?.status === "failed" ? (
            <Alert variant="destructive">
              <AlertCircle />
              <AlertTitle>Planner run failed</AlertTitle>
              <AlertDescription>
                {latestRun.error ?? "The planner run stopped with an error."}
              </AlertDescription>
            </Alert>
          ) : null}

          {latestRun?.summary ? (
            <Card className="bg-muted/40 gap-2 rounded-xl py-3">
              <CardContent className="grid gap-1.5 px-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold">
                    {latestRun.mode === "smart"
                      ? "Smart strategy comparison"
                      : "Plan summary"}
                  </span>
                  {latestRun.proposals.length > 0 ? (
                    <Badge variant="outline" className="text-[10px]">
                      {latestRun.proposals.length} proposal
                      {latestRun.proposals.length === 1 ? "" : "s"}
                    </Badge>
                  ) : null}
                </div>
                <p className="text-muted-foreground text-xs leading-relaxed whitespace-pre-line">
                  {latestRun.summary}
                </p>
              </CardContent>
            </Card>
          ) : null}
        </section>

        <Separator />

        {/* 2. Proposals list */}
        <section className="grid gap-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-semibold">
              Available proposals
              {proposals.length > 0 ? (
                <span className="text-muted-foreground ml-1.5 font-normal">
                  ({proposals.length})
                </span>
              ) : null}
            </h3>
            {activeSelectedRef ? (
              <Badge variant="outline" className="font-mono text-[10px]">
                Selected: {activeSelectedRef}
              </Badge>
            ) : null}
          </div>

          {proposalsQuery.isPending ? (
            <div className="grid gap-3">
              <Skeleton className="h-28 w-full rounded-xl" />
              <Skeleton className="h-28 w-full rounded-xl" />
            </div>
          ) : proposalsQuery.isError ? (
            <Alert variant="destructive">
              <AlertCircle />
              <AlertTitle>Could not load proposals</AlertTitle>
              <AlertDescription>
                {proposalsQuery.error instanceof Error
                  ? proposalsQuery.error.message
                  : "Unexpected API error"}
              </AlertDescription>
            </Alert>
          ) : proposals.length === 0 ? (
            <Card className="gap-2 rounded-xl py-4">
              <CardContent className="px-4 text-xs">
                <p className="text-muted-foreground">
                  No proposals exist for this project yet. Run the Quick or Smart
                  planner above to create one.
                </p>
              </CardContent>
            </Card>
          ) : (
            <div className="grid gap-3">
              {proposals.map((p) => {
                const isSelected = p.selected || activeSelectedRef === p.ref;
                const isShownInTwin =
                  isSelected &&
                  twinMode === "plan" &&
                  (twinProposal === p.ref || twinProposal === null);
                const sc = p.scorecard;
                const isEvaluating =
                  evaluateMutation.isPending && evaluatingRef === p.ref;
                const isSelecting =
                  selectProposal.isPending && selectingRef === p.ref;

                return (
                  <Card
                    key={p.ref}
                    className={cn(
                      "gap-3 rounded-xl py-4",
                      isSelected && "border-primary/50 bg-primary/[0.03]",
                    )}
                  >
                    <CardContent className="grid gap-3 px-4">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="min-w-0 grid gap-0.5">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className="truncate text-sm font-semibold">
                              {proposalLabel(p)}
                            </span>
                            <Badge variant="secondary" className="text-[10px]">
                              {KIND_LABELS[p.kind] ?? p.kind}
                            </Badge>
                            {p.strategy_name ? (
                              <Badge variant="outline" className="text-[10px]">
                                {p.strategy_name}
                              </Badge>
                            ) : null}
                            {isSelected ? (
                              <Badge variant="default" className="text-[10px]">
                                Active Plan
                              </Badge>
                            ) : null}
                          </div>
                          <span className="text-muted-foreground truncate font-mono text-[11px]">
                            {p.ref}
                          </span>
                        </div>

                        {sc ? (
                          <div className="flex items-center gap-1.5">
                            <Badge
                              variant={sc.compliant ? "outline" : "destructive"}
                              className={cn(
                                "text-[10px]",
                                sc.compliant &&
                                  "border-emerald-600/40 text-emerald-700 dark:text-emerald-400",
                              )}
                            >
                              {sc.compliant ? "Compliant" : "Non-compliant"}
                            </Badge>
                            <Badge variant="secondary" className="tabular-nums text-xs">
                              {fmtNum(sc.overall_score, 0)}/100
                            </Badge>
                          </div>
                        ) : (
                          <Badge variant="outline" className="text-muted-foreground text-[10px]">
                            Not evaluated
                          </Badge>
                        )}
                      </div>

                      {p.message && p.message !== p.title ? (
                        <p className="text-muted-foreground text-xs">{p.message}</p>
                      ) : null}

                      {p.explanation ? (
                        <p className="bg-muted/50 text-foreground/90 rounded-lg px-3 py-2 text-xs leading-relaxed">
                          {p.explanation}
                        </p>
                      ) : null}

                      {sc ? (
                        <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-3">
                          <div>
                            <span className="text-muted-foreground">Exposed: </span>
                            <span className="font-medium tabular-nums">
                              {fmtInt(sc.metrics.residents_exposed_before)} →{" "}
                              {fmtInt(sc.metrics.residents_exposed_after)}
                            </span>
                          </div>
                          <div>
                            <span className="text-muted-foreground">Moved: </span>
                            <span className="font-medium tabular-nums">
                              {fmtInt(sc.metrics.residents_moved)}
                            </span>
                          </div>
                          <div>
                            <span className="text-muted-foreground">Unplaced: </span>
                            <span className="font-medium tabular-nums">
                              {fmtInt(sc.metrics.unplaced_residents)}
                            </span>
                          </div>
                          {sc.metrics.road_connected_pct != null ? (
                            <div>
                              <span className="text-muted-foreground">Roads: </span>
                              <span className="font-medium tabular-nums">
                                {fmtNum(sc.metrics.road_connected_pct)}%
                              </span>
                            </div>
                          ) : null}
                          {sc.metrics.park_access_pct != null ? (
                            <div>
                              <span className="text-muted-foreground">Parks: </span>
                              <span className="font-medium tabular-nums">
                                {fmtNum(sc.metrics.park_access_pct)}%
                              </span>
                            </div>
                          ) : null}
                          <div>
                            <span className="text-muted-foreground">Clean power: </span>
                            <span className="font-medium tabular-nums">
                              {fmtNum(sc.metrics.clean_power_mwp)} MWp
                            </span>
                          </div>
                        </div>
                      ) : null}

                      {sc && sc.limitations.length > 0 ? (
                        <p className="text-muted-foreground text-[11px]">
                          Limitations: {sc.limitations.join("; ")}
                        </p>
                      ) : null}

                      <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                        {sc === null ? (
                          <Button
                            size="sm"
                            variant="outline"
                            disabled={isEvaluating}
                            onClick={() => handleEvaluate(p.ref)}
                          >
                            {isEvaluating ? (
                              <Loader2 className="animate-spin" />
                            ) : null}
                            Evaluate
                          </Button>
                        ) : null}

                        <Button
                          size="sm"
                          variant={isShownInTwin ? "secondary" : "default"}
                          disabled={isSelecting || isShownInTwin}
                          onClick={() => handleSelect(p)}
                        >
                          {isSelecting ? (
                            <Loader2 className="animate-spin" />
                          ) : isShownInTwin ? (
                            <Check />
                          ) : (
                            <Play />
                          )}
                          {isShownInTwin
                            ? "Active Plan"
                            : isSelected
                              ? "View in Plan mode"
                              : "Select as Plan"}
                        </Button>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}
        </section>

        <Separator />

        {/* 3. Side-by-side comparison */}
        <section className="grid gap-3">
          <div className="flex items-center gap-2">
            <GitCompareArrows className="text-muted-foreground size-4" />
            <h3 className="text-sm font-semibold">Compare proposals</h3>
          </div>

          {proposals.length < 2 ? (
            <p className="text-muted-foreground text-xs">
              At least two proposals are needed for a side-by-side comparison.
            </p>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-2">
                <div className="grid gap-1.5">
                  <Label htmlFor={`${idPrefix}-compare-a`}>Proposal A</Label>
                  <select
                    id={`${idPrefix}-compare-a`}
                    className={SELECT_CLASS}
                    value={leftRef}
                    onChange={(e) => setLeftRef(e.target.value)}
                  >
                    {proposals.map((p) => (
                      <option key={p.ref} value={p.ref}>
                        {proposalLabel(p)} ({p.ref})
                      </option>
                    ))}
                  </select>
                </div>

                <div className="grid gap-1.5">
                  <Label htmlFor={`${idPrefix}-compare-b`}>Proposal B</Label>
                  <select
                    id={`${idPrefix}-compare-b`}
                    className={SELECT_CLASS}
                    value={rightRef}
                    onChange={(e) => setRightRef(e.target.value)}
                  >
                    {proposals.map((p) => (
                      <option key={p.ref} value={p.ref}>
                        {proposalLabel(p)} ({p.ref})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {leftProposal &&
              rightProposal &&
              leftProposal.scorecard &&
              rightProposal.scorecard ? (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Metric</TableHead>
                      <TableHead className="text-right">
                        {proposalLabel(leftProposal)}
                      </TableHead>
                      <TableHead className="text-right">
                        {proposalLabel(rightProposal)}
                      </TableHead>
                      <TableHead className="text-right">Delta (B − A)</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {COMPARISON_METRICS.map((m) => {
                      const a = m.read(leftProposal.scorecard!);
                      const b = m.read(rightProposal.scorecard!);
                      return (
                        <TableRow key={m.key}>
                          <TableCell className="whitespace-normal">
                            {m.label}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {formatValue(a, m.unit, m.digits)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            {formatValue(b, m.unit, m.digits)}
                          </TableCell>
                          <TableCell className="text-right tabular-nums">
                            <DeltaCell
                              a={a}
                              b={b}
                              unit={m.unit}
                              digits={m.digits}
                              better={m.better}
                            />
                          </TableCell>
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              ) : (
                <Card className="gap-2 rounded-xl py-3">
                  <CardContent className="flex flex-wrap items-center justify-between gap-2 px-4 text-xs">
                    <span className="text-muted-foreground">
                      Both proposals need a scorecard to compare metrics.
                    </span>
                    <div className="flex items-center gap-2">
                      {leftProposal && leftProposal.scorecard === null ? (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={
                            evaluateMutation.isPending &&
                            evaluatingRef === leftProposal.ref
                          }
                          onClick={() => handleEvaluate(leftProposal.ref)}
                        >
                          Evaluate A
                        </Button>
                      ) : null}
                      {rightProposal &&
                      rightProposal.scorecard === null &&
                      rightProposal.ref !== leftProposal?.ref ? (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={
                            evaluateMutation.isPending &&
                            evaluatingRef === rightProposal.ref
                          }
                          onClick={() => handleEvaluate(rightProposal.ref)}
                        >
                          Evaluate B
                        </Button>
                      ) : null}
                    </div>
                  </CardContent>
                </Card>
              )}
            </>
          )}
        </section>
      </div>
    </SidePanel>
  );
}
