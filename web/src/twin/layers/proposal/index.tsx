// The plan as the scene draws it today: housing districts as outlines and tinted ground, freed land as new
// green, shown in the mode "plan". This is the scene's own drawing, moved here unchanged. The port of the plan
// from the deck.gl twin (uses of the freed land, districts by density, planting, moves, cards) replaces this folder.

import { useEffect, useState } from "react";
import { getLayer, type FeatureCollection } from "../../api";
import { useTwin } from "../../core/store";
import { Proposal } from "../../scene/Proposal";
import type { LayerContext, LayerDef } from "../types";

// On the photoreal tiles RealCity (Twin.tsx) drapes the plan over real terrain, so this layer draws only on the generated city.

function Scene({ project, meta, generated }: LayerContext) {
  const mode = useTwin((s) => s.mode);
  const [plan, setPlan] = useState<{ districts?: FeatureCollection; freed?: FeatureCollection }>({});
  useEffect(() => {
    const ctl = new AbortController();
    getLayer(project, "plan.districts", ctl.signal).then((districts) => setPlan((p) => ({ ...p, districts })), () => undefined);
    getLayer(project, "plan.freed_land", ctl.signal).then((freed) => setPlan((p) => ({ ...p, freed })), () => undefined);
    return () => ctl.abort();
  }, [project]);
  return <Proposal meta={meta} districts={plan.districts} freed={plan.freed} visible={mode === "plan" && generated} />;
}

const layer: LayerDef = { id: "proposal", order: 40, Scene };

export default layer;
