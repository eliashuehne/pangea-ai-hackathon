import { Check, ChevronDown, ChevronUp, Sparkles, X } from "lucide-react";
import { cn } from "@/lib/utils";
import type { PlannerRun, ProposalSummary } from "@/app/api/planner";

function cleanStepCopy(run: PlannerRun): { headline: string; detail: string } {
  const raw = (run.step_label ?? "").replace(/^step\s+\d+\s+of\s+\d+\s*:\s*/i, "").trim();
  const isSmart = run.mode === "smart";

  if (run.status === "queued") {
    return {
      headline: isSmart ? "Preparing Smart City Planner" : "Preparing City Plan",
      detail: "Loading hazard zones, transit corridors, and neighborhood capacity…",
    };
  }
  if (run.status === "completed") {
    return {
      headline: isSmart ? "Smart Plans Ready" : "Default Plan Ready",
      detail: isSmart
        ? `Explored ${run.proposals.length} tailored city strategies and selected the top match.`
        : "Computed a balanced relocation and resilience plan for the city.",
    };
  }
  if (run.status === "failed") {
    return {
      headline: "Could not finish plan generation",
      detail: run.error ?? "An unexpected error occurred while evaluating the city.",
    };
  }

  if (/reading city|strategy specs|analyzing/i.test(raw)) {
    return {
      headline: "Studying city profile & designing strategies",
      detail: "Evaluating flood exposure, open land, and transit corridors to shape options.",
    };
  }
  if (/explaining|trade-offs|comparing/i.test(raw)) {
    return {
      headline: "Comparing outcomes & ranking strategies",
      detail: "Scoring safety, travel distance, green space, and infrastructure continuity.",
    };
  }
  if (raw) {
    return {
      headline: `Testing strategy: ${raw}`,
      detail: "Simulating resident moves, land reuse, crossings, shelters, and cooling canopy.",
    };
  }
  return {
    headline: isSmart ? "Designing Smart City Strategies" : "Computing City Plan",
    detail: "Optimizing safety, accessibility, and green resilience across the city…",
  };
}

function strategyTitle(p: ProposalSummary): string {
  if (p.strategy_name?.trim()) return p.strategy_name;
  if (p.title?.trim()) return p.title;
  return p.ref.replace(/^proposals\//, "");
}

export function SmartPlannerPopover({
  open,
  minimized,
  run,
  proposals,
  activeRef,
  onSelectProposal,
  onMinimize,
  onClose,
  onRetry,
  onOpenCompare,
}: {
  open: boolean;
  minimized: boolean;
  run: PlannerRun | null;
  proposals: ProposalSummary[];
  activeRef: string | null;
  onSelectProposal: (ref: string) => void;
  onMinimize: (minimized: boolean) => void;
  onClose: () => void;
  onRetry: () => void;
  onOpenCompare: () => void;
}) {
  if (!open || !run) return null;

  const isRunning = run.status === "queued" || run.status === "running";
  const isCompleted = run.status === "completed";
  const isFailed = run.status === "failed";
  const pct = isCompleted
    ? 100
    : run.steps_total > 0
      ? Math.max(8, Math.min(96, Math.round((run.step_index / run.steps_total) * 100)))
      : 15;
  const copy = cleanStepCopy(run);

  const generatedProposals = proposals.filter((p) => run.proposals.includes(p.ref));
  const bestScore = generatedProposals.reduce<number | null>((acc, p) => {
    const s = p.scorecard?.overall_score;
    if (s == null) return acc;
    return acc == null ? s : Math.max(acc, s);
  }, null);

  if (minimized) {
    return (
      <div className="fixed top-5 right-6 z-30 animate-in fade-in slide-in-from-top-2 duration-200">
        <button
          type="button"
          onClick={() => onMinimize(false)}
          className="flex items-center gap-2.5 rounded-full border border-black/10 bg-white/90 px-4 py-2 text-sm font-medium text-zinc-900 shadow-lg backdrop-blur-xl transition hover:bg-white dark:border-white/15 dark:bg-zinc-900/90 dark:text-zinc-100"
        >
          <span className="relative flex h-2.5 w-2.5">
            {isRunning ? (
              <>
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
                <span className="relative inline-flex h-2.5 w-2.5 rounded-full bg-emerald-500" />
              </>
            ) : (
              <span className={cn("relative inline-flex h-2.5 w-2.5 rounded-full", isFailed ? "bg-red-500" : "bg-emerald-500")} />
            )}
          </span>
          <Sparkles className="h-3.5 w-3.5 text-emerald-600 dark:text-emerald-400" />
          <span>{copy.headline}</span>
          {isRunning && run.steps_total > 0 ? (
            <span className="rounded-full bg-black/5 px-2 py-0.5 text-xs text-zinc-600 tabular-nums dark:bg-white/10 dark:text-zinc-300">
              {run.step_index}/{run.steps_total}
            </span>
          ) : null}
          <ChevronDown className="h-3.5 w-3.5 text-zinc-500" />
        </button>
      </div>
    );
  }

  return (
    <div className="fixed top-5 right-6 z-30 w-[min(440px,calc(100vw-32px))] animate-in fade-in slide-in-from-top-3 duration-300">
      <div className="overflow-hidden rounded-2xl border border-black/10 bg-white/92 text-zinc-900 shadow-2xl backdrop-blur-xl dark:border-white/15 dark:bg-zinc-900/92 dark:text-zinc-100">
        {/* Top shimmer accent bar */}
        <div className="h-1 w-full bg-zinc-200/80 dark:bg-zinc-800">
          <div
            className={cn(
              "h-full bg-gradient-to-r from-emerald-500 via-teal-400 to-emerald-600 transition-all duration-700 ease-out",
              isRunning && "o2-shimmer",
              isFailed && "from-red-500 to-red-600",
            )}
            style={{ width: `${pct}%` }}
          />
        </div>

        <div className="grid gap-3 p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="flex items-start gap-3">
              <div
                className={cn(
                  "mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl",
                  isFailed
                    ? "bg-red-500/10 text-red-600 dark:text-red-400"
                    : "bg-emerald-500/12 text-emerald-600 dark:text-emerald-400",
                )}
              >
                {isCompleted ? (
                  <Check className="h-4.5 w-4.5 stroke-[2.4]" />
                ) : (
                  <Sparkles className={cn("h-4.5 w-4.5", isRunning && "animate-pulse")} />
                )}
              </div>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="text-sm font-semibold leading-tight">{copy.headline}</h3>
                  {isRunning && run.steps_total > 0 ? (
                    <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-700 tabular-nums dark:text-emerald-300">
                      Step {Math.max(1, run.step_index)} of {run.steps_total}
                    </span>
                  ) : null}
                  {isCompleted && bestScore != null ? (
                    <span className="rounded-full bg-emerald-500/12 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 tabular-nums dark:text-emerald-300">
                      Top score {bestScore.toFixed(0)}/100
                    </span>
                  ) : null}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                  {copy.detail}
                </p>
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                onClick={() => onMinimize(true)}
                aria-label="Minimize progress"
                title="Minimize"
                className="flex h-7 w-7 items-center justify-center rounded-full text-zinc-500 transition hover:bg-black/5 hover:text-zinc-800 dark:hover:bg-white/10 dark:hover:text-zinc-100"
              >
                <ChevronUp className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close"
                title="Close"
                className="flex h-7 w-7 items-center justify-center rounded-full text-zinc-500 transition hover:bg-black/5 hover:text-zinc-800 dark:hover:bg-white/10 dark:hover:text-zinc-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {/* Live step track */}
          {isRunning ? (
            <div className="grid gap-1.5">
              <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-200/80 dark:bg-zinc-800">
                <div
                  className="o2-shimmer h-full rounded-full bg-gradient-to-r from-emerald-500 via-teal-400 to-emerald-600 transition-all duration-700 ease-out"
                  style={{ width: `${pct}%` }}
                />
              </div>
              <div className="flex items-center justify-between text-[11px] text-zinc-500 dark:text-zinc-400">
                <span className="flex items-center gap-1.5">
                  <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" />
                  Live simulation running
                </span>
                <span className="tabular-nums">{pct}%</span>
              </div>
            </div>
          ) : null}

          {/* Strategy chips appear live as each option finishes */}
          {generatedProposals.length > 0 ? (
            <div className="grid gap-1.5">
              <span className="text-[11px] font-medium text-zinc-500 dark:text-zinc-400">
                {isCompleted ? "Switch strategy on the map" : "Strategies ready so far"}
              </span>
              <div className="flex flex-wrap gap-1.5">
                {generatedProposals.map((p) => {
                  const active = p.ref === activeRef;
                  return (
                    <button
                      key={p.ref}
                      type="button"
                      onClick={() => onSelectProposal(p.ref)}
                      className={cn(
                        "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition animate-in fade-in zoom-in-95 duration-200",
                        active
                          ? "border-emerald-600 bg-emerald-600 text-white shadow-sm"
                          : "border-black/10 bg-black/[0.03] text-zinc-800 hover:bg-black/[0.07] dark:border-white/15 dark:bg-white/[0.06] dark:text-zinc-200",
                      )}
                    >
                      <span>{strategyTitle(p)}</span>
                      {p.scorecard ? (
                        <span
                          className={cn(
                            "rounded-full px-1.5 py-0.2 text-[10px] tabular-nums",
                            active ? "bg-white/20 text-white" : "bg-black/5 text-zinc-600 dark:bg-white/10 dark:text-zinc-300",
                          )}
                        >
                          {p.scorecard.overall_score.toFixed(0)}
                        </span>
                      ) : null}
                    </button>
                  );
                })}
              </div>
            </div>
          ) : null}

          {isCompleted && run.summary ? (
            <p className="rounded-xl bg-black/[0.035] px-3 py-2 text-xs leading-relaxed text-zinc-700 dark:bg-white/[0.05] dark:text-zinc-300">
              {run.summary}
            </p>
          ) : null}

          {isCompleted || isFailed ? (
            <div className="flex items-center justify-end gap-2 pt-0.5">
              {isFailed ? (
                <button
                  type="button"
                  onClick={onRetry}
                  className="rounded-full bg-zinc-900 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-zinc-800 dark:bg-zinc-100 dark:text-zinc-900"
                >
                  Try again
                </button>
              ) : (
                <>
                  <button
                    type="button"
                    onClick={onOpenCompare}
                    className="rounded-full border border-black/10 px-3 py-1.5 text-xs font-medium text-zinc-700 transition hover:bg-black/5 dark:border-white/15 dark:text-zinc-200 dark:hover:bg-white/10"
                  >
                    Compare details
                  </button>
                  <button
                    type="button"
                    onClick={onClose}
                    className="rounded-full bg-emerald-600 px-3.5 py-1.5 text-xs font-medium text-white transition hover:bg-emerald-700"
                  >
                    Done
                  </button>
                </>
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
