// A proposal supplies moves in map mode. A flight supplies its own routes and timed playback.

import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { api } from "@/app/api/client";
import { useProject } from "@/app/api/hooks";
import { getLayer } from "../../api";
import { twin, useTwin } from "../../core/store";
import type { TourEngine } from "../../tour/engine";
import { moveFlow, useProposalFlight } from "../../tour/proposal";
import { useCityChanges } from "../../tour/saveCity";
import { tourOf, useTourState } from "../../tour/tours";
import { createLookup, polygonsOf } from "../plan/geometry";
import type { LayerContext, LayerDef } from "../types";
import { MovesScene } from "./MovesScene";
import type { MoveFlow } from "./model";

type Context = Pick<LayerContext, "project" | "meta" | "time" | "buildings">;
type Freed = (east: number, north: number) => boolean;

function Draw({ project, meta, time, buildings, flows }: Context & { flows: MoveFlow[] }) {
  const proposal = useTwin((s) => s.proposal);
  const [mask, setMask] = useState<{ proposal: string | null; contains: Freed }>();
  useEffect(() => {
    const ctl = new AbortController();
    getLayer(project, "plan.freed_land", ctl.signal, proposal).then(
      (fc) => {
        if (ctl.signal.aborted) return;
        const find = createLookup(fc.features.flatMap((f) => polygonsOf(meta, f).map((poly) => ({ poly, item: true }))));
        setMask({ proposal, contains: (east, north) => !!find(east, north) });
      },
      () => { if (!ctl.signal.aborted) setMask({ proposal, contains: () => false }); },
    );
    return () => ctl.abort();
  }, [project, meta, proposal]);
  return mask?.proposal === proposal
    ? <MovesScene meta={meta} flows={flows} time={time} buildings={buildings} freed={mask.contains} />
    : null;
}

function MapMoves(context: Context) {
  const { project } = context;
  const proposal = useTwin((s) => s.proposal);
  const wanted = useTwin((s) => !!s.on.moves && s.mode === "plan");
  const revision = useProject(project).data?.revision;
  const data = useQuery({
    queryKey: ["proposal-map-moves", project, revision, proposal],
    queryFn: ({ signal }) => api.getProposalFlight(project, revision!, proposal, signal),
    enabled: wanted && revision != null,
    staleTime: proposal == null ? 0 : Infinity,
    retry: false,
  }).data;
  const flows = useMemo(() => data?.moves.flatMap(moveFlow), [data]);
  useEffect(() => {
    if (!wanted || !flows?.length) return;
    twin.set({ progress: { moves: 0 } });
    twin.set({ on: { moves: true } });
  }, [wanted, flows]);
  return wanted && flows?.length ? <Draw {...context} flows={flows} /> : null;
}

function Told({ tour, scripted, ...context }: Context & { tour: TourEngine; scripted: boolean }) {
  const state = useTourState(tour);
  const flows = state.index >= 0 ? tour.scenes[state.index].moves : undefined;
  if (scripted || (state.index >= 0 && state.phase !== "idle" && !state.holding)) {
    return flows?.length ? <Draw {...context} flows={flows} /> : null;
  }
  return <MapMoves {...context} />;
}

function Scene({ project, meta, time, generated, buildings }: LayerContext) {
  const playback = useProposalFlight(project);
  const changes = useCityChanges(project);
  const authored = tourOf(project);
  const tour = playback?.tour ?? authored;
  if (!generated || (changes && !playback)) return null;
  const context = { project, meta, time, buildings };
  const params = new URLSearchParams(window.location.search);
  const authoredRecording = ["shot", "scene", "tour", "autoplay", "film"].some((key) => params.has(key));
  return tour ? <Told {...context} tour={tour} scripted={!!playback || authoredRecording} /> : <MapMoves {...context} />;
}

const layer: LayerDef = {
  id: "moves",
  order: 60,
  controls: [{ id: "moves", label: "Moves of residents", note: "animates moves from the selected plan", group: "plan", duration_s: 9, fade_s: 1 }],
  Scene,
};

export default layer;
