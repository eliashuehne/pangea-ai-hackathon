// The worst cases the scene draws today: river flood and coastal flood as water, the wildfire zone as an
// overlay. This is the scene's own drawing, moved here unchanged as the first layer. The port of the worst
// cases from the deck.gl twin (three river stages, standing water, coast front, heat, cards) replaces this folder.

import { twin, useTwin } from "../../core/store";
import { MODEL, MODEL_HAZARD } from "../../look";
import { Flood, HazardOverlay } from "../../scene/Water";
import type { LayerContext, LayerDef } from "../types";

const COLOR = MODEL ? MODEL_HAZARD : { flood_river: "#8a7650", flood_coast: "#2f5560", wildfire: "#ff5a1f" };

function Scene({ grids }: LayerContext) {
  const on = useTwin((s) => s.on);
  return (
    <>
      {grids?.flood_river ? <Flood grid={grids.flood_river} visible={!!on.river} color={COLOR.flood_river} /> : null}
      {grids?.flood_coast ? <Flood grid={grids.flood_coast} visible={!!on.coast} color={COLOR.flood_coast} /> : null}
      {grids?.wildfire ? <HazardOverlay grid={grids.wildfire} visible={!!on.fire} color={COLOR.wildfire} /> : null}
    </>
  );
}

const layer: LayerDef = {
  id: "hazards",
  order: 20,
  controls: [
    { id: "river", label: "River flood", note: "1 in 500 years", color: COLOR.flood_river, duration_s: 12, counter: { today: "today.flood_river.residents_in_zone", plan: "plan.flood_river.residents_in_zone" } },
    { id: "coast", label: "Coastal flood", note: "1 in 1000 years on the sea level of 2100", color: COLOR.flood_coast, duration_s: 8, counter: { today: "today.flood_coast.residents_in_zone", plan: "plan.flood_coast.residents_in_zone" } },
    { id: "fire", label: "Wildfire zone", note: "wildland-urban interface or burned since 2017", color: COLOR.wildfire, duration_s: 4, counter: { today: "today.wildfire.residents_in_zone", plan: "plan.wildfire.residents_in_zone" } },
  ],
  Scene,
};

export default layer;
// The store is imported so that a later version can read playback values in useFrame.
void twin;
