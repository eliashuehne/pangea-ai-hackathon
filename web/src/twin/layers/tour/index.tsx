// The flight as a layer: the scene lists of ../../tour/projects/<project>/, played in this scene.
// Everything it is made of lives in web/src/twin/tour/ (README.md there). This file only mounts it:
// the flight inside the canvas and its caption over it. It has no switch and no panel: the surface shows
// the player from twin.shared.tour, and the keys work without it.
//
// ?follow=1 (the scene as an underlay of another page) has no flight: its camera comes from the parent.

import { Caption } from "../../tour/Caption";
import type { TourEngine } from "../../tour/engine";
import { Tour } from "../../tour/Tour";
import { tourOf, useTourState } from "../../tour/tours";
import type { LayerContext, LayerDef } from "../types";

const follows = () => new URLSearchParams(window.location.search).get("follow") === "1";

function Scene({ project }: LayerContext) {
  return follows() ? null : <Tour project={project} />;
}

/** The sentence of the scene or of the step the flight is in. */
function Sentence({ tour, numbers }: { tour: TourEngine; numbers: LayerContext["numbers"] }) {
  const shown = useTourState(tour).caption;
  // Without the register no number can be shown, so the caption waits until it is loaded.
  if (!shown || !numbers.size) return null;
  const scene = tour.scenes[shown.scene];
  return <Caption scene={scene} step={shown.step == null ? null : scene.steps[shown.step]} numbers={numbers} />;
}

function Overlay({ project, numbers }: LayerContext) {
  const tour = follows() ? null : tourOf(project);
  return tour ? <Sentence tour={tour} numbers={numbers} /> : null;
}

const layer: LayerDef = { id: "tour", order: 900, Scene, Overlay };
export default layer;
