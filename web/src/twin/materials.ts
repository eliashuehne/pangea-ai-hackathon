import * as THREE from "three";
import { MODEL, MODEL_SURROUND } from "./look";
import type { Photo } from "./scene/Ground";

/** Surface of the ground plate (scene/Ground.tsx). The sea takes it on where it hands over to the ground (edgeDissolve). */
export const GROUND_SHADING = { roughness: 0.94, metalness: 0 };

// Uniforms shared by every patched material: time for waves, night for lit windows.
const NO_MASK = new THREE.DataTexture(new Uint8Array([0, 0, 0, 255]), 1, 1, THREE.RGBAFormat, THREE.UnsignedByteType);
NO_MASK.needsUpdate = true;

export const shared = {
  // Colour the ground and the sea of the model look fade into far from the city: the horizon colour of the time of day (scene/Atmosphere.tsx).
  uHaze: { value: new THREE.Color("#f3ede2") },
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
  // How buildings on freed land show the worst case that plays: x = strength of its colour, y = 1 for roofs only.
  // Full colour by default; ?zonebuildings=blend|off set by layers/city.
  uZoneTint: { value: new THREE.Vector2(1, 0) },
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

/**
 * Where the map ends, the city sinks into the ground instead of stopping at a wall of buildings: over the
 * outer CITY_EDGE_SHARE of the shorter side of the city rectangle (Karachi's 8 km window: 1.6 km, Valencia:
 * 2.8 km), with the ease of smoothstep. Buildings lower and thin out one by one (also in the shadow pass),
 * trees shrink, roads thin out in patches. Nothing is pushed below the ground, because a far view cannot
 * tell a few metres under the ground from the ground.
 * A display assumption; the data inside the rectangle are drawn as before.
 */
export const CITY_EDGE_SHARE = 0.2;

// 0 inside, rising to 1 at the edge of the city rectangle (metres east and north). 0 without a rectangle.
const CITY_EDGE_FN = `float cityEdgeSink(vec2 en) {
  vec2 size = uCityRect.zw - uCityRect.xy;
  float m = min(size.x, size.y);
  if (m < 10.0) return 0.0;
  float d = min(min(en.x - uCityRect.x, uCityRect.z - en.x), min(en.y - uCityRect.y, uCityRect.w - en.y));
  return 1.0 - smoothstep(0.0, ${CITY_EDGE_SHARE.toFixed(3)} * m, d);
}`;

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
uniform float uPlan;
varying float vEdge;
varying float vEdgeDraw;
${CITY_EDGE_FN}`;

// Fragment side of the edge: a building whose draw number is below its edge value is left out, so toward the
// edge of the map the buildings thin out one by one, in the visible pass and in the shadow pass alike.
const CITY_EDGE_FRAG_PARS = `varying float vEdge;
varying float vEdgeDraw;`;
const CITY_EDGE_FRAG = `if (vEdge > 0.0 && vEdgeDraw < vEdge) discard;`;

function edgeFragment(fragmentShader: string): string {
  return fragmentShader
    .replace("#include <common>", `#include <common>\n${CITY_EDGE_FRAG_PARS}`)
    .replace("#include <clipping_planes_fragment>", `#include <clipping_planes_fragment>\n${CITY_EDGE_FRAG}`);
}

// A building on freed land sinks into the ground as the plan share goes from 0 to 1 (ease t²(3-2t), as in
// the deck.gl twin), and ends three metres below the ground so that its roof does not flicker in the ground plane.
const CITY_SINK = `vec2 cityUv = vec2((anchor.x - uCityRect.x) / (uCityRect.z - uCityRect.x), (uCityRect.w - anchor.y) / (uCityRect.w - uCityRect.y));
float inCity = step(0.0, cityUv.x) * step(cityUv.x, 1.0) * step(0.0, cityUv.y) * step(cityUv.y, 1.0);
vec3 zoneRaw = inCity * texture2D(uZone, cityUv).rgb;
// A full channel is land freed by that hazard: it takes the hazard's colour while the hazard plays. A weak grey is
// land freed by a hazard the scene has no playback for (liquefaction, landslide): it sinks with the plan, uncoloured.
vec3 zoneFlags = step(0.75, zoneRaw);
float freed = step(0.2, max(zoneRaw.r, max(zoneRaw.g, zoneRaw.b)));
float sink = freed * uPlan * uPlan * (3.0 - 2.0 * uPlan);
transformed.y = transformed.y * (1.0 - sink) - sink * 3.0;
// Toward the edge of the map: lower (not below the ground, which far views cannot resolve) and thin out.
vEdge = cityEdgeSink(anchor);
vEdgeDraw = fract(sin(dot(anchor, vec2(12.9898, 78.233))) * 43758.5453);
transformed.y *= 1.0 - vEdge;`;

function cityUniforms(shader: { uniforms: Record<string, THREE.IUniform> }) {
  shader.uniforms.uZone = shared.uZone;
  shader.uniforms.uCityRect = shared.uCityRect;
  shader.uniforms.uPlan = shared.uPlan;
}

/**
 * Upright tree instances shrink toward the ground at the edge of the city rectangle, with the buildings.
 * Wraps the material's own shader patch, if it has one.
 */
export function shrinkAtCityEdge<T extends THREE.Material>(material: T, key: string): T {
  const previous = material.onBeforeCompile;
  material.onBeforeCompile = (shader, renderer) => {
    previous.call(material, shader, renderer);
    shader.uniforms.uCityRect = shared.uCityRect;
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", `#include <common>\nuniform vec4 uCityRect;\n${CITY_EDGE_FN}`)
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        #ifdef USE_INSTANCING
          float treeScale = 1.0 - cityEdgeSink(vec2(instanceMatrix[3][0], -instanceMatrix[3][2]));
          transformed *= treeScale;
          // Scale the crown's height above the ground as well as its local geometry.
          transformed.y += (treeScale - 1.0) * instanceMatrix[3].y / instanceMatrix[1].y;
        #endif`,
      );
  };
  const own = material.customProgramCacheKey;
  material.customProgramCacheKey = () => `${own.call(material)}-city-edge-${key}`;
  return material;
}

/** Depth material for the shadow pass of the buildings: lowers the same buildings as the visible material. */
export function createBuildingDepthMaterial(): THREE.MeshDepthMaterial {
  const material = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
  material.onBeforeCompile = (shader) => {
    cityUniforms(shader);
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", `#include <common>\n${CITY_PARS}`)
      .replace("#include <begin_vertex>", `#include <begin_vertex>\n${CITY_SINK}`);
    shader.fragmentShader = edgeFragment(shader.fragmentShader);
  };
  material.customProgramCacheKey = () => "building-depth-city-edge";
  return material;
}

const NOISE_GLSL = `
float h21(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float vnoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  f = f * f * (3.0 - 2.0 * f);
  float a = h21(i);
  float b = h21(i + vec2(1.0, 0.0));
  float c = h21(i + vec2(0.0, 1.0));
  float d = h21(i + vec2(1.0, 1.0));
  return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}
float fbm2(vec2 p) {
  return 0.65 * vnoise(p) + 0.35 * vnoise(p * 2.13 + 7.1);
}`;

/**
 * PBR building material with procedural architectural facades, normal-mapped window reveals,
 * balcony slabs, interior glass depth + Fresnel sky reflections, roof tiles/membranes,
 * optional aerial roof ortho projection, and night lights.
 */
export function createBuildingMaterial(photos: Photo[] = []): THREE.MeshStandardMaterial {
  const used = photos;
  const photoUniforms: Record<string, THREE.IUniform> = {};
  used.forEach((p, i) => {
    photoUniforms[`uPhoto${i}`] = { value: p.texture };
    photoUniforms[`uPhotoExt${i}`] = { value: new THREE.Vector4(...p.extent) };
  });
  const photoDecls = used.map((_, i) => `uniform sampler2D uPhoto${i}; uniform vec4 uPhotoExt${i};`).join("\n");
  const photoLayers = used
    .map(
      (_, i) => `{
        vec2 puv = vec2((vWorldPos.x - uPhotoExt${i}.x) / (uPhotoExt${i}.z - uPhotoExt${i}.x),
                        (uPhotoExt${i}.w - vWorldPos.z) / (uPhotoExt${i}.w - uPhotoExt${i}.y));
        if (puv.x > 0.0 && puv.x < 1.0 && puv.y > 0.0 && puv.y < 1.0) {
          float edge = min(min(puv.x, 1.0 - puv.x), min(puv.y, 1.0 - puv.y));
          float w = smoothstep(0.0, 0.03, edge);
          roofCol = mix(roofCol, texture2D(uPhoto${i}, puv).rgb, w);
        }
      }`,
    )
    .join("\n");

  const material = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.86, metalness: 0.0 });
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uNight = shared.uNight;
    cityUniforms(shader);
    shader.uniforms.uReceive = shared.uReceive;
    shader.uniforms.uHazard = shared.uHazard;
    shader.uniforms.uHazardColor = shared.uHazardColor;
    shader.uniforms.uZoneTint = shared.uZoneTint;
    shader.uniforms.uFlood = shared.uFlood;
    shader.uniforms.uFloodRect = shared.uFloodRect;
    shader.uniforms.uFloodDepth = shared.uFloodDepth;
    Object.assign(shader.uniforms, photoUniforms);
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
        varying float vReceive;
        varying vec3 vWorldPos;
        varying vec3 vWorldN;
        varying vec3 vEyeDir;`,
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        vExtra = extra;
        vRoof = step(0.5, normal.y);
        vWorldN = normal;
        ${CITY_SINK}
        vec4 wp = modelMatrix * vec4(transformed, 1.0);
        vWorldPos = wp.xyz;
        vEyeDir = wp.xyz - cameraPosition;
        vZone = zoneFlags;
        vReceive = inCity * step(0.5, texture2D(uReceive, cityUv).r);
        ${FLOOD_LIGHTS}`,
      );

    if (MODEL) {
      shader.fragmentShader = shader.fragmentShader
        .replace(
          "#include <common>",
          `#include <common>
          uniform float uNight;
          uniform float uPlan;
          uniform vec3 uHazard;
          uniform vec3 uHazardColor[3];
          uniform vec2 uZoneTint;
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
          float wall = (1.0 - vRoof) * step(0.5, vExtra.z);
          float floorH = 3.2;
          float bayW = 3.4;
          vec2 cell = vec2(vExtra.x / bayW, vExtra.y / floorH);
          vec2 f = fract(cell);
          float floors = floor(vExtra.z / floorH);
          float lvl = floor(cell.y);
          float upper = step(1.0, lvl) * step(lvl, floors - 1.0);
          float win = upper * step(0.2, f.x) * step(f.x, 0.8) * step(0.25, f.y) * step(f.y, 0.82);
          float shop = (1.0 - step(1.0, lvl)) * step(0.06, f.x) * step(f.x, 0.94) * step(0.05, f.y) * step(f.y, 0.78);
          float aa = 1.0 - smoothstep(0.25, 0.6, max(fwidth(cell.x), fwidth(cell.y)));
          float glass = wall * max(win, shop * step(6.0, vExtra.z)) * aa;
          // Far facades keep most of the wall tone, so the city reads cream from a distance.
          float farGlass = wall * (1.0 - aa) * step(1.0, floors) * 0.16;
          float slab = wall * upper * (1.0 - step(0.06, f.y)) * step(0.12, f.x) * step(f.x, 0.88) * aa;
          float plinth = wall * (1.0 - smoothstep(0.0, 0.9, vExtra.y));
          float contact = mix(0.62, 1.0, smoothstep(0.0, 5.0, vExtra.y + vRoof * 10.0));
          vec2 winId = floor(cell) + vec2(floor(vExtra.w * 97.0 + 0.5), 0.0);
          float rnd = h21(winId);
          vec3 glassCol = mix(vec3(0.48, 0.57, 0.69), vec3(0.62, 0.7, 0.8), rnd);
          diffuseColor.rgb *= mix(1.0, contact, 0.35);
          diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.86, plinth);
          diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.7, slab);
          float shutter = step(0.55, rnd) * step(1.0 - (rnd - 0.55) * 1.6, f.y) * win * aa;
          diffuseColor.rgb = mix(diffuseColor.rgb, glassCol, glass * (1.0 - shutter));
          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.58, 0.66, 0.76), farGlass);
          diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.84, 0.78, 0.68), shutter * 0.9);
          float isGlass = glass * (1.0 - shutter);
          float lit = (step(0.68, h21(winId + 13.1)) * isGlass + farGlass * 0.6) * (1.0 - vLightsOut);
          vec3 hz = vZone * uHazard * uHazard * (3.0 - 2.0 * uHazard);
          float hzSum = hz.r + hz.g + hz.b;
          vec3 hzColor = (hz.r * uHazardColor[0] + hz.g * uHazardColor[1] + hz.b * uHazardColor[2]) / max(hzSum, 0.0001);
          diffuseColor.rgb = mix(diffuseColor.rgb, hzColor, 0.82 * uZoneTint.x * mix(1.0, vRoof, uZoneTint.y) * max(hz.r, max(hz.g, hz.b)));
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
      shader.fragmentShader = edgeFragment(shader.fragmentShader);
      material.customProgramCacheKey = () => "building-v4-model-night-edge-tint";
      return material;
    }

    // Photoreal / realistic generated city shader
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        uniform float uNight;
        uniform float uPlan;
        uniform vec3 uHazard;
        uniform vec3 uHazardColor[3];
        uniform vec2 uZoneTint;
        ${photoDecls}
        varying vec4 vExtra;
        varying float vRoof;
        varying vec3 vZone;
        varying float vReceive;
        varying float vLightsOut;
        varying vec3 vWorldPos;
        varying vec3 vWorldN;
        varying vec3 vEyeDir;
        ${NOISE_GLSL}`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
        float isEquip = step(vExtra.z, -0.5) * (1.0 - step(vExtra.z, -1.5));
        float isParapet = step(vExtra.z, -1.5);
        float wall = (1.0 - vRoof) * step(0.5, vExtra.z);
        float bh = max(vExtra.z, 3.2);
        float bseed = vExtra.w;

        // 4 architectural styles based on height and deterministic building seed:
        // 0 = historic Valencia stucco/stone (tall shuttered windows + Juliet balconies)
        // 1 = mid-century residential block (horizontal balcony bands)
        // 2 = modern glass curtain-wall tower
        // 3 = low civic / industrial hall
        float isTower = step(28.0, bh) * step(0.32, bseed);
        float isHall = (1.0 - step(7.2, bh)) * step(0.72, bseed) * (1.0 - isTower);
        float isHistoric = (1.0 - isTower) * (1.0 - isHall) * (1.0 - step(24.0, bh)) * step(bseed, 0.52);
        float isBlock = (1.0 - isTower) * (1.0 - isHall) * (1.0 - isHistoric);

        float bayW = isTower * 2.4 + isHall * 4.6 + isHistoric * 2.55 + isBlock * 3.35;
        float floorH = isTower * 3.5 + isHall * 4.2 + isHistoric * 3.55 + isBlock * 3.15;

        vec2 cell = vec2(vExtra.x / bayW, vExtra.y / floorH);
        vec2 f = fract(cell);
        float floors = floor(bh / floorH);
        float lvl = floor(cell.y);
        float upper = step(1.0, lvl) * step(lvl, floors - 1.0);
        float aa = 1.0 - smoothstep(0.28, 0.65, max(fwidth(cell.x), fwidth(cell.y)));

        // Window bounds per archetype
        float xMin = isTower * 0.08 + isHall * 0.05 + isHistoric * 0.25 + isBlock * 0.17;
        float xMax = 1.0 - xMin;
        float yMin = isTower * 0.14 + isHall * 0.66 + isHistoric * 0.22 + isBlock * 0.27;
        float yMax = isTower * 0.94 + isHall * 0.90 + isHistoric * 0.87 + isBlock * 0.81;

        float inWinX = step(xMin, f.x) * step(f.x, xMax);
        float inWinY = step(yMin, f.y) * step(f.y, yMax);
        float win = upper * inWinX * inWinY;
        float shop = (1.0 - step(1.0, lvl)) * step(0.08, f.x) * step(f.x, 0.92) * step(0.04, f.y) * step(f.y, 0.76) * (1.0 - isHall);

        float glass = wall * max(win, shop * step(2.8, bh)) * aa;
        float farGlass = wall * (1.0 - aa) * step(1.0, floors) * (isTower * 0.55 + (1.0 - isTower) * 0.25);

        // Sill / lintel / frame border around each window for depth
        float frameX = (step(xMin - 0.045, f.x) * step(f.x, xMax + 0.045)) - inWinX;
        float sill = upper * inWinX * step(yMin - 0.07, f.y) * step(f.y, yMin) * (1.0 - isTower);
        float frame = wall * max(upper * inWinY * max(frameX, 0.0), sill) * aa;

        // Balcony slabs & railings
        float slab = wall * upper * (1.0 - step(0.075, f.y)) * step(0.08, f.x) * step(f.x, 0.92) * (isBlock + isHistoric * 0.7) * aa;
        float spandrel = wall * upper * (1.0 - step(0.14, f.y)) * isTower * aa;

        // Wall plaster / stone / brick micro-variation
        float wallGrain = fbm2(vec2(vExtra.x * 0.55 + bseed * 31.0, vExtra.y * 0.55));
        float finePlaster = vnoise(vec2(vExtra.x * 4.5, vExtra.y * 4.5));
        float brickCourses = isBlock * 0.04 * sin(vExtra.y * 18.0);
        float wallWeather = 0.92 + 0.12 * wallGrain + 0.05 * finePlaster + brickCourses;

        // Ground-floor stone plinth & ambient contact shadow at street level
        float plinthH = isHistoric * 1.1 + isBlock * 0.85 + isTower * 0.6;
        float plinth = wall * (1.0 - smoothstep(0.0, plinthH, vExtra.y));
        float contact = mix(0.56, 1.0, smoothstep(0.0, 5.5, vExtra.y + vRoof * 12.0));
        // Subtle top-of-wall grime under parapet
        float corniceAO = wall * smoothstep(bh - 1.2, bh, vExtra.y) * 0.14;

        diffuseColor.rgb *= mix(1.0, wallWeather, wall);
        diffuseColor.rgb *= mix(1.0, contact, 1.0 - isEquip);
        diffuseColor.rgb *= (1.0 - corniceAO);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.62, plinth);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 1.12, frame * 0.5);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * 0.68, slab);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.14, 0.16, 0.19), spandrel);

        // Per-window variation: interior parallax depth + Fresnel sky tint + persianas shutters
        vec2 winId = floor(cell) + vec2(floor(bseed * 97.0 + 0.5), 0.0);
        float rnd = h21(winId);
        vec3 eyeDir = normalize(vEyeDir);
        vec3 tanU = normalize(vec3(vWorldN.z, 0.0, -vWorldN.x) + vec3(0.0, 0.0, 0.0001));
        vec2 wuv = clamp((f - vec2(xMin, yMin)) / max(vec2(xMax - xMin, yMax - yMin), vec2(0.05)), 0.0, 1.0);
        vec2 parallax = vec2(dot(eyeDir, tanU), eyeDir.y) * 0.18;
        vec2 roomUv = clamp(wuv + parallax, 0.0, 1.0);
        float roomDepth = mix(0.45, 1.0, smoothstep(0.0, 0.7, roomUv.y)) * (0.75 + 0.25 * h21(winId + 3.7));
        vec3 interiorCol = mix(vec3(0.03, 0.04, 0.06), vec3(0.12, 0.13, 0.15), roomDepth * (1.0 - isTower * 0.5));
        float fresnel = pow(1.0 - max(dot(-eyeDir, normalize(vWorldN)), 0.0), 3.0);
        vec3 skyTint = mix(vec3(0.26, 0.36, 0.48), vec3(0.52, 0.64, 0.78), fresnel);
        vec3 glassCol = mix(interiorCol, skyTint, 0.35 + 0.5 * fresnel + 0.18 * isTower);

        // Shutters (persianas): common in Valencia on historic and residential blocks
        float shutterChance = isHistoric * 0.52 + isBlock * 0.42;
        float shutter = step(1.0 - shutterChance, rnd) * step(0.45 + 0.45 * fract(rnd * 7.3), f.y) * win * aa * (1.0 - isTower);
        float slat = 0.88 + 0.12 * sin(f.y * 90.0);
        vec3 shutterCol = mix(vec3(0.28, 0.25, 0.21), vec3(0.36, 0.31, 0.25), h21(winId + 8.1)) * slat;

        diffuseColor.rgb = mix(diffuseColor.rgb, glassCol, glass * (1.0 - shutter));
        diffuseColor.rgb = mix(diffuseColor.rgb, mix(vec3(0.09, 0.12, 0.16), vec3(0.24, 0.32, 0.42), isTower), farGlass);
        diffuseColor.rgb = mix(diffuseColor.rgb, shutterCol, shutter * 0.94);

        // Roof surface detail (terracotta tiles vs concrete/gravel membrane) & rooftop equipment
        float roofAA = 1.0 - smoothstep(0.15, 0.52, max(fwidth(vWorldPos.x * 1.8), fwidth(vWorldPos.z * 1.8)));
        float isTerracotta = vRoof * step(diffuseColor.b * 1.25, diffuseColor.r) * (1.0 - isEquip);
        float isFlatRoof = vRoof * (1.0 - isTerracotta) * (1.0 - isEquip) * (1.0 - isParapet);
        float roofNoise = fbm2(vWorldPos.xz * 0.18);
        float tileRib = sin(vWorldPos.x * 7.5 + bseed * 12.0) * roofAA;
        float tileCourse = fract(vWorldPos.z * 1.8);
        float tileShade = 0.92 + 0.08 * tileRib - 0.07 * smoothstep(0.85, 1.0, tileCourse) * roofAA;
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * tileShade * (0.9 + 0.2 * roofNoise), isTerracotta);

        float panelGrid = min(abs(fract(vWorldPos.x * 0.22) - 0.5), abs(fract(vWorldPos.z * 0.22) - 0.5));
        float seam = (1.0 - smoothstep(0.0, 0.03, panelGrid)) * roofAA;
        float roofGrain = vnoise(vWorldPos.xz * 1.9);
        diffuseColor.rgb = mix(diffuseColor.rgb, diffuseColor.rgb * (0.86 + 0.22 * roofNoise + 0.06 * roofGrain * roofAA - 0.1 * seam), isFlatRoof);

        // Equipment louvers/grilles
        float equipLouvers = isEquip * (1.0 - vRoof) * step(0.3, fract(vExtra.y * 4.0)) * 0.12;
        diffuseColor.rgb *= (1.0 - equipLouvers);

        // Analytical facade & roof normal perturbation gradients
        float dhdu = 0.0;
        float dhdv = 0.0;
        if (wall > 0.5 && aa > 0.05) {
          float edgeL = smoothstep(xMin - 0.04, xMin + 0.01, f.x) - smoothstep(xMin + 0.01, xMin + 0.04, f.x);
          float edgeR = smoothstep(xMax - 0.04, xMax - 0.01, f.x) - smoothstep(xMax - 0.01, xMax + 0.04, f.x);
          dhdu += (edgeL - edgeR) * upper * inWinY * 0.35 * aa;
          float edgeB = smoothstep(yMin - 0.04, yMin + 0.01, f.y) - smoothstep(yMin + 0.01, yMin + 0.04, f.y);
          float edgeT = smoothstep(yMax - 0.04, yMax - 0.01, f.y) - smoothstep(yMax - 0.01, yMax + 0.04, f.y);
          float slabBump = upper * (1.0 - step(0.08, f.y)) * (isBlock + isHistoric * 0.6);
          dhdv += ((edgeB - edgeT) * upper * inWinX * 0.38 + slabBump * 0.45) * aa;
          // Subtle plaster/masonry micro-bump
          float n0 = finePlaster;
          float nx1 = vnoise(vec2(vExtra.x * 4.5 + 0.2, vExtra.y * 4.5));
          float ny1 = vnoise(vec2(vExtra.x * 4.5, vExtra.y * 4.5 + 0.2));
          dhdu += (nx1 - n0) * (1.0 - glass) * 0.22;
          dhdv += (ny1 - n0) * (1.0 - glass) * 0.22;
        }

        float isGlass = glass * (1.0 - shutter);
        float lit = (step(0.68, h21(winId + 13.1)) * isGlass + farGlass * 0.35) * (1.0 - vLightsOut);
        ${used.length > 0 ? `if (vRoof > 0.5 && isEquip < 0.5) {
          vec3 roofCol = diffuseColor.rgb;
          ${photoLayers}
          diffuseColor.rgb = mix(roofCol, roofCol * (0.9 + 0.16 * roofNoise), 0.5);
        }` : ""}
        // City layer: hazard zone tint and receiving district brightening.
        vec3 hz = vZone * uHazard * uHazard * (3.0 - 2.0 * uHazard);
        float hzSum = hz.r + hz.g + hz.b;
        vec3 hzColor = (hz.r * uHazardColor[0] + hz.g * uHazardColor[1] + hz.b * uHazardColor[2]) / max(hzSum, 0.0001);
        diffuseColor.rgb = mix(diffuseColor.rgb, hzColor, 0.82 * uZoneTint.x * mix(1.0, vRoof, uZoneTint.y) * max(hz.r, max(hz.g, hz.b)));
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(1.0), 0.3 * vReceive * uPlan * uPlan * (3.0 - 2.0 * uPlan));`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, 0.06, isGlass);
        roughnessFactor = mix(roughnessFactor, 0.32, farGlass);
        roughnessFactor = mix(roughnessFactor, 0.55, isEquip);
        roughnessFactor = mix(roughnessFactor, 0.72 + 0.18 * roofNoise, isFlatRoof);`,
      )
      .replace(
        "#include <metalnessmap_fragment>",
        `#include <metalnessmap_fragment>
        metalnessFactor = mix(metalnessFactor, 0.42 + 0.15 * isTower, isGlass);
        metalnessFactor = mix(metalnessFactor, 0.25, isEquip);`,
      )
      .replace(
        "#include <normal_fragment_maps>",
        `#include <normal_fragment_maps>
        if (wall > 0.5) {
          vec3 tU = normalize(vec3(vWorldN.z, 0.0, -vWorldN.x) + vec3(0.0, 0.0, 0.0001));
          vec3 wPerturb = -tU * dhdu - vec3(0.0, 1.0, 0.0) * dhdv;
          normal = normalize(normal + (viewMatrix * vec4(wPerturb, 0.0)).xyz);
        } else if (isTerracotta > 0.5 && roofAA > 0.02) {
          float tg = cos(vWorldPos.x * 7.5 + bseed * 12.0) * 0.25 * roofAA;
          normal = normalize(normal + (viewMatrix * vec4(-tg, 0.0, 0.06 * roofAA, 0.0)).xyz);
        }`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        vec3 warm = mix(vec3(1.0, 0.72, 0.38), vec3(1.0, 0.88, 0.7), h21(winId + 4.7));
        totalEmissiveRadiance += warm * lit * uNight * (0.9 + 1.1 * h21(winId + 9.2));
        totalEmissiveRadiance += vec3(1.0, 0.8, 0.55) * shop * wall * aa * uNight * 0.7 * step(0.4, h21(winId + 2.3)) * step(6.0, bh) * (1.0 - vLightsOut);`,
      );
    shader.fragmentShader = edgeFragment(shader.fragmentShader);
  };
  material.customProgramCacheKey = () => `${MODEL ? "building-v3-model-night" : "building-v3-pbr"}-edge-tint-p${used.length}`;
  return material;
}

/** Asphalt and paving with sidewalks, kerb bevels, lane markings and aggregate grain. */
export function createRoadMaterial(): THREE.MeshStandardMaterial {
  const material = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.88,
    metalness: 0,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  material.onBeforeCompile = (shader) => {
    shader.uniforms.uTime = shared.uTime;
    shader.uniforms.uNight = shared.uNight;
    shader.uniforms.uCityRect = shared.uCityRect;
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>\nattribute vec4 extra;\nvarying vec4 vExtra;\nvarying vec3 vWorldPos;\nvarying float vEdge;\nuniform vec4 uCityRect;\n${CITY_EDGE_FN}`,
      )
      .replace(
        "#include <begin_vertex>",
        `#include <begin_vertex>
        vExtra = extra;
        vWorldPos = (modelMatrix * vec4(transformed, 1.0)).xyz;
        vEdge = cityEdgeSink(vec2(vWorldPos.x, -vWorldPos.z));`,
      );
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        uniform float uNight;
        varying vec4 vExtra;
        varying vec3 vWorldPos;
        varying float vEdge;
        ${NOISE_GLSL}`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
        // Toward the edge of the map the road net thins out in patches of about 9 m, with the buildings.
        if (vEdge > 0.0 && h21(floor(vWorldPos.xz / 9.0)) < vEdge) discard;
        float across = vExtra.y;
        float w = vExtra.z;
        float kind = vExtra.w;
        float isWater = step(1.5, kind);
        float hasSidewalk = ${MODEL ? "0.0" : "step(0.4, kind) * (1.0 - step(1.1, kind))"};
        float swFrac = hasSidewalk * min(1.2 / max(w, 3.0), 0.28);
        float edgeDist = min(across, 1.0 - across);
        float isSidewalk = hasSidewalk * (1.0 - step(swFrac, edgeDist));
        float isMarked = step(0.95, kind) * (1.0 - isWater);

        // Remap road carriage across 0..1 inside the curbs so lane markings stay centred.
        float roadSpan = max(1.0 - 2.0 * swFrac, 0.2);
        float carAcross = clamp((across - swFrac) / roadSpan, 0.0, 1.0);
        float carW = w * roadSpan;

        float lineW = 0.15 / max(carW, 1.0);
        float centre = (1.0 - step(lineW, abs(carAcross - 0.5))) * step(0.5, fract(vExtra.x / 9.0));
        float edge = (1.0 - step(lineW, abs(carAcross - 0.05))) + (1.0 - step(lineW, abs(carAcross - 0.95)));
        float mark = isMarked * (1.0 - isSidewalk) * clamp(centre + edge, 0.0, 1.0);

        // Aggregate grain & tire-wear lanes
        float agg = h21(floor(vec2(vExtra.x, across * w) * 3.5));
        float wear = smoothstep(0.15, 0.45, abs(carAcross - 0.5));
        ${
          MODEL
            ? "// Model look: a road is one flat colour, as in the design study. Grain, wear and lane markings turned to speckle from a distance."
            : `diffuseColor.rgb *= mix(0.88 + 0.14 * agg, 1.0, isWater);
        diffuseColor.rgb *= mix(0.94 + 0.08 * wear, 1.0, isSidewalk + isWater);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.76, 0.76, 0.72), mark);`
        }

        // Sidewalk paving tiles and kerb stone
        float tileU = fract(vExtra.x * 1.1);
        float tileV = fract((across < 0.5 ? across : 1.0 - across) * w * 1.1);
        float tileJoint = 1.0 - smoothstep(0.0, 0.04, min(min(tileU, 1.0 - tileU), min(tileV, 1.0 - tileV)));
        float kerbBand = hasSidewalk * (1.0 - smoothstep(0.0, 0.18 / max(w, 1.0), abs(edgeDist - swFrac)));
        vec3 swColor = vec3(0.32, 0.29, 0.25) * (0.94 + 0.08 * vnoise(vWorldPos.xz * 0.4)) * (1.0 - 0.15 * tileJoint);
        diffuseColor.rgb = mix(diffuseColor.rgb, swColor, isSidewalk);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.42, 0.39, 0.35), kerbBand * 0.85);
        // Gutter darkening right against the kerb
        float gutter = hasSidewalk * (1.0 - isSidewalk) * (1.0 - smoothstep(0.0, 0.5 / max(w, 1.0), edgeDist - swFrac));
        diffuseColor.rgb *= (1.0 - 0.22 * gutter);`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        ${
          MODEL
            ? "roughnessFactor = mix(1.0, 0.1, isWater);"
            : `roughnessFactor = mix(roughnessFactor, 0.68, (1.0 - isSidewalk) * (1.0 - isWater) * (1.0 - wear * 0.5));
        roughnessFactor = mix(roughnessFactor, 0.48, mark);
        roughnessFactor = mix(roughnessFactor, 0.1, isWater);`
        }`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        // Street lamps at night: warm pools every 25 m along each road.
        float pool = pow(max(0.0, 1.0 - abs(fract(vExtra.x / 25.0) - 0.5) * 2.6), 2.0);
        totalEmissiveRadiance += vec3(1.0, 0.62, 0.3) * uNight * (0.015 + 0.09 * pool) * (1.0 - isWater);`,
      );
  };
  material.customProgramCacheKey = () => (MODEL ? "road-v3-model-edge" : "road-v3-pbr-edge");
  return material;
}

/**
 * Water surface: animated multi-scale wave normals and Fresnel sky reflection on a PBR material.
 * `mask` decides where the surface exists (red channel above `threshold`), sampled in world XZ over `extent`.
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
  /**
   * Masks for the area outside `extent`, coarsest first (alpha channel: 1 = water, row 0 north).
   * When set, the surface outside `extent` exists only where one of them marks water; an empty list
   * ends the surface at `extent`. Without it the edge of `mask` runs on. The sea of the model look
   * uses it to continue beyond the land cover grid (scene/surroundings.ts).
   */
  outer?: { texture: THREE.Texture; extent: [number, number, number, number] }[];
  /** Share of its colour the surface gives off unlit by day (model look, see MODEL_GROUND_GLOW). */
  glow?: number;
  /** Fade into the haze beyond `extent`, complete after this many metres (model look, see MODEL_SURROUND.fade). */
  hazeWidth?: number;
  /**
   * Where the surface ends at `extent` (an empty `outer`), hand over to the ground below instead of ending in a
   * straight line. Over the zone in which the ground runs out into the surroundings (MODEL_SURROUND.edge of the
   * grid, scene/Ground.tsx) the surface is gone; over the same width further in it takes on the ground's matte
   * shading (no gloss, no fresnel, no waves). The ground under the sea has the sea's colour (MODEL_COVER.water,
   * MODEL_SEA), so the handover shows no line, and the ground's run-out and its fade into the haze end the water
   * as they end the land. `mask` must have the extent of the land cover grid.
   */
  edgeDissolve?: boolean;
}): THREE.MeshStandardMaterial {
  const material = new THREE.MeshStandardMaterial({
    color: opts.color,
    roughness: 0.05,
    metalness: 0.12,
    transparent: opts.transparent ?? true,
    opacity: opts.opacity,
    depthWrite: true,
  });
  const outer = opts.outer ?? [];
  const uniforms: Record<string, THREE.IUniform> = {
    uMask: { value: opts.mask },
    uExtent: { value: new THREE.Vector4(...opts.extent) },
    uThreshold: { value: opts.threshold },
    uWave: { value: opts.waveScale },
    uDepthStep: { value: opts.depthStep ?? 0 },
    uRise: { value: 1 },
    uGlow: { value: opts.glow ?? 0 },
    uNight: shared.uNight,
    uHaze: shared.uHaze,
    uHazeWidth: { value: opts.hazeWidth ?? 0 },
  };
  outer.forEach((o, i) => {
    uniforms[`uOuter${i}`] = { value: o.texture };
    uniforms[`uOuterExt${i}`] = { value: new THREE.Vector4(...o.extent) };
  });
  // Sampler arrays cannot be indexed in a loop in GLSL ES 3.0, so unroll per mask.
  const outerDecls = outer.map((_, i) => `uniform sampler2D uOuter${i}; uniform vec4 uOuterExt${i};`).join("\n");
  const outerLayers = outer
    .map(
      (_, i) => `{
          vec2 o = vec2((vWorld.x - uOuterExt${i}.x) / (uOuterExt${i}.z - uOuterExt${i}.x), (vWorld.z - uOuterExt${i}.y) / (uOuterExt${i}.w - uOuterExt${i}.y));
          if (o.x > 0.0 && o.x < 1.0 && o.y > 0.0 && o.y < 1.0) m = texture2D(uOuter${i}, o).a;
        }`,
    )
    .join("\n");
  material.userData.uniforms = uniforms;
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms, { uTime: shared.uTime });
    shader.vertexShader = shader.vertexShader
      .replace(
        "#include <common>",
        `#include <common>\nvarying vec3 vWorld;\nvarying vec3 vEyeDir;\n${opts.rising ? "attribute float aDepth;\nuniform float uRise;" : ""}`,
      )
      .replace("#include <begin_vertex>", `#include <begin_vertex>\n${opts.rising ? "transformed.y += aDepth * uRise;" : ""}`)
      .replace(
        "#include <worldpos_vertex>",
        `#include <worldpos_vertex>
        vec4 wp = modelMatrix * vec4(transformed, 1.0);
        vWorld = wp.xyz;
        vEyeDir = wp.xyz - cameraPosition;`,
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
        uniform float uGlow;
        uniform float uNight;
        uniform vec3 uHaze;
        uniform float uHazeWidth;
        ${outerDecls}
        varying vec3 vWorld;
        varying vec3 vEyeDir;
        vec2 waveGrad(vec2 p, float t) {
          vec2 g = vec2(0.0);
          g += vec2(0.8, 0.6) * cos(dot(p, vec2(0.8, 0.6)) * 0.21 + t * 1.3) * 0.21;
          g += vec2(-0.5, 0.86) * cos(dot(p, vec2(-0.5, 0.86)) * 0.37 + t * 1.7) * 0.37 * 0.6;
          g += vec2(0.2, -0.98) * cos(dot(p, vec2(0.2, -0.98)) * 0.83 + t * 2.3) * 0.83 * 0.3;
          g += vec2(-0.93, -0.37) * cos(dot(p, vec2(-0.93, -0.37)) * 1.9 + t * 3.1) * 1.9 * 0.14;
          g += vec2(0.45, 0.89) * cos(dot(p, vec2(0.45, 0.89)) * 3.7 - t * 2.7) * 3.7 * 0.06;
          return g;
        }`,
      )
      .replace(
        "#include <clipping_planes_fragment>",
        `#include <clipping_planes_fragment>
        vec2 maskUv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
        float m = texture2D(uMask, maskUv).r;
        ${opts.outer ? `if (maskUv.x < 0.0 || maskUv.x > 1.0 || maskUv.y < 0.0 || maskUv.y > 1.0) {
          m = 0.0;
          ${outerLayers}
        }` : ""}
        if (m <= uThreshold) discard;
        // 1 where the surface looks like the ground below it (edgeDissolve), else 0.
        float toGround = 0.0;
        ${opts.edgeDissolve ? `{
          // The ground runs out into the surroundings over the outer edge of the grid (scene/Ground.tsx): there
          // the ground alone shows; over the same width further in the surface turns into the ground's look.
          float rim = min(min(maskUv.x, 1.0 - maskUv.x), min(maskUv.y, 1.0 - maskUv.y));
          if (rim < ${MODEL_SURROUND.edge.toFixed(3)}) discard;
          toGround = 1.0 - smoothstep(${MODEL_SURROUND.edge.toFixed(3)}, ${(2 * MODEL_SURROUND.edge).toFixed(3)}, rim);
        }` : ""}`,
      )
      .replace(
        "#include <color_fragment>",
        `#include <color_fragment>
        if (uDepthStep > 0.0) {
          float depthM = m * 255.0 * uDepthStep;
          diffuseColor.a = clamp(0.35 + 0.22 * depthM, 0.35, 0.85);
        }
        float wFres = pow(1.0 - max(dot(-normalize(vEyeDir), vec3(0.0, 1.0, 0.0)), 0.0), 4.0);
        diffuseColor.rgb = mix(diffuseColor.rgb, vec3(0.42, 0.56, 0.66), wFres * 0.45 * (1.0 - toGround));`,
      )
      .replace(
        "#include <roughnessmap_fragment>",
        `#include <roughnessmap_fragment>
        roughnessFactor = mix(roughnessFactor, ${GROUND_SHADING.roughness.toFixed(3)}, toGround);`,
      )
      .replace(
        "#include <metalnessmap_fragment>",
        `#include <metalnessmap_fragment>
        metalnessFactor = mix(metalnessFactor, ${GROUND_SHADING.metalness.toFixed(3)}, toGround);`,
      )
      .replace(
        "#include <normal_fragment_maps>",
        `#include <normal_fragment_maps>
        vec2 wg = waveGrad(vWorld.xz, uTime) * 0.065 * uWave * (1.0 - toGround);
        vec3 wn = normalize(vec3(-wg.x, 1.0, -wg.y));
        normal = normalize((viewMatrix * vec4(wn, 0.0)).xyz);`,
      )
      .replace(
        "#include <emissivemap_fragment>",
        `#include <emissivemap_fragment>
        totalEmissiveRadiance += diffuseColor.rgb * uGlow * (1.0 - uNight);`,
      )
      .replace(
        "#include <opaque_fragment>",
        `#include <opaque_fragment>
        if (uHazeWidth > 0.0) {
          vec2 hazeOut = max(abs(vWorld.xz - 0.5 * (uExtent.xy + uExtent.zw)) - 0.5 * (uExtent.zw - uExtent.xy), 0.0);
          gl_FragColor.rgb = mix(gl_FragColor.rgb, uHaze, smoothstep(0.0, 1.0, length(hazeOut) / uHazeWidth));
        }`,
      );
  };
  material.customProgramCacheKey = () => `water-v3-${opts.waveScale}-${opts.threshold}-${opts.depthStep ? 1 : 0}-${opts.rising ? 1 : 0}-${opts.outer ? outer.length : "edge"}-${opts.edgeDissolve ? "dissolve" : "cut"}`;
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
