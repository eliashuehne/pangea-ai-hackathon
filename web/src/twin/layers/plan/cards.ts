// Cards of the plan layer, in the card format of the core (core/store.ts). No number is typed in here:
// a row shows a property of the layer the API serves, or an entry of the number register by its id.

import type { Card, CardRow } from "../../core/store";
import type { Numbers } from "../../core/numbers";

const DISTRICTS = "plan.districts (API layer)";
const FREED = "plan.freed_land (API layer)";
const OPEN = "not verified yet";
/** The register entry whose receipt is the grid call the freed land is computed from. */
const FREED_GRID = "plan.freed_land.built_m2";
const NO_GRID = "grid receipt missing";
const COMPUTED = "computed by the plan";

type Props = Record<string, unknown>;
const text = (v: unknown) => (v == null ? "" : String(v));
const value = (v: unknown) => (typeof v === "number" || typeof v === "string" ? v : null);

/**
 * A housing district. scripts/verify_plan.py sets `verified` and `receipt` when read_sites has read the
 * district back: inside the city boundary, no residents and no built surface in a counted zone it models
 * there, and the declared residents and built footprint echoed. Only those values carry the receipt.
 */
export function districtCard(p: Props): Card {
  const receipt = p.receipt ? text(p.receipt) : null;
  const confirmed = !!(p.verified && receipt);
  const read = (label: string, v: unknown, unit: string): CardRow => ({ label, value: value(v), unit, receipt, status: confirmed ? undefined : OPEN });
  const computed = (label: string, v: unknown, unit: string): CardRow => ({ label, value: value(v), unit, receipt: null, status: confirmed ? COMPUTED : OPEN });
  const gaps = Array.isArray(p.data_gaps) ? p.data_gaps.filter(Boolean).map(text) : [];
  const rows: (CardRow | null)[] = [
    confirmed ? { label: "Check with read_sites", value: "confirmed by read_sites", receipt } : null,
    read("Residents in the plan", p.residents, "residents"),
    read("Built footprint, unchanged", p.built_m2, "m²"),
    read("Area read by read_sites", p.area_m2_read_sites, "m²"),
    read("Density on that area", p.density_per_ha_read_sites, "residents per ha"),
    gaps.length ? { label: "Data gaps in the check", value: gaps.join("; ") } : null,
    computed("Residents here today", p.residents_today, "residents"),
    computed("Residents moving in", p.residents_moved_in, "residents"),
    computed("Area of the grid cells", p.area_m2, "m²"),
    computed("Density on the grid cells", p.density_per_ha, "residents per ha"),
  ];
  return {
    kicker: "Plan · housing district",
    title: text(p.id) || "District",
    rows: rows.filter((r): r is CardRow => !!r && r.value != null),
    note:
      "The plan places this district outside every counted hazard zone, on land that is built today (rules in scripts/build_plan.py). " +
      (confirmed
        ? "read_sites has read this district back: it lies inside the city boundary and has no residents and no built surface in a counted zone that read_sites models here (scripts/verify_plan.py). " +
          `Rows with a call id show values from that read_sites call. Rows marked "${COMPUTED}" come from scripts/build_plan.py and the 100 m grid.` +
          (gaps.length ? " The data gaps listed above are layers without data under this district." : "")
        : receipt
          ? "A read_sites call for this district is logged, but the plan does not mark the district as verified."
          : "The check of this district with read_sites is pending, so the numbers on this card are declared by the plan and not yet verified."),
    source: DISTRICTS,
  };
}

/**
 * Freed land. `covers` are the land covers the layer draws for it. backend/twin_api/plan/build.py sums the
 * 100 m cells of this land in the toolkit's export_grid (population, built surface); the register entry
 * of the freed land's total footprint names that call, so every row of the card opens it as its receipt.
 * Residents and footprint in the plan are 0 by the plan's rule: everyone on this land moves to a district.
 */
export function freedCard(p: Props, covers: string[], register?: Numbers): Card {
  const grid = register?.receipt(FREED_GRID) ?? null;
  const fromGrid = (label: string, v: unknown, unit: string): CardRow => ({ label, value: value(v), unit, receipt: grid, status: grid ? undefined : NO_GRID });
  const hazards = Array.isArray(p.hazards) ? p.hazards.map(text) : [];
  const rows: CardRow[] = [
    { label: "New use", value: text(p.new_use) },
    { label: "Land cover drawn for it", value: covers.join(", ") },
    { label: "Counted zones on this land", value: hazards.join(", ") },
    fromGrid("Residents today", p.residents_before, "residents"),
    fromGrid("Residents in the plan", p.residents, "residents"),
    fromGrid("Built footprint today", p.built_m2_before, "m²"),
    fromGrid("Built footprint in the plan", p.built_m2, "m²"),
    fromGrid("Area", p.area_m2, "m²"),
  ];
  return {
    kicker: "Plan · freed land",
    title: text(p.new_use) ? `Freed land: ${text(p.new_use)}` : "Freed land",
    rows: rows.filter((r) => r.value != null && r.value !== ""),
    note:
      "Today's residents and footprint are the sums of the 100 m grid cells of this land in the toolkit's export_grid; a click on a number shows that call. " +
      "In the plan everyone here moves to a housing district, so the plan counts 0. The planting illustrates the land cover of the new use and does not count trees.",
    source: FREED,
  };
}

// Key figures of the plan, by their id in the number register. `ids` are tried in order; the list holds
// the ids of the register and the names the data team plans to rename three of them to.
const FIGURES: { ids: string[]; label: string; unit?: string }[] = [
  { ids: ["plan.population.residents", "plan.population.declared"], label: "Residents housed", unit: "residents" },
  { ids: ["plan.any_zone.residents"], label: "Residents in a counted zone with the plan", unit: "residents" },
  { ids: ["plan.moves.residents", "plan.moves.residents_moved"], label: "Residents who move", unit: "residents" },
  { ids: ["plan.moves.mean_distance_m"], label: "Mean move", unit: "m" },
  { ids: ["plan.moves.max_distance_m"], label: "Longest move", unit: "m" },
  { ids: ["plan.freed_land.area_km2"], label: "Land freed", unit: "km²" },
  { ids: ["plan.freed_land.built_km2_before"], label: "Built footprint freed", unit: "km²" },
  { ids: ["plan.density.cap_per_ha"], label: "Density cap", unit: "residents per ha" },
  { ids: ["plan.density.max_district_per_ha"], label: "Densest district", unit: "residents per ha" },
  { ids: ["plan.districts.count"], label: "Housing districts", unit: "districts" },
  { ids: ["green.city_green_area.delta_ha"], label: "Green area gained with the plan", unit: "ha" },
  { ids: ["green.city_green_area.today_ha"], label: "Green area today", unit: "ha" },
  { ids: ["green.city_green_area.plan_ha"], label: "Green area with the plan", unit: "ha" },
  { ids: ["green.freed_land.newly_green_ha"], label: "Freed land that turns green", unit: "ha" },
];
const ZONES = [
  { zone: "flood_river", label: "river flood zone" },
  { zone: "flood_coast", label: "coastal flood zone" },
  { zone: "wildfire", label: "wildfire zone" },
  { zone: "liquefaction", label: "liquefaction zone" },
  { zone: "landslide", label: "landslide zone" },
];

/** The key figures of the plan. A figure without a backed entry in the register is left out. */
export function figuresCard(numbers: Numbers): Card {
  const rows: CardRow[] = [];
  for (const fig of FIGURES) {
    const id = fig.ids.find((x) => numbers.verified(x));
    if (id) rows.push({ label: fig.label, number: id, unit: fig.unit });
  }
  for (const z of ZONES) {
    const residents = `plan.${z.zone}.residents_in_zone`;
    const built = `plan.${z.zone}.built_m2_in_zone`;
    if (numbers.verified(residents)) rows.push({ label: `Residents in the ${z.label} with the plan`, number: residents, unit: "residents" });
    if (numbers.verified(built)) rows.push({ label: `Built footprint in the ${z.label} with the plan`, number: built, unit: "m²" });
  }
  return {
    kicker: "Plan · key figures",
    title: "Key figures of the plan",
    rows,
    note: "Every row is an entry of the number register that is verified against the call log. The call id next to a number opens the logged toolkit call.",
    source: "number register (API /numbers)",
  };
}
