// The moves of residents as circles and dots (docs/twin-design.md, section 4; motion study, direction U1):
// a circle at the origin that shrinks, a line with an arrow, a few dots that travel along the line, a circle
// at the destination that grows, and the roofs of the buildings around the destination turn green as the dots
// arrive. The freed land turning into a park is the plan layer's part.
//
// The layer shows only the moves that are being told: a scene of the flight lists them (`moves` in a scene
// list, ../../tour/projects/<project>/), and they play with the switch "moves". Outside such a scene the
// layer draws nothing.

import { useEffect, useState } from "react";
import { getLayer } from "../../api";
import { useTwin } from "../../core/store";
import { tourOf, useTourState } from "../../tour/tours";
import { createLookup, polygonsOf } from "../plan/geometry";
import type { LayerContext, LayerDef } from "../types";
import { MovesScene } from "./MovesScene";

type Freed = (east: number, north: number) => boolean;

function Scene({ project, meta, time, generated, buildings }: LayerContext) {
  const tour = tourOf(project);
  // On the photoreal tiles the ground is not flat, and this drawing has no terrain yet.
  if (!tour || !generated) return null;
  return <Told tour={tour} project={project} meta={meta} time={time} buildings={buildings} />;
}

function Told({ tour, project, meta, time, buildings }: { tour: NonNullable<ReturnType<typeof tourOf>> } & Pick<LayerContext, "project" | "meta" | "time" | "buildings">) {
  const proposal = useTwin((s) => s.proposal);
  const index = useTourState(tour).index;
  const flows = index >= 0 ? tour.scenes[index].moves : undefined;
  // The land the plan frees: buildings there leave, so they take no residents in. Loaded once a scene tells moves.
  const [freed, setFreed] = useState<Freed | undefined>();
  const wanted = !!flows?.length;
  useEffect(() => {
    if (!wanted) return;
    const ctl = new AbortController();
    getLayer(project, "plan.freed_land", ctl.signal, proposal).then(
      (fc) => {
        const find = createLookup(fc.features.flatMap((f) => polygonsOf(meta, f).map((poly) => ({ poly, item: true }))));
        setFreed(() => (east: number, north: number) => !!find(east, north));
      },
      () => setFreed(() => () => false), // without the plan layer every building near a destination can change
    );
    return () => ctl.abort();
  }, [project, meta, wanted, proposal]);
  return flows?.length && freed ? <MovesScene meta={meta} flows={flows} time={time} buildings={buildings} freed={freed} /> : null;
}

const layer: LayerDef = {
  id: "moves",
  order: 60,
  controls: [{ id: "moves", label: "Moves of residents", note: "the moves a scene of the flight tells", group: "plan", duration_s: 9, fade_s: 1 }],
  Scene,
};

export default layer;
