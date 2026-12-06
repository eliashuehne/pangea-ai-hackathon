// The moves of residents as circles and dots (docs/twin-design.md, section 4; motion study, direction U1):
// a circle at the origin that shrinks, a line with an arrow, a few dots that travel along the line, a circle
// at the destination that grows. The freed land turning into a park is the plan layer's part.
//
// The layer shows only the moves that are being told: a scene of the flight lists them (`moves` in a scene
// list, ../../tour/projects/<project>/), and they play with the switch "moves". Outside such a scene the
// layer draws nothing.

import { tourOf, useTourState } from "../../tour/tours";
import type { LayerContext, LayerDef } from "../types";
import { MovesScene } from "./MovesScene";

function Scene({ project, meta, time, generated }: LayerContext) {
  const tour = tourOf(project);
  // On the photoreal tiles the ground is not flat, and this drawing has no terrain yet.
  if (!tour || !generated) return null;
  return <Told tour={tour} meta={meta} time={time} />;
}

function Told({ tour, meta, time }: { tour: NonNullable<ReturnType<typeof tourOf>>; meta: LayerContext["meta"]; time: LayerContext["time"] }) {
  const index = useTourState(tour).index;
  const flows = index >= 0 ? tour.scenes[index].moves : undefined;
  return flows?.length ? <MovesScene meta={meta} flows={flows} time={time} /> : null;
}

const layer: LayerDef = {
  id: "moves",
  order: 60,
  controls: [{ id: "moves", label: "Moves of residents", note: "the moves a scene of the flight tells", group: "plan", duration_s: 9, fade_s: 1 }],
  Scene,
};

export default layer;
