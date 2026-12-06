import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/app/api/client";
import { useProject } from "@/app/api/hooks";
import type { CityMeta } from "../api";
import type { SurfaceMountProps } from "../core/surface";
import { closeProposalFlight, startProposalFlight } from "../tour/proposal";
import { currentChanges } from "../tour/saveCity";
import { ui } from "./ui";
import { pickBest, type usePlanMode } from "./usePlanMode";

export function useSelectedProposalFlight(
  props: SurfaceMountProps, meta: CityMeta | null, plan: ReturnType<typeof usePlanMode>, enabled: boolean,
) {
  const client = useQueryClient();
  const revision = useProject(props.project).data?.revision;
  const [story, setStory] = useState<"default" | "smart">("default");
  const storyRef = useRef(story);
  const pending = useRef<AbortController | null>(null);
  const waiting = useRef(false);
  const latest = useRef({ props, meta, plan, revision, enabled });
  latest.current = { props, meta, plan, revision, enabled };

  useEffect(() => () => {
    pending.current?.abort();
    waiting.current = false;
    closeProposalFlight(props.project, false);
  }, [props.project]);

  async function start(fallbackPlan = false) {
    const captured = latest.current;
    const { props, meta, revision, plan, enabled } = captured;
    if (!enabled || revision == null || !meta) return false;
    if (pending.current) return true;
    const requestedStory = storyRef.current;
    const wantsSmartPlan = requestedStory === "smart" && !fallbackPlan;
    const selected = plan.proposals.find((item) => item.ref === plan.activeRef);
    const chosenSmart = selected?.kind === "smart" ? selected
      : plan.smartProposals.find((item) => item.ref === plan.latestRun?.proposals[0]) ?? pickBest(plan.smartProposals);
    if (wantsSmartPlan && !chosenSmart) {
      waiting.current = true;
      void Promise.resolve(plan.setAlgo("smart")).then((started) => {
        if (started === false && waiting.current) {
          ui.toast("The Smart plan is unavailable. Playing the Default flight.");
          void startRef.current(true);
        }
      });
      ui.toast("Preparing the Smart plan before the flight.");
      return true;
    }
    waiting.current = false;
    const ctl = new AbortController();
    pending.current = ctl;
    const chosenDefault = selected && selected.kind !== "smart" ? selected
      : pickBest(plan.proposals.filter((item) => item.kind !== "smart"));
    const ref = (wantsSmartPlan ? chosenSmart : chosenDefault)?.ref ?? null;
    const label = wantsSmartPlan ? "Smart plan" : "Default plan";
    void (async () => {
      ui.toast("Finding changes for the flight", 2500);
      try {
        const fallback = await api.getProposalFlight(props.project, revision, ref, ctl.signal);
        if (!fallback.stops.length) {
          if (!ctl.signal.aborted) ui.toast("This proposal has no mapped changes to fly over.");
          return;
        }
        // Replays reuse the same directed storyboard. A slow or unavailable provider leaves
        // the deterministic story ready to play, while the request can finish for next time.
        const directed = wantsSmartPlan ? client.fetchQuery({
          queryKey: ["proposal-flight", props.project, fallback.baseline_commit, fallback.proposal_commit, 1],
          queryFn: async ({ signal }) => {
            const read = () => api.getProposalFlight(props.project, revision, fallback.proposal_commit, signal, "read-smart");
            let result = await read();
            if (result.story_status === "default" || result.story_status === "failed") {
              result = await api.getProposalFlight(props.project, revision, fallback.proposal_commit, signal, "generate-smart");
            }
            for (let attempt = 0; attempt < 30 && !signal.aborted; attempt++) {
              if (result.story_status !== "queued" && result.story_status !== "running") return result;
              if (!ctl.signal.aborted && pending.current === ctl && result.story_status === "running") ui.toast("Writing the Smart story", 1500);
              await new Promise((resolve) => setTimeout(resolve, 1000));
              result = await read();
            }
            return result;
          },
          staleTime: 3000, retry: false,
        }).catch(() => null) : Promise.resolve(null);
        if (wantsSmartPlan) ui.toast("Preparing the Smart story", 5000);
        let timer: ReturnType<typeof setTimeout> | undefined;
        const storyboard = await Promise.race([
          directed,
          new Promise<null>((resolve) => { timer = setTimeout(() => resolve(null), 5000); }),
        ]);
        if (timer) clearTimeout(timer);
        if (ctl.signal.aborted || latest.current.revision !== revision
            || currentChanges(props.project)) return;
        const flight = storyboard?.story === "smart" && storyboard.stops.length && storyboard.baseline_commit === fallback.baseline_commit
          && storyboard.proposal_commit === fallback.proposal_commit ? storyboard : fallback;
        const gridIds = props.grids ?? [];
        const hazards = Object.entries({ river: "flood_river", coast: "flood_coast", fire: "wildfire" })
          .filter(([, grid]) => gridIds.includes(grid)).map(([id]) => id);
        if (wantsSmartPlan && flight.story !== "smart") {
          ui.toast("Playing the Default story for this plan.");
        }
        const [west, south, east, north] = meta.extent;
        const { lon, lat, m_per_deg_lon, m_per_deg_lat } = meta.frame.origin;
        startProposalFlight(latest.current.props, flight, [
          lon + west / m_per_deg_lon, lat + south / m_per_deg_lat,
          lon + east / m_per_deg_lon, lat + north / m_per_deg_lat,
        ], label, hazards);
      } catch (error) {
        if (!ctl.signal.aborted) ui.toast(error instanceof ApiError ? error.message : "The proposal flight could not be loaded.");
      } finally {
        if (pending.current === ctl) pending.current = null;
      }
    })();
    return true;
  }

  const startRef = useRef(start);
  startRef.current = start;
  useEffect(() => {
    if (!waiting.current) return;
    if (plan.latestRun?.mode === "smart" && (plan.latestRun.status === "queued" || plan.latestRun.status === "running")) return;
    if (plan.smartProposals.length) void startRef.current();
    else if (plan.latestRun?.mode === "smart" && plan.latestRun.status === "failed") {
      ui.toast("The Smart plan is unavailable. Playing the Default flight.");
      void startRef.current(true);
    }
  }, [plan.smartProposals.length, plan.latestRun?.mode, plan.latestRun?.status]);

  function cancel() {
    const hadRequest = waiting.current || !!pending.current;
    waiting.current = false;
    pending.current?.abort();
    pending.current = null;
    return hadRequest;
  }

  function chooseStory(next: "default" | "smart") {
    cancel();
    closeProposalFlight(props.project);
    storyRef.current = next;
    setStory(next);
    void start();
  }

  return { start: () => { void start(); }, story, chooseStory, cancel, available: enabled && revision != null && meta != null };
}
