import {
  Grid2x2Plus,
  Info,
  Loader2,
  LocateFixed,
  MousePointer2,
  RotateCcw,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { toast } from "sonner";
import { useReceipts } from "@/app/api/hooks";
import { ReceiptChip } from "@/app/components/ReceiptChip";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Slider } from "@/components/ui/slider";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { CityMeta } from "../api";
import {
  useEvaluation,
  useImpactModel,
  useImpactObjects,
  useOptimization,
  type Action,
  type Evaluation,
  type ImpactModel,
  type ImpactObject,
  type KpiDef,
  type KpiResult,
  type Weights,
} from "./api";
import {
  applyCandidate,
  dropAction,
  removeObject,
  resetPlannerFor,
  resetToPlan,
  sceneObjects,
  setPlanner,
  undo,
  usePlanner,
  withMove,
} from "./store";
import { EFFECT_CLASS, formatDelta, formatScore, formatValue, scoreClass, typeStyle, unitLabel } from "./style";

const EMPTY: ImpactObject[] = [];
const glass = "border-border/70 bg-background/80 shadow-lg backdrop-blur-md";

/** The Planner switch for the twin's header. */
export function PlannerToggle() {
  const on = usePlanner((s) => s.on);
  return (
    <Button
      variant={on ? "default" : "outline"}
      size="sm"
      aria-pressed={on}
      onClick={() => setPlanner({ on: !on })}
      className={cn("pointer-events-auto h-9 rounded-lg shadow-lg", !on && "border-border/70 bg-background/75 backdrop-blur-md")}
    >
      <Grid2x2Plus /> Planner
    </Button>
  );
}

/** Toolbar and results panel of the Planner, floating over the canvas. */
export function PlannerPanels({ project, meta }: { project: string; meta?: CityMeta }) {
  useEffect(() => resetPlannerFor(project), [project]);
  const on = usePlanner((s) => s.on);
  return on && meta ? <PlannerOn project={project} /> : null;
}

function defaultWeights(model: ImpactModel, weights: Weights): Weights {
  return Object.fromEntries(model.groups.filter((g) => g.weighted).map((g) => [g.key, weights[g.key] ?? g.default_weight ?? 1]));
}

/** Publishes the evaluate request, 150 ms after the last change, so that scene and panel share one query. */
function useEvalBody(model: ImpactModel | undefined, objects: ImpactObject[]) {
  const actions = usePlanner((s) => s.actions);
  const live = usePlanner((s) => s.live);
  const weights = usePlanner((s) => s.weights);
  useEffect(() => {
    if (!model) return;
    const list = live ? withMove(actions, live.key, live.to, objects) : actions;
    const body = { baseline: model.baseline.key, actions: list, weights: defaultWeights(model, weights), include_cells: true };
    const t = setTimeout(() => setPlanner({ evalBody: body }), 150);
    return () => clearTimeout(t);
  }, [model, objects, actions, live, weights]);
}

function PlannerOn({ project }: { project: string }) {
  const modelQ = useImpactModel(project, true);
  const objectsQ = useImpactObjects(project, true);
  const model = modelQ.data;
  const objects = objectsQ.data?.objects ?? EMPTY;
  useEvalBody(model, objects);
  const evalQ = useEvaluation(project, usePlanner((s) => s.evalBody));
  const optQ = useOptimization(project, usePlanner((s) => s.optimize));

  useEffect(() => {
    if (optQ.error) toast.error(`Optimizer: ${optQ.error.message}`);
  }, [optQ.error]);

  const error = modelQ.error ?? objectsQ.error;
  return (
    <>
      <Toolbar model={model} objects={objects} optimizing={optQ.isFetching} />
      <Card className={cn("absolute top-20 right-4 max-h-[calc(100%-15.5rem)] w-[26rem] gap-4 overflow-y-auto px-4 py-4", glass)}>
        {error ? (
          <Alert variant="destructive">
            <ShieldAlert />
            <AlertTitle>The impact API is not available</AlertTitle>
            <AlertDescription>{error.message}</AlertDescription>
          </Alert>
        ) : !model ? (
          <p className="text-muted-foreground flex items-center gap-2 text-sm">
            <Loader2 className="size-4 animate-spin" /> Loading the impact model
          </p>
        ) : (
          <Results
            project={project}
            model={model}
            objects={objects}
            evaluation={evalQ.data}
            loading={evalQ.isFetching}
            evalError={evalQ.error}
            optimization={optQ.data}
            optimizing={optQ.isFetching}
          />
        )}
      </Card>
    </>
  );
}

// ---- Toolbar ---------------------------------------------------------------

function Toolbar({ model, objects, optimizing }: { model?: ImpactModel; objects: ImpactObject[]; optimizing: boolean }) {
  const tool = usePlanner((s) => s.tool);
  const sizes = usePlanner((s) => s.sizes);
  const selected = usePlanner((s) => s.selected);
  const actions = usePlanner((s) => s.actions);
  const pastCount = usePlanner((s) => s.past.length);
  const weights = usePlanner((s) => s.weights);
  const all = useMemo(() => sceneObjects(objects, actions, null), [objects, actions]);
  const sel = all.find((o) => o.key === selected && o.status !== "removed");
  const type = model?.object_types.find((t) => t.key === (tool === "select" ? sel?.type : tool));
  const size = type ? (sizes[type.key] ?? type.default_size) : 0;

  const optimize = (forKey: string | null) => {
    if (!model || !type) return;
    const target = forKey ? all.find((o) => o.key === forKey) : null;
    setPlanner({
      optimizeFor: forKey,
      showHeat: true,
      optimize: {
        baseline: model.baseline.key,
        object_type: type.key,
        size: target ? target.size : size,
        move_object_id: target?.planObject ? target.key : null,
        weights: defaultWeights(model, weights),
        top_k: 5,
        min_separation_m: 500,
        exclude: null,
      },
    });
  };

  const hint = !model
    ? "Waiting for the impact model."
    : tool === "select"
      ? "Click an object to select it, drag it to move it."
      : type
        ? `Click the ground to place a ${type.label.toLowerCase()} of ${size.toLocaleString("en-US")} ${unitLabel(type.size_unit)}, or drag an existing one.`
        : "";

  return (
    <div className="pointer-events-none absolute inset-x-0 bottom-10 flex flex-col items-center gap-2 px-4">
      {sel ? (
        <Card className={cn("pointer-events-auto flex-row items-center gap-2 px-3 py-2 text-sm", glass)}>
          <span className="size-2.5 rounded-full" style={{ background: typeStyle(sel.type).color }} />
          <span className="font-medium">{sel.label || model?.object_types.find((t) => t.key === sel.type)?.label}</span>
          <span className="text-muted-foreground">
            {sel.size.toLocaleString("en-US")} {unitLabel(sel.sizeUnit || model?.object_types.find((t) => t.key === sel.type)?.size_unit || "")}
          </span>
          {sel.status !== "plan" ? <Badge variant="secondary">{sel.status}</Badge> : null}
          <Button size="sm" variant="outline" className="h-7" disabled={!model || optimizing} onClick={() => optimize(sel.key)}>
            <LocateFixed /> Find a better place
          </Button>
          <Button size="sm" variant="ghost" className="h-7" onClick={() => removeObject(sel.key, objects)}>
            <Trash2 /> Remove
          </Button>
          <Button size="icon-sm" variant="ghost" className="size-7" aria-label="Clear selection" onClick={() => setPlanner({ selected: null })}>
            <X />
          </Button>
        </Card>
      ) : null}
      <Card className={cn("pointer-events-auto flex-row flex-wrap items-center justify-center gap-2 px-2 py-2", glass)}>
        <ToggleGroup type="single" value={tool} onValueChange={(v) => v && setPlanner({ tool: v })} aria-label="Planner tool">
          <ToggleGroupItem value="select" aria-label="Select and move">
            <MousePointer2 /> Select
          </ToggleGroupItem>
          {model?.object_types.map((t) => {
            const { icon: Icon, color } = typeStyle(t.key);
            return (
              <ToggleGroupItem key={t.key} value={t.key} aria-label={t.label} title={t.allowed_in_zone ? `${t.label}: may stand in a counted zone` : `${t.label}: not in a counted zone`}>
                <Icon style={{ color }} /> {t.label}
              </ToggleGroupItem>
            );
          })}
        </ToggleGroup>
        {tool !== "select" && type ? (
          <div className="flex items-center gap-1.5">
            <Label htmlFor="planner-size" className="text-muted-foreground text-xs">Size</Label>
            <Input
              id="planner-size"
              type="number"
              min={type.min_size}
              step={type.min_size}
              value={size}
              onChange={(e) => {
                const v = Number(e.target.value);
                if (Number.isFinite(v)) setPlanner((s) => ({ sizes: { ...s.sizes, [type.key]: Math.max(type.min_size, v) } }));
              }}
              className="h-8 w-24"
            />
            <span className="text-muted-foreground text-xs">{unitLabel(type.size_unit)}</span>
          </div>
        ) : null}
        <Separator orientation="vertical" className="h-6" />
        <Button size="sm" disabled={!model || !type || tool === "select" || optimizing} onClick={() => optimize(null)}>
          {optimizing ? <Loader2 className="animate-spin" /> : <Sparkles />} Find the best place
        </Button>
        <Button size="icon-sm" variant="ghost" aria-label="Undo" title="Undo" disabled={!pastCount} onClick={undo}>
          <Undo2 />
        </Button>
        <Button size="icon-sm" variant="ghost" aria-label="Reset to the plan" title="Reset to the plan" disabled={!actions.length} onClick={resetToPlan}>
          <RotateCcw />
        </Button>
      </Card>
      <p className="text-[11px] text-white/85 [text-shadow:0_1px_2px_rgb(0_0_0/0.7)]">{hint}</p>
    </div>
  );
}

// ---- Results ---------------------------------------------------------------

/** Colours of the heat map ramp, the same stops as the shader in PlannerScene. */
const RAMP = "linear-gradient(90deg, rgb(41 13 92), rgb(158 31 133) 33%, rgb(245 107 51) 66%, rgb(255 235 107))";

function HeatLegend({ encoding }: { encoding: { score_min?: number; score_max?: number } }) {
  return (
    <div className="grid gap-1">
      <div className="h-2 rounded-full" style={{ background: RAMP }} />
      <div className="text-muted-foreground flex justify-between font-mono text-[10px]">
        <span>{encoding.score_min != null ? formatScore(encoding.score_min) : "low"}</span>
        <span>score of the place</span>
        <span>{encoding.score_max != null ? formatScore(encoding.score_max) : "high"}</span>
      </div>
    </div>
  );
}

/** Shown while the optimizer runs (1 to 10 s); the scene stays usable meanwhile. */
function OptimizerProgress() {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, []);
  return (
    <section className="grid gap-2 rounded-md border border-yellow-300/30 bg-yellow-300/5 px-3 py-2">
      <p className="flex items-center gap-2 text-xs font-medium">
        <Loader2 className="size-3.5 animate-spin" /> Searching the best place, {seconds} s
      </p>
      <div className="bg-muted h-1 overflow-hidden rounded-full">
        <div className="h-full w-1/3 animate-pulse rounded-full" style={{ background: RAMP }} />
      </div>
      <p className="text-muted-foreground text-[11px]">The optimizer scores every allowed cell, grows the best footprints and improves them by swaps. This takes 1 to 10 s; the city stays usable.</p>
    </section>
  );
}

function Results({
  project,
  model,
  objects,
  evaluation,
  loading,
  evalError,
  optimization,
  optimizing,
}: {
  project: string;
  model: ImpactModel;
  objects: ImpactObject[];
  evaluation?: Evaluation;
  loading: boolean;
  evalError: Error | null;
  optimization?: ReturnType<typeof useOptimization>["data"];
  optimizing: boolean;
}) {
  const receiptsQ = useReceipts(project, true);
  const receipts = useMemo(() => new Map((receiptsQ.data?.receipts ?? []).map((r) => [r.call_id, r])), [receiptsQ.data]);
  const kpiDefs = useMemo(() => new Map(model.kpis.map((k) => [k.key, k])), [model]);
  const results = useMemo(() => new Map((evaluation?.kpis ?? []).map((k) => [k.key, k])), [evaluation]);
  const lockDefs = useMemo(() => new Map(model.locks.map((l) => [l.key, l])), [model]);
  const failing = evaluation?.locks.filter((l) => !l.ok) ?? [];
  const score = evaluation?.score;

  return (
    <div className="grid gap-4">
      <header className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base leading-tight font-semibold">Scenario against the plan</h2>
          <p className="text-muted-foreground text-xs">
            Baseline {model.baseline.label}, reference {model.baseline.reference}
            {evaluation ? `, evaluated in ${evaluation.elapsed_ms} ms` : ""}
          </p>
          {model.illustrative || evaluation?.illustrative ? (
            <Badge variant="outline" className="mt-1 border-amber-400/40 text-amber-300">Illustrative example values</Badge>
          ) : null}
        </div>
        <div className="shrink-0 text-right" title="Weighted sum of the group scores; a ranking aid, the parameters below are the result">
          <div className="text-muted-foreground flex items-center justify-end gap-1 text-[10px] tracking-wider uppercase">
            {loading ? <Loader2 className="size-3 animate-spin" /> : null} Score
          </div>
          <div className={cn("font-mono text-sm font-semibold", scoreClass(score?.total))}>{formatScore(score?.total)}</div>
        </div>
      </header>

      {evalError ? (
        <Alert variant="destructive">
          <ShieldAlert />
          <AlertTitle>Evaluation failed</AlertTitle>
          <AlertDescription>{evalError.message}</AlertDescription>
        </Alert>
      ) : null}

      {evaluation ? (
        <section className="grid gap-2">
          <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Locks</h3>
          <div className="flex flex-wrap gap-1.5">
            {evaluation.locks.map((l) => (
              <Tooltip key={l.key}>
                <TooltipTrigger asChild>
                  <Badge
                    tabIndex={0}
                    className={cn(
                      "border",
                      l.ok ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300" : "border-rose-500/50 bg-rose-500/20 text-rose-300",
                    )}
                  >
                    {l.ok ? <ShieldCheck /> : <ShieldAlert />} {lockDefs.get(l.key)?.label ?? l.key}
                  </Badge>
                </TooltipTrigger>
                <TooltipContent className="max-w-xs">
                  <p className="font-medium">{lockDefs.get(l.key)?.rule}</p>
                  <p className="mt-1 opacity-80">{l.detail}</p>
                </TooltipContent>
              </Tooltip>
            ))}
          </div>
          {failing.map((l) => (
            <p key={l.key} className="text-xs text-rose-300">
              {lockDefs.get(l.key)?.label ?? l.key}: {l.detail}
            </p>
          ))}
        </section>
      ) : null}

      {evaluation && (evaluation.relocations.residents > 0 || evaluation.explanations.length) ? (
        <section className="grid gap-1.5 text-sm">
          {evaluation.relocations.residents > 0 ? (
            <p className="text-orange-200">
              {evaluation.relocations.residents.toLocaleString("en-US")} residents move
              {evaluation.relocations.mean_distance_m != null ? `, mean ${Math.round(evaluation.relocations.mean_distance_m).toLocaleString("en-US")} m` : ""}
              {evaluation.relocations.max_distance_m != null ? `, longest ${Math.round(evaluation.relocations.max_distance_m).toLocaleString("en-US")} m` : ""}.
            </p>
          ) : null}
          <ul className="text-muted-foreground grid list-disc gap-1 pl-4 text-xs">
            {evaluation.explanations.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {optimizing ? <OptimizerProgress /> : optimization ? <Candidates model={model} objects={objects} optimization={optimization} kpiDefs={kpiDefs} /> : null}

      <Separator />

      <section className="grid gap-3">
        <div className="text-muted-foreground grid grid-cols-[1fr_5rem_5rem_5rem] gap-1 text-[10px] tracking-wider uppercase">
          <span>Parameter</span>
          <span className="text-right">Today</span>
          <span className="text-right">Plan</span>
          <span className="text-right">Scenario</span>
        </div>
        {model.groups.map((g) => {
          const defs = model.kpis.filter((k) => k.group === g.key);
          if (!defs.length) return null;
          const gs = score?.by_group[g.key];
          return (
            <div key={g.key} className="grid gap-1.5">
              <div className="flex items-center justify-between">
                <h3 className="text-sm font-semibold">{g.label}</h3>
                <span className={cn("font-mono text-xs", g.weighted ? scoreClass(gs) : "text-muted-foreground")}>
                  {g.weighted ? formatScore(gs) : "hard limits"}
                </span>
              </div>
              {defs.map((d) => (
                <KpiRow key={d.key} def={d} result={results.get(d.key)} model={model} />
              ))}
            </div>
          );
        })}
      </section>

      <Separator />
      <Weights model={model} />

      <Separator />
      <ActionList model={model} objects={objects} />

      {evaluation?.receipt_ids.length ? (
        <>
          <Separator />
          <section className="grid gap-1.5">
            <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Receipts of the inputs</h3>
            <div className="flex flex-wrap gap-1">
              {evaluation.receipt_ids.map((r) => (
                <ReceiptChip key={r} callId={r} receipts={receipts} />
              ))}
            </div>
          </section>
        </>
      ) : null}
    </div>
  );
}

function KpiRow({ def, result, model }: { def: KpiDef; result?: KpiResult; model: ImpactModel }) {
  const effect = result?.effect ?? (def.available ? "same" : "unavailable");
  const assumptions = def.assumption_keys.map((k) => model.assumptions.find((a) => a.key === k)).filter((a) => !!a);
  return (
    <div className={cn("rounded-md px-2 py-1.5", result && !result.lock_ok ? "bg-rose-500/10 ring-1 ring-rose-500/50" : "bg-muted/40")}>
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs leading-snug">
          {def.label}
          {def.scored === false ? (
            <span className="text-muted-foreground ml-1.5 text-[10px] whitespace-nowrap" title="Shown, but not counted in the score">not scored</span>
          ) : null}
        </p>
        <Tooltip>
          <TooltipTrigger asChild>
            <button type="button" aria-label={`Sources of ${def.label}`} className="text-muted-foreground hover:text-foreground mt-0.5 shrink-0">
              <Info className="size-3.5" />
            </button>
          </TooltipTrigger>
          <TooltipContent className="max-w-sm">
            {def.definition ? <p className="mb-1">{def.definition}</p> : null}
            <p className="font-mono text-[10px] opacity-70">{def.key}</p>
            <p className="mt-1">
              Better: {def.better}. Unit: {unitLabel(def.unit)}. Phase {def.phase}.{" "}
              {def.scored === false ? "Not counted in the score." : def.scale != null ? `Score scale ${def.scale.toLocaleString("en-US")} ${unitLabel(def.unit)}.` : ""}
            </p>
            {def.lock ? <p>Lock: {model.locks.find((l) => l.key === def.lock?.key)?.rule ?? def.lock.key}</p> : null}
            {def.calibration ? (
              <p className="mt-1">
                {def.calibration.note}: module {def.calibration.module_value ?? "n/a"}, model {def.calibration.model_value ?? "n/a"}.
              </p>
            ) : null}
            {assumptions.map((a) => (
              <p key={a.key} className="mt-1">
                Assumption {a.key} = {a.value} {a.unit}: {a.sentence} Source: {a.source}.
              </p>
            ))}
            <p className="mt-1">Receipts: {def.receipt_ids.join(", ") || "none"}</p>
          </TooltipContent>
        </Tooltip>
      </div>
      {effect === "unavailable" ? (
        <p className="text-muted-foreground mt-1 text-[11px] italic">Not available: {def.unavailable_reason ?? "inputs missing"}</p>
      ) : (
        <div className="mt-1 grid grid-cols-[1fr_5rem_5rem_5rem] items-center gap-1 font-mono text-[11px]">
          <span className={cn("w-fit rounded px-1.5 py-0.5", EFFECT_CLASS[effect])}>
            {formatDelta(result?.delta, def.unit)}
            {result?.delta_pct != null && result.delta_pct !== 0 ? ` (${result.delta_pct > 0 ? "+" : "−"}${Math.abs(result.delta_pct).toFixed(1)} %)` : ""}
          </span>
          <span className="text-muted-foreground text-right">{formatValue(result?.today, def.unit)}</span>
          <span className="text-muted-foreground text-right">{formatValue(result?.plan, def.unit)}</span>
          <span className="text-right">{formatValue(result?.scenario, def.unit)}</span>
        </div>
      )}
      {def.assumption_keys.length ? (
        <div className="mt-1 flex flex-wrap gap-1">
          {def.assumption_keys.map((k) => (
            <Badge key={k} variant="outline" className="text-muted-foreground font-mono text-[10px]">assumption {k}</Badge>
          ))}
        </div>
      ) : null}
    </div>
  );
}

function Weights({ model }: { model: ImpactModel }) {
  const weights = usePlanner((s) => s.weights);
  const groups = model.groups.filter((g) => g.weighted);
  return (
    <section className="grid gap-2">
      <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Priorities</h3>
      <p className="text-muted-foreground text-[11px]">Weights of the groups in the score. Safety and the locks are hard limits and carry no weight.</p>
      {groups.map((g) => {
        const w = weights[g.key] ?? g.default_weight ?? 1;
        return (
          <div key={g.key} className="grid grid-cols-[6.5rem_1fr_2.5rem] items-center gap-3">
            <Label htmlFor={`w-${g.key}`} className="text-xs">{g.label}</Label>
            <Slider
              id={`w-${g.key}`}
              aria-label={`Weight of ${g.label}`}
              min={0}
              max={3}
              step={0.25}
              value={[w]}
              onValueChange={([v]) => setPlanner((s) => ({ weights: { ...s.weights, [g.key]: v } }))}
            />
            <span className="text-muted-foreground text-right font-mono text-xs">{w.toFixed(2)}</span>
          </div>
        );
      })}
    </section>
  );
}

function Candidates({
  model,
  objects,
  optimization,
  kpiDefs,
}: {
  model: ImpactModel;
  objects: ImpactObject[];
  optimization: NonNullable<ReturnType<typeof useOptimization>["data"]>;
  kpiDefs: Map<string, KpiDef>;
}) {
  const showHeat = usePlanner((s) => s.showHeat);
  const hover = usePlanner((s) => s.hoverCandidate);
  const type = model.object_types.find((t) => t.key === optimization.object_type);
  return (
    <section className="grid gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">
          {optimization.candidates.length ? "Best places" : "No place found"} for a {type?.label.toLowerCase() ?? optimization.object_type} of{" "}
          {optimization.size.toLocaleString("en-US")} {unitLabel(type?.size_unit ?? "")}
        </h3>
        <Button size="icon-sm" variant="ghost" className="size-6" aria-label="Clear the optimizer result" onClick={() => setPlanner({ optimize: null, optimizeFor: null })}>
          <X />
        </Button>
      </div>
      <div className="flex items-center justify-between gap-2">
        <Label htmlFor="planner-heat" className="text-xs">Suitability heat map</Label>
        <Switch id="planner-heat" checked={showHeat} onCheckedChange={(c) => setPlanner({ showHeat: c })} />
      </div>
      <HeatLegend encoding={optimization.suitability.encoding} />
      <p className="text-muted-foreground text-[11px]">
        {optimization.method.name}: {optimization.method.anchors_evaluated.toLocaleString("en-US")} anchors in {(optimization.method.elapsed_ms / 1000).toFixed(1)} s.
        {optimization.candidates.length ? " Click a candidate to apply it." : ""}
      </p>
      {optimization.notes?.length ? (
        <ul className={cn("grid list-disc gap-0.5 pl-4 text-[11px]", optimization.candidates.length ? "text-muted-foreground" : "text-amber-200")}>
          {optimization.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      ) : null}
      {!optimization.candidates.length && !optimization.notes?.length ? (
        <p className="text-[11px] text-amber-200">The optimizer found no place that keeps every lock.</p>
      ) : null}
      {optimization.candidates.map((c) => (
        <button
          key={c.rank}
          type="button"
          onClick={() => applyCandidate(c.geometry, objects)}
          onPointerEnter={() => setPlanner({ hoverCandidate: c.rank })}
          onPointerLeave={() => setPlanner({ hoverCandidate: null })}
          className={cn("grid gap-1 rounded-md border px-2 py-1.5 text-left transition-colors", hover === c.rank ? "border-yellow-300/60 bg-yellow-300/10" : "bg-muted/40 border-transparent")}
        >
          <span className="flex items-center justify-between text-xs">
            <span className="font-medium">#{c.rank}</span>
            <span className="flex items-center gap-1.5">
              {c.locks_ok ? <ShieldCheck className="size-3.5 text-emerald-400" /> : <ShieldAlert className="size-3.5 text-rose-400" />}
              {c.verified ? <Badge variant="secondary" className="font-mono text-[10px]">{c.receipt}</Badge> : <span className="text-muted-foreground text-[10px]">not verified</span>}
              <span className={cn("font-mono", scoreClass(c.score))}>{formatScore(c.score)}</span>
            </span>
          </span>
          <span className="text-muted-foreground flex flex-wrap gap-x-3 gap-y-0.5 text-[11px]">
            {c.kpi_deltas.map((d) => {
              const def = kpiDefs.get(d.key);
              return (
                <span key={d.key}>
                  {def?.label ?? d.key}: <span className="text-foreground font-mono">{formatDelta(d.delta, def?.unit ?? "")}</span>
                </span>
              );
            })}
          </span>
        </button>
      ))}
    </section>
  );
}

function describe(a: Action, model: ImpactModel, objects: ImpactObject[]): string {
  const type = model.object_types.find((t) => t.key === a.object_type);
  const name = (a.object_id && objects.find((o) => o.id === a.object_id)?.label) || type?.label || a.object_type;
  if (a.kind === "place") return `Place ${name.toLowerCase()}, ${a.size?.toLocaleString("en-US")} ${unitLabel(type?.size_unit ?? "")}`;
  if (a.kind === "move") return `Move ${name}`;
  if (a.kind === "remove") return `Remove ${name}`;
  return `Convert ${name}`;
}

function ActionList({ model, objects }: { model: ImpactModel; objects: ImpactObject[] }) {
  const actions = usePlanner((s) => s.actions);
  const pastCount = usePlanner((s) => s.past.length);
  return (
    <section className="grid gap-2">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Actions in the scenario</h3>
        <div className="flex gap-1">
          <Button size="sm" variant="ghost" className="h-7" disabled={!pastCount} onClick={undo}>
            <Undo2 /> Undo
          </Button>
          <Button size="sm" variant="ghost" className="h-7" disabled={!actions.length} onClick={resetToPlan}>
            <RotateCcw /> Reset to plan
          </Button>
        </div>
      </div>
      {actions.length ? (
        <ol className="grid gap-1">
          {actions.map((a, i) => {
            const { icon: Icon, color } = typeStyle(a.object_type);
            const key = a.kind === "place" ? a.id : a.object_id;
            return (
              <li key={a.id} className="bg-muted/40 flex items-center gap-2 rounded-md px-2 py-1 text-xs">
                <span className="text-muted-foreground w-4 font-mono">{i + 1}</span>
                <Icon className="size-3.5" style={{ color }} />
                <button type="button" className="flex-1 truncate text-left hover:underline" onClick={() => setPlanner({ selected: key ?? null })}>
                  {describe(a, model, objects)}
                </button>
                <Button size="icon-sm" variant="ghost" className="size-6" aria-label={`Drop action ${i + 1}`} onClick={() => dropAction(a.id)}>
                  <X />
                </Button>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="text-muted-foreground text-xs">No actions yet. The scenario equals the plan.</p>
      )}
    </section>
  );
}
