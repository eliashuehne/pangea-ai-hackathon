import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { ApiError } from "@/app/api/client";
import {
  activePlannerRun,
  plannerApi,
  plannerKeys,
  useLatestPlannerRun,
  useProposals,
  useSelectProposal,
  useStartPlannerRun,
  type PlannerRun,
  type ProposalSummary,
} from "@/app/api/planner";
import { useQueryClient } from "@tanstack/react-query";
import { twin, useTwin } from "../core/store";

export type PlanAlgo = "default" | "smart";

function pickBest(list: ProposalSummary[]): ProposalSummary | null {
  if (!list.length) return null;
  return [...list].sort((a, b) => {
    const scA = a.scorecard?.overall_score ?? -1;
    const scB = b.scorecard?.overall_score ?? -1;
    if (scA !== scB) return scB - scA;
    return b.created_at.localeCompare(a.created_at);
  })[0];
}

export function usePlanMode(project: string, recording: boolean) {
  const client = useQueryClient();
  const twinProposal = useTwin((s) => s.proposal);
  const proposalsQuery = useProposals(project, !recording);
  const latestRunQuery = useLatestPlannerRun(project, !recording);
  const startRun = useStartPlannerRun(project);
  const selectProposal = useSelectProposal(project);

  const [popoverOpen, setPopoverOpen] = useState(false);
  const [minimized, setMinimized] = useState(false);
  const [requestedAlgo, setRequestedAlgo] = useState<PlanAlgo | null>(null);
  const autoAppliedRun = useRef<string | null>(null);
  const startedFromSwitch = useRef<string | null>(null);

  const proposals = proposalsQuery.data?.proposals ?? [];
  const activeRef = twinProposal ?? proposalsQuery.data?.selected_proposal ?? proposals.find((p) => p.selected)?.ref ?? null;
  const smartProposals = useMemo(() => proposals.filter((p) => p.kind === "smart"), [proposals]);
  const defaultProposals = useMemo(
    () => proposals.filter((p) => p.kind !== "smart"),
    [proposals],
  );

  const latestRun: PlannerRun | null = latestRunQuery.data ?? null;
  const runBusy = activePlannerRun(latestRun) || startRun.isPending;

  const currentAlgo: PlanAlgo = useMemo(() => {
    if (requestedAlgo) return requestedAlgo;
    if (activeRef?.startsWith("proposals/smart-")) return "smart";
    return "default";
  }, [activeRef, requestedAlgo]);

  // Background runs only open the popover when the user switches to Smart.
  useEffect(() => {
    if (activePlannerRun(latestRun) && latestRun?.mode === "smart" && !latestRun.raw?.background) {
      setPopoverOpen(true);
    }
  }, [latestRun]);

  // When a triggered planner run completes, auto-select its top proposal and reveal it in Plan mode.
  useEffect(() => {
    if (!latestRun || latestRun.status !== "completed") return;
    if (autoAppliedRun.current === latestRun.id) return;
    if (latestRun.raw?.background && startedFromSwitch.current !== latestRun.id) return;
    if (startedFromSwitch.current !== latestRun.id && !popoverOpen) return;
    autoAppliedRun.current = latestRun.id;

    const matching = proposals.filter((p) => latestRun.proposals.includes(p.ref));
    const winner = pickBest(matching) ?? (latestRun.proposals[0] ? { ref: latestRun.proposals[0] } as ProposalSummary : null);
    if (winner) {
      twin.setProposal(winner.ref);
      twin.set({ mode: "plan" });
      selectProposal.mutate(winner.ref);
      setRequestedAlgo(latestRun.mode === "smart" ? "smart" : "default");
    }
  }, [latestRun, popoverOpen, proposals, selectProposal]);

  const triggerRun = (mode: "quick" | "smart") => {
    setMinimized(false);
    setPopoverOpen(true);
    setRequestedAlgo(mode === "smart" ? "smart" : "default");
    plannerApi
      .startRun(project, mode)
      .then((run) => {
        startedFromSwitch.current = run.id;
        client.setQueryData(plannerKeys.latestRun(project), run);
        if (run.status === "completed") {
          void client.invalidateQueries({ queryKey: plannerKeys.proposals(project) });
        }
      })
      .catch((error) => {
        setPopoverOpen(false);
        setRequestedAlgo(null);
        if (error instanceof ApiError && error.status === 403) {
          toast.info("Generating new plans is available on the team workspace.");
        } else {
          toast.error("Could not start plan generation", {
            description: error instanceof ApiError ? error.message : String(error),
          });
        }
      });
  };

  const setAlgo = (algo: PlanAlgo) => {
    twin.set({ mode: "plan" });
    setRequestedAlgo(algo);
    if (algo === "smart") {
      const best = pickBest(smartProposals);
      if (best) {
        twin.setProposal(best.ref);
        selectProposal.mutate(best.ref);
        return;
      }
      if (activePlannerRun(latestRun) && latestRun?.mode === "smart") {
        startedFromSwitch.current = latestRun.id;
        setMinimized(false);
        setPopoverOpen(true);
        return;
      }
      triggerRun("smart");
      return;
    }

    const bestDefault = pickBest(defaultProposals);
    if (bestDefault) {
      twin.setProposal(bestDefault.ref);
      selectProposal.mutate(bestDefault.ref);
      return;
    }
    if (activePlannerRun(latestRun) && latestRun?.mode === "quick") {
      setMinimized(false);
      setPopoverOpen(true);
      return;
    }
    triggerRun("quick");
  };

  const chooseProposal = (ref: string) => {
    twin.setProposal(ref);
    twin.set({ mode: "plan" });
    setRequestedAlgo(ref.startsWith("proposals/smart-") ? "smart" : "default");
    selectProposal.mutate(ref);
  };

  return {
    algo: currentAlgo,
    busy: runBusy,
    setAlgo,
    latestRun,
    proposals,
    smartProposals,
    activeRef,
    chooseProposal,
    popoverOpen,
    setPopoverOpen,
    minimized,
    setMinimized,
    retry: () => triggerRun(currentAlgo === "smart" ? "smart" : "quick"),
  };
}
