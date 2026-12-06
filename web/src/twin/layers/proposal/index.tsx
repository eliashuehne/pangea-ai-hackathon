// The plan as the scene draws it today: housing districts as outlines and tinted ground, freed land as new
// green, faded in with the plan share. This is the scene's own drawing, moved here; the fade is new. The port of the plan
// from the deck.gl twin (uses of the freed land, districts by density, planting, moves, cards) replaces this folder.

import { useEffect, useState } from "react";
import { getLayer, type FeatureCollection } from "../../api";
import { twin } from "../../core/store";
import { Proposal } from "../../scene/Proposal";
import type { LayerContext, LayerDef } from "../types";

function Scene({ project, meta }: LayerContext) {
  const [plan, setPlan] = useState<{ districts?: FeatureCollection; freed?: FeatureCollection }>({});
  useEffect(() => {
    const ctl = new AbortController();
    getLayer(project, "plan.districts", ctl.signal).then((districts) => setPlan((p) => ({ ...p, districts })), () => undefined);
    getLayer(project, "plan.freed_land", ctl.signal).then((freed) => setPlan((p) => ({ ...p, freed })), () => undefined);
    return () => ctl.abort();
  }, [project]);
  // The layers fade with the plan share of the store (5 s up, 3 s down), so they do not pop in over the water.
  return <Proposal meta={meta} districts={plan.districts} freed={plan.freed} visible share={() => twin.get().plan} />;
}

const layer: LayerDef = { id: "proposal", order: 40, Scene };

export default layer;
