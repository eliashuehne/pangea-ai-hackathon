// The plan, ported from the deck.gl twin: freed land by its new use with planting, districts by density, green
// roofs on the receiving buildings, and cards with backed numbers (PlanLayer.tsx). It replaces the scene's
// earlier proposal overlay and plays with the plan share of the store.

import { useEffect, useState } from "react";
import { getLayer, type FeatureCollection } from "../../api";
import { useTwin } from "../../core/store";
import type { LayerContext, LayerDef } from "../types";
import { PlanLayer } from "./PlanLayer";

// On the photoreal tiles RealCity (Twin.tsx) drapes the plan over real terrain, so this layer draws only on the generated city.
function Scene({ project, meta, numbers, buildings, generated, time }: LayerContext) {
  const proposal = useTwin((s) => s.proposal);
  const [plan, setPlan] = useState<{ districts?: FeatureCollection; freed?: FeatureCollection }>({});
  useEffect(() => {
    const ctl = new AbortController();
    setPlan({});
    getLayer(project, "plan.districts", ctl.signal, proposal).then((districts) => setPlan((p) => ({ ...p, districts })), () => undefined);
    getLayer(project, "plan.freed_land", ctl.signal, proposal).then((freed) => setPlan((p) => ({ ...p, freed })), () => undefined);
    return () => ctl.abort();
  }, [project, proposal]);
  if (!generated) return null;
  return <PlanLayer meta={meta} districts={plan.districts} freed={plan.freed} buildings={buildings} register={numbers} time={time} />;
}

const layer: LayerDef = { id: "plan", order: 40, Scene };

export default layer;
