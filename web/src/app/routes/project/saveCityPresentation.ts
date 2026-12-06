import type { InventoryItem } from "../../api/types";

// Only entries whose contents are already rendered by the twin get a preview link.
const previews: Record<string, { on?: string; ground?: string; mode?: string }> = {
  flood_river: { on: "river" },
  flood_coast: { on: "coast" },
  wildfire: { on: "fire" },
  hot_days: { on: "heat" },
  landslide: { on: "landslide" },
  liquefaction: { on: "liquefaction" },
  housing_plan: { mode: "plan" },
  footprints: {},
  roads: {},
  trees: {},
  substations: { on: "substations" },
  aerial: { ground: "photo" },
  city_buildings: {},
  city_roads: {},
  city_trees: {},
  meta: {},
};

export const projectTwinPath = (id: string) => `/projects/${encodeURIComponent(id)}/twin`;

export function inventoryPreview(id: string, item: InventoryItem) {
  const parameters = previews[item.key];
  if (item.status !== "available" || !parameters) return null;
  const query = new URLSearchParams({ world: "generated", ...parameters });
  return `${projectTwinPath(id)}?${query}`;
}

export const searchTerms: Record<string, string> = {
  roads: "bridges crossings walking cycling active travel",
  shelter_routes: "evacuation emergency access",
  transit: "rail bus public transport stops routes",
  systems: "public services shelters shade clean power renewables",
  amenities: "public services health schools hospitals",
  solar_wind: "power renewables low carbon energy",
  parks: "parks trees green space access",
  waterways: "waterways wetlands rivers canals",
  water_occurrence: "waterways wetlands",
  elevation: "terrain elevation slope",
  utopia: "proposal evidence changes",
  numbers: "proposal evidence receipts",
};

export const receiptAnchor = (id: string) => `receipt-${encodeURIComponent(id)}`;

export const labelForStatus = (status: string) => ({
  available: "Available",
  partial: "Partial coverage",
  missing: "Missing",
  unimplemented: "Analysis unavailable",
  unavailable: "Unavailable",
  limited: "Limited",
  ready: "Ready",
  queued: "Queued",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  skipped: "Skipped",
})[status] ?? status.replaceAll("_", " ");
