// Landslide and liquefaction zones, for cities whose grids carry them (Karachi, #162). Drawn as a tinted
// overlay from the API grids `landslide` and `liquefaction`; a city without these grids draws nothing.

import { useTwin } from "../../core/store";
import { MODEL, MODEL_HAZARD } from "../../look";
import { HazardOverlay } from "../../scene/Water";
import type { LayerContext, LayerDef } from "../types";

const COLOR = MODEL ? MODEL_HAZARD : { landslide: "#9a5b2c", liquefaction: "#7a6bb3" };

function Scene({ grids, generated }: LayerContext) {
  const on = useTwin((s) => s.on);
  return (
    <>
      {grids?.landslide ? <HazardOverlay grid={grids.landslide} visible={!!on.landslide && generated} color={COLOR.landslide} /> : null}
      {grids?.liquefaction ? <HazardOverlay grid={grids.liquefaction} visible={!!on.liquefaction && generated} color={COLOR.liquefaction} /> : null}
    </>
  );
}

const layer: LayerDef = {
  id: "ground-hazards",
  order: 21,
  controls: [
    { id: "landslide", grid: "landslide", label: "Landslide zone", note: "susceptibility moderate or higher", color: COLOR.landslide, duration_s: 4, counter: { today: "today.landslide.residents_in_zone", plan: "plan.landslide.residents_in_zone" } },
    { id: "liquefaction", grid: "liquefaction", label: "Liquefaction zone", note: "ground that can liquefy in the 475-year earthquake", color: COLOR.liquefaction, duration_s: 4, counter: { today: "today.liquefaction.residents_in_zone", plan: "plan.liquefaction.residents_in_zone" } },
  ],
  Scene,
};

export default layer;
