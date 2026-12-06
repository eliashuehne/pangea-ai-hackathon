// The worst cases, ported from the deck.gl twin (scene/Hazards.tsx): river flood in depth classes, coastal
// flood from the sea, wildfire zone and extreme heat, all in look E1, played from the store.

import { MODEL, MODEL_HAZARD } from "../../look";
import { Hazards } from "../../scene/Hazards";
import type { LayerContext, LayerDef } from "../types";

const COLOR = MODEL ? MODEL_HAZARD : { flood_river: "#8a7650", flood_coast: "#2f5560", wildfire: "#ff5a1f" };

function Scene({ grids, meta, generated }: LayerContext) {
  // On the photoreal tiles RealCity (Twin.tsx) draws the worst cases on real terrain.
  if (!generated) return null;
  return <Hazards grids={grids} meta={meta} />;
}

const layer: LayerDef = {
  id: "hazards",
  order: 20,
  controls: [
    { id: "river", grid: "flood_river", label: "River flood", note: "1 in 500 years", color: COLOR.flood_river, duration_s: 12, counter: { today: "today.flood_river.residents_in_zone", plan: "plan.flood_river.residents_in_zone" } },
    { id: "coast", grid: "flood_coast", label: "Coastal flood", note: "1 in 1000 years on the sea level of 2100", color: COLOR.flood_coast, duration_s: 8, counter: { today: "today.flood_coast.residents_in_zone", plan: "plan.flood_coast.residents_in_zone" } },
    { id: "fire", grid: "wildfire", label: "Wildfire zone", note: "wildland-urban interface or burned since 2017", color: COLOR.wildfire, duration_s: 4, counter: { today: "today.wildfire.residents_in_zone", plan: "plan.wildfire.residents_in_zone" } },
    { id: "heat", label: "Extreme heat", note: "city-wide, 2041 to 2060", duration_s: 3 },
  ],
  Scene,
};

export default layer;
