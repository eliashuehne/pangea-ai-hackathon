// E1 "Area and edge": the layer language Johannes chose on 5 December 2026, as colours and forms for the
// three.js twin. Calm flat areas with a clear edge, one hue per subject, and the form says what the data holds:
//   steps    a depth is known (river flood): three classes of the water depth, depth lines, an edge
//   hatch    a zone without depth (coastal flood)
//   stipple  the wildfire zone
//   outline  around the whole city: heat
// The same code as the deck.gl twin (twin/src/core/style.js block "E1", twin/src/layers/e1/code.js) and the
// rules in twin/e1/README.md. The light hues were checked with a palette validator for colour vision
// deficiency (every pair 8.1 or more apart, 16 or more for normal vision), the dark set on a dark ground.

/** Time of day of the scene. Night takes the colours for a dark ground, golden hour adds a dark casing. */
export type TimeOfDay = "day" | "golden" | "night";

export interface E1Set {
  hue: { river: string; coast: string; fire: string; heat: string; plan: string; network: string; landslide: string; liquefaction: string };
  river: { steps: [string, string, string]; fill: number; depthLine: { color: string; alpha: number; px: number }; edge: string; edgePx: number };
  coast: { fill: number; line: string; hatch: { alpha: number; px: number }; edgePx: number };
  fire: { fill: number; dot: { alpha: number; radiusPx: number }; edgePx: number };
  heat: { fill: number; edgePx: number };
  /** zones without depth beside the coast: their own pattern, a tint and an edge in their hue */
  landslide: { fill: number; dash: { alpha: number; px: number; lengthPx: number }; edgePx: number };
  liquefaction: { fill: number; cross: { alpha: number; px: number }; edgePx: number };
  plan: { freed: string; freedFill: number; edge: { alpha: number; px: number }; ghost: { color: string; alpha: number; px: number }; roof: [string, string] };
}

const LIGHT: E1Set = {
  hue: { river: "#1f66c9", coast: "#56b4e9", fire: "#d24a1e", heat: "#eaa41a", plan: "#009e73", network: "#7d3c98", landslide: "#883300", liquefaction: "#dd77aa" },
  river: { steps: ["#c4dbf5", "#92bbeb", "#5c93dc"], fill: 0.85, depthLine: { color: "#ffffff", alpha: 0.67, px: 1.4 }, edge: "#1f66c9", edgePx: 3.2 },
  coast: { fill: 0.2, line: "#268bcc", hatch: { alpha: 0.92, px: 2.8 }, edgePx: 3 },
  fire: { fill: 0.17, dot: { alpha: 0.92, radiusPx: 2.6 }, edgePx: 3 },
  heat: { fill: 0.12, edgePx: 5 },
  landslide: { fill: 0.16, dash: { alpha: 0.9, px: 2.4, lengthPx: 7 }, edgePx: 3 },
  liquefaction: { fill: 0.16, cross: { alpha: 0.85, px: 1.6 }, edgePx: 3 },
  plan: { freed: "#bde6db", freedFill: 0.84, edge: { alpha: 0.9, px: 2.4 }, ghost: { color: "#808890", alpha: 0.59, px: 1 }, roof: ["#c0e5d7", "#22ab85"] },
};

// On a dark ground the same forms, with the light hues for lines. Areas that are large and light by day
// (the river steps, the freed land, the roofs) turn deeper, so the night stays a night.
const DARK: E1Set = {
  hue: { river: "#4a90e8", coast: "#a8dcf8", fire: "#e2562a", heat: "#f4c044", plan: "#19b383", network: "#d9a0ee", landslide: "#995533", liquefaction: "#aa5599" },
  river: { steps: ["#6ea4ea", "#3f7fdc", "#2a5fb8"], fill: 0.82, depthLine: { color: "#ffffff", alpha: 0.5, px: 1.4 }, edge: "#a9cdf8", edgePx: 3.2 },
  coast: { fill: 0.18, line: "#a8dcf8", hatch: { alpha: 0.9, px: 2.8 }, edgePx: 3 },
  fire: { fill: 0.2, dot: { alpha: 0.95, radiusPx: 2.6 }, edgePx: 3 },
  heat: { fill: 0.1, edgePx: 5 },
  landslide: { fill: 0.18, dash: { alpha: 0.95, px: 2.4, lengthPx: 7 }, edgePx: 3 },
  liquefaction: { fill: 0.18, cross: { alpha: 0.9, px: 1.6 }, edgePx: 3 },
  plan: { freed: "#1d5c4c", freedFill: 0.72, edge: { alpha: 0.95, px: 2.4 }, ghost: { color: "#8a94a0", alpha: 0.6, px: 1 }, roof: ["#2a7a65", "#3fd9aa"] },
};

// ?zonefill=<0..1>, for the film's city overviews from above: the area fill of the coast, wildfire, landslide
// and liquefaction zones at this opacity instead of the light tint (0.16 to 0.2), so the zones read at 10 km.
// Hues and forms stay as above; the river keeps its depth steps.
if (typeof window !== "undefined") {
  const zf = Number(new URLSearchParams(window.location.search).get("zonefill"));
  if (zf > 0 && zf <= 1) {
    for (const set of [LIGHT, DARK]) {
      set.coast.fill = zf;
      set.fire.fill = zf;
      set.landslide.fill = zf;
      set.liquefaction.fill = zf;
    }
  }
}

/** The colour set for a time of day: night is dark, day and golden hour are light. */
export const e1Set = (time: TimeOfDay = "day"): E1Set => (time === "night" ? DARK : LIGHT);

/**
 * Golden hour: the city turns warm, and the warm lines of heat and wildfire sink into it. The hues stay as by
 * day (the legend holds over the day); a dark casing sets them off: under a line `linePx` wider on each side,
 * under a dot `dotPx` more radius. Heat outline, wildfire edge and wildfire stipple only.
 */
export const GOLDEN_CASING = { color: "#1d1a17", alpha: 0.6, linePx: 1.5, dotPx: 1 };

// Landslide and liquefaction (5 December 2026, for the second city): rust brown and pink. On a light ground
// all eight hues pass the validator (colour vision deficiency 8.1 or more apart, normal vision 16 or more,
// tritan 8.0). On a dark ground no brown passes beside the wildfire hue: landslide #995533 and wildfire
// #e2562a stay 7.1 apart for protanopia and 13.9 for normal vision, so their forms carry them there.

/** The hazards of an API grid key, for any project: a city shows the hazards its grids carry. */
export const GRID_KINDS: Record<string, "river" | "coast" | "fire" | "landslide" | "liquefaction"> = {
  flood_river: "river",
  flood_coast: "coast",
  wildfire: "fire",
  landslide: "landslide",
  liquefaction: "liquefaction",
};

/** A zone's shape is where its smoothed cell mask is at or above this level; single isolated cells drop out. */
export const OUTLINE_LEVEL = 0.4;

/** Display assumption: class limits of the water depth in metres (named on the river card). */
export const DEPTH_BREAKS_M: [number, number] = [1, 3];

/** Hatch lines and stipple dots this many CSS pixels apart on screen. */
export const PATTERN_SPACING_PX = 12;

/** Roof of a building that takes residents in: from the light to the dark plan green, by sqrt(value / largest). */
export function roofColor(share: number, time: TimeOfDay = "day"): string {
  const [a, b] = e1Set(time).plan.roof;
  const t = Math.sqrt(Math.max(0, Math.min(1, share)));
  const ch = (hex: string, i: number) => parseInt(hex.slice(1 + 2 * i, 3 + 2 * i), 16);
  const mix = [0, 1, 2].map((i) => Math.round(ch(a, i) + (ch(b, i) - ch(a, i)) * t));
  return `#${mix.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}
