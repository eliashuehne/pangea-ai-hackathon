// The look of the scene as data. "model" is the look "W3 model city" that Johannes chose in the design
// study on 5 December (design-study/world/src/looks.js on the branch twin-design): pastel ground, cream
// walls, terracotta roofs on low buildings, light streets, a strong sky light and no film tone curve. It
// is the look of the generated city unless the URL says otherwise. "photoreal" is the look of the scene
// as built in PR #46 and reworked in PR #190; ?look=photoreal selects it. The Google 3D tiles keep their
// own light and post-processing in both looks (Twin.tsx, modelLook).
//
// The time of day stays a setting of its own. MODEL_ATMOSPHERE holds the light of the model look for
// day, golden hour and night; what it does not set comes from PRESETS in scene/Atmosphere.tsx.

export type LookId = "photoreal" | "model";
export type Time = "day" | "golden" | "night";

export function lookFromUrl(search: string): LookId {
  return new URLSearchParams(search).get("look") === "photoreal" ? "photoreal" : "model";
}

export const LOOK_ID: LookId = typeof window !== "undefined" ? lookFromUrl(window.location.search) : "model";
export const MODEL = LOOK_ID === "model";

/** Ground colours per land cover class, by the class names of the cover grid. A class without an entry takes `none`. */
export const MODEL_COVER: Record<string, number> = {
  none: 0xece6d8,
  "tree cover": 0x6fbf5a,
  shrubland: 0xa9cf7e,
  grassland: 0x9bd67a,
  cropland: 0xc3dc86,
  "built-up": 0xece6d8,
  bare: 0xf0dfb0,
  water: 0x56b6ea,
  wetland: 0x8fd0c0,
};

export const MODEL_BUILDINGS = {
  walls: [0xf4ecdc, 0xf1e7d4, 0xf6efe2],
  roofLow: [0xd9825f, 0xcf7654, 0xe08e69],
  roofMid: [0xe9e2d3, 0xdcd6c8],
  roofHigh: [0xf2f5f8],
  lowMax: 10,
  midMax: 30,
};

export const MODEL_ROADS = { minor: 0xfbfaf6, major: 0xfff3c4, path: 0xf3ecdd, water: 0x56b6ea, majorClasses: ["motorway", "trunk", "primary", "secondary"] };

export const MODEL_TREES = ["#5faf4c", "#6dbb58", "#55a34a", "#7cc566"];

export const MODEL_SEA = "#56b6ea";

/**
 * Surroundings of the model city (scene/surroundings.ts, scene/Ground.tsx): what shows outside the
 * land cover grid. It is a placeholder for the region, not data: no buildings, roads or zones.
 *
 * - Without photos: the colours of the grid's rim run on as a soft wash (`rimBlur`: mip levels of
 *   the cover texture at the rim and from a quarter of the fade on; at the first level a cell of the
 *   wash is about 45 grid cells wide, at the second the wash is nearly one tone), with a calm
 *   structure (`structure`: strength of a coarse and a fine pattern).
 * - With wide aerial photos of the project: the photo is painted in the colours of the land cover
 *   (`paint`) and mixed by `amount` toward `wash`, so it stays paler than the data. `paint.veg` are
 *   the values of green minus the mean of red and blue between which land turns from the cream of
 *   built-up land over the green of cropland to the green of shrubland; below `paint.dark` (luma)
 *   dense green turns toward the green of tree cover; `paint.relief` keeps a share of the photo's own
 *   light and dark around the luma `paint.mid`. The open sea takes MODEL_SEA.
 * - Everything fades into the haze of the time of day (the horizon colour of MODEL_ATMOSPHERE) over
 *   `fade` times the mean side of the grid, so no frame shows the end of the ground plate.
 * - `edge` is the share of the grid's width over which the painted ground runs out into the surroundings.
 */
export const MODEL_SURROUND = {
  wash: "#eef0f2",
  amount: 0.3,
  edge: 0.05,
  fade: 1.3,
  rimBlur: [5.5, 8.5],
  structure: [0.14, 0.07],
  paint: { veg: [2, 24], dark: [125, 95], mid: 130, relief: 0.1 },
};

/**
 * Share of its own colour the ground and the sea give off unlit, by day, so that ground in the shade
 * keeps about the tone it has in the design study. Fades out toward night.
 */
export const MODEL_GROUND_GLOW = 0.08;

/** Plan colours of the layer study E1: districts and their outline in the plan green, freed land in its light tone. */
export const MODEL_PLAN = { district: "#009e73", outline: "#009e73", freed: "#7cc8a4" };

/** Hazard colours of the layer study E1, chosen on 5 December: river, coast, wildfire. */
export const MODEL_HAZARD = { flood_river: "#1f66c9", flood_coast: "#56b4e9", wildfire: "#d24a1e" };

/**
 * Post-processing of the model look (scene/ModelEffects.tsx), from the design study.
 * ao: contact shade with a radius in screen pixels; `near` applies up to its camera distance in
 * metres, `far` from its distance on, blended between. tilt: blur of the frame edges at the first
 * pitch and from the second pitch on (degrees, 0 looks straight down).
 */
export const MODEL_POST = {
  ao: { near: { distance: 1800, intensity: 3, radiusPx: 22 }, far: { distance: 6500, intensity: 1.5, radiusPx: 14 }, falloff: 0.6, color: "#566283" },
  tilt: { blur: [0.025, 0.11], pitch: [45, 72], taper: 0.5, samples: 12 },
  saturation: 0.14,
};

/**
 * Shadows of the model look. `reach` is how far the shadow box may reach from the point the camera
 * looks at, in metres, per shadow quality: farther than in the other look, so that a view of a whole
 * district has shadows as well. `radius` softens the edge.
 */
export const MODEL_SHADOW = { reach: { medium: 1800, high: 3500, ultra: 7000 }, radius: 2.5 };

export interface ModelAtmosphere {
  sun: string;
  sunIntensity: number;
  elevation?: number; // overrides the preset when set
  azimuth?: number;
  hemiSky: string;
  hemiGround: string;
  hemi: number;
  env: number;
  fog: string;
  fogDensity?: number; // overrides the preset when set
  /** How far the shadow box reaches from the point the camera looks at, in camera distances (default 0.65). */
  shadowReach?: number;
  /** Softness of the shadow edge in shadow texels (default MODEL_SHADOW.radius). */
  shadowRadius?: number;
  /** Smallest shadow map size, in texels per side; the shadow quality may ask for more. */
  shadowMap?: number;
  /**
   * A second light without shadows from the side away from the sun: it lights the walls in the shade a
   * little and reaches the ground only at a grazing angle, so the shadows on the ground stay dark.
   */
  fill?: { color: string; intensity: number; azimuth: number; elevation: number };
  zenith: string;
  horizon: string;
}

export const MODEL_ATMOSPHERE: Record<Time, ModelAtmosphere> = {
  // Day: sun position, sun colour and sky light colours of the model look (looks.js, light). The
  // intensities are lower than in the study (2.9 and 2.4), because this scene adds image light from the
  // sky; with the study's values a roof in the sun clipped to white. With 1.9 and 1.45 a sunlit cream
  // wall reached about eight tenths of its colour and the city read grey next to the study; 2.5 and
  // 2.0 bring a sunlit wall to its full colour.
  day: { sun: "#ffe4bd", sunIntensity: 2.5, elevation: 35, azimuth: 225, hemiSky: "#cfe2ff", hemiGround: "#f0e6d2", hemi: 2.0, env: 0.06, fog: "#f3ede2", zenith: "#a9cdf0", horizon: "#f3ede2" },
  // Golden hour: a low sun from the west-south-west at 15 degrees, so buildings and trees throw shadows
  // about four times their height. The sun is strong and the sky light weak (8.5 and 1.0): with the sky
  // light of the day (2.0) the shadows were filled in and the city read as by day. The sun colour lies
  // between the preset's orange (#ffad5c) and white: clearly warmer than the day, without the city turning
  // one orange tone; the cool sky light keeps the shadows apart from the side in the sun. A cool fill light from the
  // east at 10 degrees lights the walls in the shade and reaches the ground only at a grazing angle. The
  // image light from the sky is low (0.02), because it lights the shadows as much as the side in the sun.
  // The shadow map has at least 4096 texels per side and reaches 0.75 camera distances, so the long
  // shadows keep their shape; the edge stays soft (radius 1.8).
  golden: { sun: "#ffcfa0", sunIntensity: 8.5, elevation: 15, azimuth: 245, hemiSky: "#bcc9ea", hemiGround: "#fff0dc", hemi: 1.0, env: 0.02, fog: "#f6e6d2", fogDensity: 5e-05, shadowReach: 0.75, shadowRadius: 1.8, shadowMap: 4096, fill: { color: "#c8d6f2", intensity: 1.3, azimuth: 80, elevation: 10 }, zenith: "#a8c0e0", horizon: "#fbe3c4" },
  // Night: sun position and sun colour of PRESETS, sky light raised so that a building in the shade stays readable.
  night: { sun: "#8fa6ff", sunIntensity: 0.5, hemiSky: "#5068a8", hemiGround: "#1a2238", hemi: 0.75, env: 0.03, fog: "#0c1322", zenith: "#060a14", horizon: "#16203a" },
};
