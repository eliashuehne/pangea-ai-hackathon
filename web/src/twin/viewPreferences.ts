import type { TimeOfDay } from "./scene/Atmosphere";

export type CityModel = "generated" | "photoreal";
export type QualityPreset = "performance" | "balanced" | "high" | "cinematic" | "custom";
export type NamedQualityPreset = Exclude<QualityPreset, "custom">;
export type ShadowQuality = "off" | "medium" | "high" | "ultra";
export type TrafficDensity = "off" | "low" | "medium" | "high";
export type TreeDetail = "low" | "medium" | "high";
export type AssetDetail = "efficient" | "high";
export type AntialiasingMode = "off" | "smaa";
export type ResolutionScale = 0.75 | 1 | 1.5 | 2;

export interface GraphicsSettings {
  preset: QualityPreset;
  resolutionScale: ResolutionScale;
  shadows: ShadowQuality;
  ambientOcclusion: boolean;
  bloom: boolean;
  tiltShift: boolean;
  antialiasing: AntialiasingMode;
  trafficDensity: TrafficDensity;
  treeDetail: TreeDetail;
  assetDetail: AssetDetail;
}

export interface ViewPreferences extends GraphicsSettings {
  time: TimeOfDay;
  model: CityModel;
  trackpadOrbit: boolean;
}

export const timeOptions: { value: TimeOfDay; label: string }[] = [
  { value: "day", label: "Day" },
  { value: "golden", label: "Golden hour" },
  { value: "night", label: "Night" },
];

export const QUALITY_PRESETS: Record<NamedQualityPreset, Omit<GraphicsSettings, "preset">> = {
  performance: {
    resolutionScale: 1,
    shadows: "off",
    ambientOcclusion: false,
    bloom: false,
    tiltShift: false,
    antialiasing: "off",
    trafficDensity: "low",
    treeDetail: "low",
    assetDetail: "efficient",
  },
  balanced: {
    resolutionScale: 1.5,
    shadows: "high",
    ambientOcclusion: true,
    bloom: true,
    tiltShift: true, // the model look blurs the upper and lower edge of the frame (docs/twin-design.md, section 1)
    antialiasing: "smaa",
    trafficDensity: "medium",
    treeDetail: "medium",
    assetDetail: "efficient",
  },
  high: {
    resolutionScale: 1.5,
    shadows: "high",
    ambientOcclusion: true,
    bloom: true,
    tiltShift: true,
    antialiasing: "smaa",
    trafficDensity: "high",
    treeDetail: "high",
    assetDetail: "high",
  },
  cinematic: {
    resolutionScale: 2,
    shadows: "ultra",
    ambientOcclusion: true,
    bloom: true,
    tiltShift: true,
    antialiasing: "smaa",
    trafficDensity: "high",
    treeDetail: "high",
    assetDetail: "high",
  },
};

export const QUALITY_PRESET_INFO: {
  id: NamedQualityPreset;
  label: string;
  tagline: string;
  summary: string;
}[] = [
  {
    id: "performance",
    label: "Performance",
    tagline: "Fastest frame rate",
    summary: "1x DPR, shadows off, no post-processing passes, low-poly agents and close tree culling.",
  },
  {
    id: "balanced",
    label: "Balanced",
    tagline: "Recommended default",
    summary: "Up to 1.5x DPR, 2048px soft shadows, N8AO contact occlusion, SMAA, bloom, edge blur in the model look, and smart viewport culling.",
  },
  {
    id: "high",
    label: "High",
    tagline: "Detailed exploration",
    summary: "Adds contact ambient occlusion (N8AO), high-detail car and tree meshes, and full traffic.",
  },
  {
    id: "cinematic",
    label: "Cinematic",
    tagline: "Video & recording",
    summary: "Up to 2x DPR, 4096px shadows, N8AO, bloom, tilt-shift, and full-detail city assets.",
  },
];

export const SHADOW_MAP_SIZES: Record<Exclude<ShadowQuality, "off">, number> = {
  medium: 1024,
  high: 2048,
  ultra: 4096,
};

export const TRAFFIC_COUNTS: Record<TrafficDensity, { cars: number; people: number }> = {
  off: { cars: 0, people: 0 },
  low: { cars: 450, people: 300 },
  medium: { cars: 1100, people: 900 },
  high: { cars: 2200, people: 2600 },
};

export const TREE_LIMITS: Record<TreeDetail, { crownDistance: number; trunkDistance: number; shadowDistance: number }> = {
  low: { crownDistance: 2600, trunkDistance: 900, shadowDistance: 0 },
  medium: { crownDistance: 4500, trunkDistance: 1500, shadowDistance: 1400 },
  high: { crownDistance: 9000, trunkDistance: 2400, shadowDistance: 2000 },
};

const GRAPHICS_KEYS: (keyof Omit<GraphicsSettings, "preset">)[] = [
  "resolutionScale",
  "shadows",
  "ambientOcclusion",
  "bloom",
  "tiltShift",
  "antialiasing",
  "trafficDensity",
  "treeDetail",
  "assetDetail",
];

function detectPreset(settings: Omit<GraphicsSettings, "preset">): QualityPreset {
  for (const name of ["performance", "balanced", "high", "cinematic"] as NamedQualityPreset[]) {
    const target = QUALITY_PRESETS[name];
    if (GRAPHICS_KEYS.every((k) => settings[k] === target[k])) return name;
  }
  return "custom";
}

export function applyQualityPreset(prefs: ViewPreferences, preset: NamedQualityPreset): ViewPreferences {
  return { ...prefs, ...QUALITY_PRESETS[preset], preset };
}

export function updateGraphicsSetting(
  prefs: ViewPreferences,
  patch: Partial<Omit<GraphicsSettings, "preset">>,
): ViewPreferences {
  const next = { ...prefs, ...patch };
  return { ...next, preset: detectPreset(next) };
}

/**
 * The start state of the twin (docs/twin-design.md, section 1): the model city by day. The Google 3D
 * tiles are a world behind a switch, also where a Cesium ion token is set.
 */
export function defaultViewPreferences(): ViewPreferences {
  return {
    time: "day",
    model: "generated",
    trackpadOrbit: false,
    preset: "balanced",
    ...QUALITY_PRESETS.balanced,
  };
}

// The key carries a version: settings saved under the start state before 6 December (golden hour, 3D tiles
// first) do not override the new one.
const storageKey = (project: string) => `twin-view:2:${project}`;

const VALID_RES: ResolutionScale[] = [0.75, 1, 1.5, 2];
const VALID_SHADOWS: ShadowQuality[] = ["off", "medium", "high", "ultra"];
const VALID_TRAFFIC: TrafficDensity[] = ["off", "low", "medium", "high"];
const VALID_TREES: TreeDetail[] = ["low", "medium", "high"];

export function readViewPreferences(project: string): ViewPreferences {
  const defaults = defaultViewPreferences();
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey(project)) ?? "null");
    if (!saved || typeof saved !== "object") return defaults;
    const merged: ViewPreferences = {
      time: timeOptions.some(({ value }) => value === saved.time) ? saved.time : defaults.time,
      model: saved.model === "generated" || saved.model === "photoreal"
        ? (saved.model === "photoreal" && !import.meta.env?.VITE_CESIUM_ION_TOKEN ? "generated" : saved.model)
        : defaults.model,
      trackpadOrbit: typeof saved.trackpadOrbit === "boolean" ? saved.trackpadOrbit : defaults.trackpadOrbit,
      preset: defaults.preset,
      resolutionScale: VALID_RES.includes(saved.resolutionScale) ? saved.resolutionScale : defaults.resolutionScale,
      shadows: VALID_SHADOWS.includes(saved.shadows) ? saved.shadows : defaults.shadows,
      ambientOcclusion: typeof saved.ambientOcclusion === "boolean" ? saved.ambientOcclusion : defaults.ambientOcclusion,
      bloom: typeof saved.bloom === "boolean" ? saved.bloom : defaults.bloom,
      tiltShift: typeof saved.tiltShift === "boolean" ? saved.tiltShift : defaults.tiltShift,
      antialiasing: saved.antialiasing === "off" || saved.antialiasing === "smaa" ? saved.antialiasing : defaults.antialiasing,
      trafficDensity: VALID_TRAFFIC.includes(saved.trafficDensity) ? saved.trafficDensity : defaults.trafficDensity,
      treeDetail: VALID_TREES.includes(saved.treeDetail) ? saved.treeDetail : defaults.treeDetail,
      assetDetail: saved.assetDetail === "efficient" || saved.assetDetail === "high" ? saved.assetDetail : defaults.assetDetail,
    };
    merged.preset = detectPreset(merged);
    return merged;
  } catch {
    // The viewer can still use the defaults when storage is unavailable.
  }
  return defaults;
}

export function applyQueryOverrides(prefs: ViewPreferences, search: string): ViewPreferences {
  const query = new URLSearchParams(search);
  let next = prefs;
  const q = query.get("quality");
  if (q === "performance" || q === "balanced" || q === "high" || q === "cinematic") {
    next = applyQualityPreset(next, q);
  }
  const t = query.get("time");
  if (t === "day" || t === "golden" || t === "night") {
    next = { ...next, time: t };
  }
  // ?world=photoreal|generated; photoreal needs the Cesium ion token, as in readViewPreferences.
  const w = query.get("world");
  if (w === "generated" || (w === "photoreal" && import.meta.env?.VITE_CESIUM_ION_TOKEN)) {
    next = { ...next, model: w };
  }
  const tilt = query.get("tilt");
  if (tilt === "0" || tilt === "1") {
    next = updateGraphicsSetting(next, { tiltShift: tilt === "1" });
  }
  return next;
}

export function saveViewPreferences(project: string, preferences: ViewPreferences) {
  try {
    localStorage.setItem(storageKey(project), JSON.stringify(preferences));
  } catch {
    // The controls still apply for the current session.
  }
}
