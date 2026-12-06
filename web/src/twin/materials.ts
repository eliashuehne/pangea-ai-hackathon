import * as THREE from "three";
import { MODEL } from "./look";

// Uniforms shared by every patched material: time for waves, night for lit windows.
const NO_MASK = new THREE.DataTexture(new Uint8Array([0, 0, 0, 255]), 1, 1, THREE.RGBAFormat, THREE.UnsignedByteType);
NO_MASK.needsUpdate = true;

export const shared = {
  uTime: { value: 0 },
  uNight: { value: 0 },
  // The city layer (layers/city/) sets the following. Without it they are neutral and nothing changes.
  // uCityRect: the rectangle the masks cover, in metres east and north of the city origin (west, south, east, north).
  // uZone: red, green, blue = land the plan frees because of river flood, coastal flood, wildfire.
  // uReceive: red = districts that take in residents in the plan.
  // uPlan: the plan share from 0 to 1. uHazard: the playback of river flood, coastal flood and wildfire.
  uCityRect: { value: new THREE.Vector4(0, 0, 1, 1) },
  uZone: { value: NO_MASK as THREE.Texture },
  uReceive: { value: NO_MASK as THREE.Texture },
  uPlan: { value: 0 },
  uHazard: { value: new THREE.Vector3(0, 0, 0) },
  uHazardColor: { value: [new THREE.Color("#1f66c9"), new THREE.Color("#56b4e9"), new THREE.Color("#d24a1e")] },
  // The night layer (layers/night/) sets the following. Without it every window keeps its light.
  // uFlood: red, green, blue = water depth of the river flood stages 1 to 3 (one byte per cell, uFloodDepth.x
  // metres per step) over the rectangle uFloodRect (metres east and north: west, south, east, north).
  // uFloodDepth.y: the level of the river flood as the flood layer draws it (0 to 3, scene/Hazards.tsx riverLevel).
  // uFloodDepth.z: the depth from which the flood layer draws water. A building whose centre stands in water at
  // least that deep switches its window lights off. This is a picture of the flood, not a model of the grid.
  uFlood: { value: NO_MASK as THREE.Texture },
  uFloodRect: { value: new THREE.Vector4(0, 0, 1, 1) },
  uFloodDepth: { value: new THREE.Vector3(0, 0, 1e9) },
};

const FLOOD_PARS = `uniform sampler2D uFlood;
uniform vec4 uFloodRect;
uniform vec3 uFloodDepth;
varying float vLightsOut;`;

// The water depth at the building's centre at the level the flood layer shows, the same interpolation between
// the stages as the flood surface in scene/Hazards.tsx.
const FLOOD_LIGHTS = `{
  vec2 fUv = vec2((anchor.x - uFloodRect.x) / (uFloodRect.z - uFloodRect.x), (uFloodRect.w - anchor.y) / (uFloodRect.w - uFloodRect.y));
  float inFlood = step(0.0, fUv.x) * step(fUv.x, 1.0) * step(0.0, fUv.y) * step(fUv.y, 1.0);
  vec3 dStage = texture2D(uFlood, fUv).rgb * 255.0 * uFloodDepth.x * inFlood;
  float lv = uFloodDepth.y;
  float dNow = lv <= 1.0 ? dStage.r * lv : lv <= 2.0 ? mix(dStage.r, dStage.g, lv - 1.0) : mix(dStage.g, dStage.b, lv - 2.0);
  vLightsOut = step(uFloodDepth.z, dNow);
}`;

const CITY_PARS = `attribute vec2 anchor;
uniform sampler2D uZone;
uniform vec4 uCityRect;
uniform float uPlan;`;

// A building on freed land sinks into the ground as the plan share goes from 0 to 1 (ease t²(3-2t), as in
// the deck.gl twin), and ends three metres below the ground so that its roof does not flicker in the ground plane.
const CITY_SINK = `vec2 cityUv = vec2((anchor.x - uCityRect.x) / (uCityRect.z - uCityRect.x), (uCityRect.w - anchor.y) / (uCityRect.w - uCityRect.y));
float inCity = step(0.0, cityUv.x) * step(cityUv.x, 1.0) * step(0.0, cityUv.y) * step(cityUv.y, 1.0);
vec3 zoneFlags = inCity * step(0.5, texture2D(uZone, cityUv).rgb);
float freed = max(zoneFlags.r, max(zoneFlags.g, zoneFlags.b));
float sink = freed * uPlan * uPlan * (3.0 - 2.0 * uPlan);
transformed.y = transformed.y * (1.0 - sink) - sink * 3.0;`;

function cityUniforms(shader: { uniforms: Record<string, THREE.IUniform> }) {
  shader.uniforms.uZone = shared.uZone;
  shader.uniforms.uCityRect = shared.uCityRect;
  shader.uniforms.uPlan = shared.uPlan;
}

/** Depth material for the shadow pass of the buildings: lowers the same buildings as the visible material. */
export function createBuildingDepthMaterial(): THREE.MeshDepthMaterial {
  const material = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
  material.onBeforeCompile = (shader) => {
    cityUniforms(shader);
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", `#include <common>\n${CITY_PARS}`)
      .replace("#include <begin_vertex>", `#include <begin_vertex>\n${CITY_SINK}`);
  };
  material.customProgramCacheKey = () => "building-depth-city";
  return material;
}

/**
 * PBR building material with procedural facades: floors of 3.2 m, windows every
 * 3.4 m, shopfronts on the ground floor, a darker plinth, and windows that light
 * up at night. Wall coordinates come from the `extra` attribute (u, v, height, seed).
 */
export function createBuildingMaterial(): THREE.MeshStandardMaterial {
  const material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.85, metalness: 0.0 });
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uNight = shared.uNight;
    cityUniforms(shader);
    shader.uniforms.uReceive = shared.uReceive;
    shader.uniforms.uHazard = shared.uHazard;
    shader.uniforms.uHazardColor = shared.uHazardColor;
    shader.uniforms.uFlood = shared.uFlood;
    shader.uniforms.uFloodRect = shared.uFloodRect;
    shader.uniforms.uFloodDepth = shared.uFloodDepth;
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>
        attribute vec4 extra;
        ${CITY_PARS}
        uniform sampler2D uReceive;
        ${FLOOD_PARS}
        varying vec4 vExtra;
        varying float vRoof;
        varying vec3 vZone;
        varying float vReceive;`,
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        vExtra = extra;
        vRoof = step(0.5, normal.y);
        ${CITY_SINK}
        vZone = zoneFlags;
        vReceive = inCity * step(0.5, texture2D(uReceive, cityUv).r);
        ${FLOOD_LIGHTS}`,
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        uniform float uNight;
        uniform float uPlan;
        uniform vec3 uHazard;
        uniform vec3 uHazardColor[3];
        varying vec4 vExtra;
        varying float vRoof;
        varying vec3 vZone;
        varying float vReceive;
        varying float vLightsOut;
        float h21(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
        float wall = 1.0 - vRoof;
        float floorH = 3.2;
        float bayW = 3.4;
        vec2 cell = vec2(vExtra.x / bayW, vExtra.y / floorH);
        vec2 f = fract(cell);
        float floors = floor(vExtra.z / floorH);
        float lvl = floor(cell.y);
        // Upper floors: a window per bay, kept below the parapet.
        float upper = step(1.0, lvl) * step(lvl, floors - 1.0);
        float win = upper * step(0.2, f.x) * step(f.x, 0.8) * step(0.25, f.y) * step(f.y, 0.82);
        // Ground floor: wide shopfronts.
        float shop = (1.0 - step(1.0, lvl)) * step(0.06, f.x) * step(f.x, 0.94) * step(0.05, f.y) * step(f.y, 0.78);
        // Fade the pattern out where a bay is only a few pixels wide, so far facades do not shimmer.
        float aa = 1.0 - smoothstep(0.25, 0.6, max(fwidth(cell.x), fwidth(cell.y)));
        float glass = wall * max(win, shop * step(6.0, vExtra.z)) * aa;
        float farGlass = wall * (1.0 - aa) * step(1.0, floors) * 0.28;
        // Balcony slab line under each upper window row (Valencian blocks).
        float slab = wall * upper * (1.0 - step(0.06, f.y)) * step(0.12, f.x) * step(f.x, 0.88) * aa;
        // Plinth and soft contact shadow at street level.
        float plinth = wall * (1.0 - smoothstep(0.0, 0.9, vExtra.y));
        float contact = mix(0.62, 1.0, smoothstep(0.0, 5.0, vExtra.y + vRoof * 10.0));
        vec2 winId = floor(cell) + vec2(floor(vExtra.w * 97.0 + 0.5), 0.0);
        float rnd = h21(winId);
        vec3 glassCol = ${MODEL ? "mix(vec3(0.36, 0.46, 0.58), vec3(0.5, 0.6, 0.72), rnd)" : "mix(vec3(0.05, 0.07, 0.09), vec3(0.16, 0.2, 0.24), rnd)"};
        diffuseColor.rgb *= ${MODEL ? "mix(1.0, contact, 0.35)" : "contact"};
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * ${MODEL ? "0.86" : "0.55"}, plinth);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.7, slab);
        // Shutters (persianas): some windows half closed.
        float shutter = step(0.55, rnd) * step(1.0 - (rnd - 0.55) * 1.6, f.y) * win * aa;
        diffuseColor.rgb = mix(diffuseColor.rgb, glassCol, glass * (1.0 - shutter));
        diffuseColor.rgb = mix(diffuseColor.rgb, ${MODEL ? "vec3(0.5, 0.58, 0.68)" : "vec3(0.1, 0.12, 0.14)"}, farGlass);
        diffuseColor.rgb = mix(diffuseColor.rgb, ${MODEL ? "vec3(0.84, 0.78, 0.68)" : "vec3(0.42, 0.36, 0.3)"}, shutter * 0.9);
        float isGlass = glass * (1.0 - shutter);
        float lit = (step(0.68, h21(winId + 13.1)) * isGlass + farGlass * 0.35) * (1.0 - vLightsOut);
        // City layer. A building on land that a worst case reaches takes that hazard's colour while the hazard
        // plays (strongest share 0.82, as in the deck.gl twin). A building in a district that takes in
        // residents gets lighter with the plan.
        vec3 hz = vZone * uHazard * uHazard * (3.0 - 2.0 * uHazard);
        float hzSum = hz.r + hz.g + hz.b;
        vec3 hzColor = (hz.r * uHazardColor[0] + hz.g * uHazardColor[1] + hz.b * uHazardColor[2]) / max(hzSum, 0.0001);
        diffuseColor.rgb = mix(diffuseColor.rgb, hzColor, 0.82 * max(hz.r, max(hz.g, hz.b)));
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(1.0), 0.3 * vReceive * uPlan * uPlan * (3.0 - 2.0 * uPlan));`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.12, isGlass);`,
      )
      .replace(
        "#include <metalnessmap_fragment>",
        `#include <metalnessmap_fragment>
        metalnessFactor = mix(metalnessFactor, 0.35, isGlass);`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        vec3 warm = mix(vec3(1.0, 0.72, 0.38), vec3(1.0, 0.88, 0.7), h21(winId + 4.7));
        totalEmissiveRadiance += warm * lit * uNight * (0.9 + 1.1 * h21(winId + 9.2));
        totalEmissiveRadiance += vec3(1.0, 0.8, 0.55) * shop * wall * aa * uNight * 0.7 * step(0.4, h21(winId + 2.3)) * step(6.0, vExtra.z) * (1.0 - vLightsOut);`,
      );
  };
  material.customProgramCacheKey = () => (MODEL ? "building-v3-model" : "building-v3");
  return material;
}

/** Asphalt and paving with lane markings on main roads (extra: u along, v across, width, marking). */
export function createRoadMaterial(): THREE.MeshStandardMaterial {
  const material = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.92,
    metalness: 0,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uTime = shared.uTime;
    shader.uniforms.uNight = shared.uNight;
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", `#include <common>\nattribute vec4 extra;\nvarying vec4 vExtra;`)
      .replace("#include <begin_vertex>", `#include <begin_vertex>\nvExtra = extra;`);
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        uniform float uNight;
        varying vec4 vExtra;
        float n21(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
        float across = vExtra.y;
        float w = vExtra.z;
        float isRoad = step(0.5, vExtra.w) * (1.0 - step(1.5, vExtra.w));
        float isWater = step(1.5, vExtra.w);
        // Centre dashes and solid edge lines, about 15 cm wide.
        float lineW = 0.15 / max(w, 1.0);
        float centre = (1.0 - step(lineW, abs(across - 0.5))) * step(0.5, fract(vExtra.x / 9.0));
        float edge = (1.0 - step(lineW, abs(across - 0.06))) + (1.0 - step(lineW, abs(across - 0.94)));
        float mark = isRoad * clamp(centre + edge, 0.0, 1.0);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.82, 0.82, 0.78), mark);
        // Grain and wear so large surfaces do not look flat.
        float grain = n21(floor(vec2(vExtra.x, across * w) * 2.0));
        diffuseColor.rgb *= 0.94 + 0.08 * grain * (1.0 - isWater);
        // Kerb darkening at the edges.
        diffuseColor.rgb *= mix(1.0, 0.8, (1.0 - smoothstep(0.0, 0.05, min(across, 1.0 - across))) * (1.0 - isWater));`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.1, isWater);`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        // Street lamps at night: warm pools every 25 m along each road.
        float pool = pow(max(0.0, 1.0 - abs(fract(vExtra.x / 25.0) - 0.5) * 2.6), 2.0);
        totalEmissiveRadiance += vec3(1.0, 0.62, 0.3) * uNight * (0.015 + 0.09 * pool) * (1.0 - isWater);`,
      );
  };
  material.customProgramCacheKey = () => "road-v2";
  return material;
}

/**
 * Water surface: animated wave normals on a PBR material, so the sky and sun
 * reflect in it. `mask` decides where the surface exists (red channel above
 * `threshold`), sampled in world XZ over `extent` (x0, z0, x1, z1).
 */
export function createWaterMaterial(opts: {
  color: THREE.ColorRepresentation;
  mask: THREE.Texture;
  extent: [number, number, number, number];
  threshold: number;
  opacity: number;
  waveScale: number;
  transparent?: boolean;
  /** Metres per mask byte; when set, opacity grows with water depth (deeper reads darker). */
  depthStep?: number;
  /** When set, vertices rise by their aDepth attribute times uniforms.uRise (0 to 1). */
  rising?: boolean;
}): THREE.MeshStandardMaterial {
  const material = new THREE.MeshStandardMaterial({
    color: opts.color,
    roughness: 0.04,
    metalness: 0.1,
    transparent: opts.transparent ?? true,
    opacity: opts.opacity,
    depthWrite: true,
  });
  const uniforms = {
    uMask: { value: opts.mask },
    uExtent: { value: new THREE.Vector4(...opts.extent) },
    uThreshold: { value: opts.threshold },
    uWave: { value: opts.waveScale },
    uDepthStep: { value: opts.depthStep ?? 0 },
    uRise: { value: 1 },
  };
  material.userData.uniforms = uniforms;
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms, { uTime: shared.uTime });
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>\nvarying vec3 vWorld;\n${opts.rising ? "attribute float aDepth;\nuniform float uRise;" : ""}`,
      )
      .replace("#include <begin_vertex>", `#include <begin_vertex>\n${opts.rising ? "transformed.y += aDepth * uRise;" : ""}`)
      .replace(
        "#include <worldpos_vertex>",
        `#include <worldpos_vertex>\nvWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;`,
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        uniform sampler2D uMask;
        uniform vec4 uExtent;
        uniform float uThreshold;
        uniform float uWave;
        uniform float uDepthStep;
        uniform float uTime;
        varying vec3 vWorld;
        vec2 waveGrad(vec2 p, float t) {
          vec2 g = vec2(0.0);
          g += vec2(0.8, 0.6) * cos(dot(p, vec2(0.8, 0.6)) * 0.21 + t * 1.3) * 0.21;
          g += vec2(-0.5, 0.86) * cos(dot(p, vec2(-0.5, 0.86)) * 0.37 + t * 1.7) * 0.37 * 0.6;
          g += vec2(0.2, -0.98) * cos(dot(p, vec2(0.2, -0.98)) * 0.83 + t * 2.3) * 0.83 * 0.3;
          g += vec2(-0.93, -0.37) * cos(dot(p, vec2(-0.93, -0.37)) * 1.9 + t * 3.1) * 1.9 * 0.12;
          return g;
        }`,
      )
      .replace(
        "#include <clipping_planes_fragment>",
        `#include <clipping_planes_fragment>
        vec2 maskUv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
        float m = texture2D(uMask, maskUv).r;
        if (m <= uThreshold) discard;`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
        if (uDepthStep > 0.0) {
          float depthM = m * 255.0 * uDepthStep;
          diffuseColor.a = clamp(0.35 + 0.22 * depthM, 0.35, 0.85);
        }`,
      )
      .replace(
        "#include <normal_fragment_maps>",
        `#include <normal_fragment_maps>
        vec2 wg = waveGrad(vWorld.xz, uTime) * 0.06 * uWave;
        vec3 wn = normalize(vec3(-wg.x, 1.0, -wg.y));
        normal = normalize((viewMatrix * vec4(wn, 0.0)).xyz);`,
      );
  };
  material.customProgramCacheKey = () => `water-${opts.waveScale}-${opts.threshold}-${opts.depthStep ? 1 : 0}-${opts.rising ? 1 : 0}`;
  return material;
}

/**
 * Street-lamp light only, for the aerial-photo ground at night: the photo keeps
 * its baked daylight, so the roads are drawn as additive warm pools of light on
 * top of it instead of as asphalt. Invisible by day (scaled by uNight).
 */
export function createRoadGlowMaterial(): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
    uniforms: { uNight: shared.uNight },
    vertexShader: `
      attribute vec4 extra;
      varying vec4 vExtra;
      void main() {
        vExtra = extra;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: `
      uniform float uNight;
      varying vec4 vExtra;
      void main() {
        if (vExtra.w > 1.5) discard; // waterways
        float pool = pow(max(0.0, 1.0 - abs(fract(vExtra.x / 25.0) - 0.5) * 2.6), 2.0);
        float across = 1.0 - abs(vExtra.y - 0.5) * 2.0;
        float wide = smoothstep(3.0, 9.0, vExtra.z);
        vec3 lamp = vec3(1.0, 0.62, 0.3) * (0.05 + 0.4 * pool) * (0.4 + 0.6 * across) * (0.35 + 0.65 * wide);
        gl_FragColor = vec4(lamp * uNight, 1.0);
      }`,
  });
}
