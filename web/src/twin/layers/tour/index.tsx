// The flight as a layer: the scenes of ../../tour/tour.json, played in this scene.
// Everything it is made of lives in web/src/twin/tour/ (README.md there). This file only mounts it:
// the flight inside the canvas, the caption and the bar over it.
//
// ?follow=1 (the scene as an underlay of another page) has no flight: its camera comes from the parent.
// ?ui=0 hides the bar; the caption stays. ?caption=0 hides the caption too.

import { Tour } from "../../tour/Tour";
import { TourBar } from "../../tour/TourBar";
import { TourCaption } from "../../tour/TourCaption";
import type { LayerContext, LayerDef } from "../types";

const query = () => new URLSearchParams(window.location.search);

function Scene({ project }: LayerContext) {
  return query().get("follow") === "1" ? null : <Tour project={project} />;
}

function Overlay({ project, numbers }: LayerContext) {
  const q = query();
  if (q.get("follow") === "1") return null;
  const ui = q.get("ui") !== "0";
  return (
    <>
      <TourCaption project={project} numbers={numbers} raised={ui} />
      {ui ? <TourBar project={project} /> : null}
    </>
  );
}

const layer: LayerDef = { id: "tour", order: 900, Scene, Overlay };
export default layer;
