import * as THREE from "three";
import type { CityMeta, FeatureCollection, Grid } from "../api";
import { lonLatToWorld } from "../frame";
import { smoothMask } from "./terrain";
import { gridSampler, worldExtent } from "./textures";

// E1 "area and edge": the hazard and plan look chosen for the twin. Calm areas with a firm edge,
// one colour per hazard. This file holds the look as one GLSL function that any material can call
// by world position, so the same drawing lands on the photoreal tiles, on a terrain relief or on a
// flat ground. No number comes from here: depth classes read the flood_river grid of the API.
// Colours, widths and rules follow `twin/e1/manifest.json` (branch twin-design, format e1-layers/1).
// The masks are built here from the API grids, because the viewer only talks to the API.

export const E1 = {
  river: "#1f66c9",
  riverSteps: ["#c4dbf5", "#92bbeb", "#5c93dc"],
  coast: "#56b4e9",
  coastLine: "#268bcc",
  fire: "#d24a1e",
  plan: "#009e73",
  freed: "#bde6db",
  receiving: "#22ab85",
} as const;

/** River depth classes in metres: under 1 m, 1 to 3 m, over 3 m. */
export const DEPTH_BREAKS_M = [1, 3] as const;

export type E1Layer = "river" | "coast" | "fire" | "plan";

export interface E1Uniforms {
  [uniform: string]: THREE.IUniform;
  uE1River: THREE.IUniform<THREE.Texture | null>;
  uE1Coast: THREE.IUniform<THREE.Texture | null>;
  uE1Fire: THREE.IUniform<THREE.Texture | null>;
  uE1Plan: THREE.IUniform<THREE.Texture | null>;
  uE1ExtFlood: THREE.IUniform<THREE.Vector4>;
  uE1ExtFire: THREE.IUniform<THREE.Vector4>;
  uE1ExtPlan: THREE.IUniform<THREE.Vector4>;
  /** Fade of river, coast, fire, plan from 0 to 1. */
  uE1On: THREE.IUniform<THREE.Vector4>;
  uE1DepthScale: THREE.IUniform<number>;
  /** Device pixels per CSS pixel, so line widths match on every screen and in the recorder. */
  uE1Px: THREE.IUniform<number>;
  /** Receiving districts: 0 not drawn, 1 edge only, 2 edge and a faint tint. */
  uE1District: THREE.IUniform<number>;
}

/** How districts that take residents in are marked where no single roofs can be coloured. */
export type DistrictMark = "none" | "edge" | "faint";
export const DISTRICT_MARK: Record<DistrictMark, number> = { none: 0, edge: 1, faint: 2 };

const c = (hex: string) => {
  const col = new THREE.Color(hex);
  return `vec3(${col.r.toFixed(4)}, ${col.g.toFixed(4)}, ${col.b.toFixed(4)})`;
};

/** Declarations and the function `vec4 e1Overlay(vec3 world)`: colour and coverage of the E1 drawing. */
export const E1_GLSL = /* glsl */ `
uniform sampler2D uE1River; uniform sampler2D uE1Coast; uniform sampler2D uE1Fire; uniform sampler2D uE1Plan;
uniform vec4 uE1ExtFlood; uniform vec4 uE1ExtFire; uniform vec4 uE1ExtPlan;
uniform vec4 uE1On; uniform float uE1DepthScale; uniform float uE1Px; uniform float uE1District;

vec2 e1Uv(vec2 xz, vec4 ext) { return vec2((xz.x - ext.x) / (ext.z - ext.x), (xz.y - ext.y) / (ext.w - ext.y)); }
float e1In(vec2 uv) { return step(0.0, uv.x) * step(uv.x, 1.0) * step(0.0, uv.y) * step(uv.y, 1.0); }
// Area where a smoothed mask is above 0.4, and a line of the given width (CSS pixels) on that edge.
float e1Area(float m) { float w = max(fwidth(m), 1e-5); return smoothstep(0.4 - w, 0.4 + w, m); }
float e1Edge(float m, float width) {
  float w = max(fwidth(m), 1e-5);
  float half_ = 0.5 * width * uE1Px;
  return 1.0 - smoothstep(half_ - 0.6, half_ + 0.6, abs(m - 0.4) / w);
}
float e1Contour(float v, float at, float width) {
  float w = max(fwidth(v), 1e-5);
  float half_ = 0.5 * width * uE1Px;
  return 1.0 - smoothstep(half_ - 0.6, half_ + 0.6, abs(v - at) / w);
}
// Patterns are fixed to the ground in nested sets of 30 m x 2^k (30, 60, 120, 240, 480 m and on).
// The set whose spacing is 8 to 16 pixels on screen shows; near the lower end every second line
// fades, so the change to the next set does not jump and nothing slides when the camera moves.
float e1Set(float mpp, out float blend) {
  float l = log2(8.0 * uE1Px * mpp / 30.0);
  float o = ceil(l);
  blend = smoothstep(0.6, 1.0, l - (o - 1.0));
  return 30.0 * exp2(o);
}
float e1Stripe(float u, float spacing, float width, float mpp) {
  float d = abs(fract(u / spacing) - 0.5) * spacing;
  return 1.0 - smoothstep(0.5 * width - mpp, 0.5 * width + mpp, d);
}
float e1Hatch(vec2 xz, float mpp) {
  float blend;
  float spacing = e1Set(mpp, blend);
  // 45 degrees, from south-west to north-east, as in the hatch files of the E1 data.
  float u = (xz.x + xz.y) * 0.70710678;
  float width = 2.8 * uE1Px * mpp;
  return mix(e1Stripe(u, spacing, width, mpp), e1Stripe(u, 2.0 * spacing, width, mpp), blend);
}
float e1Dot(vec2 xz, float spacing, float radius, float mpp) {
  vec2 g = xz / spacing;
  g.x += 0.5 * mod(floor(g.y), 2.0);
  float d = length(fract(g) - 0.5) * spacing;
  return 1.0 - smoothstep(radius - mpp, radius + mpp, d);
}
float e1Dots(vec2 xz, float mpp) {
  float blend;
  float spacing = e1Set(mpp, blend);
  float radius = 2.6 * uE1Px * mpp;
  return mix(e1Dot(xz, spacing, radius, mpp), e1Dot(xz, 2.0 * spacing, radius, mpp), blend);
}
vec4 e1Over(vec4 under, vec3 col, float a) { return vec4(mix(under.rgb, col, a), under.a + a * (1.0 - under.a)); }

/** rgb and coverage of the E1 drawing at a world position; riverArea switches the river area on. */
vec4 e1Draw(vec3 world, float riverArea) {
  vec4 acc = vec4(0.0);
  vec2 xz = world.xz;
  // Metres per screen pixel on the surface.
  float mpp = max(0.5 * (length(dFdx(xz)) + length(dFdy(xz))), 1e-3);

  if (uE1On.w > 0.001) {
    vec2 uv = e1Uv(xz, uE1ExtPlan);
    vec3 p = texture2D(uE1Plan, uv).rgb * e1In(uv);
    acc = e1Over(acc, ${c(E1.freed)}, 0.84 * e1Area(p.r) * uE1On.w);
    acc = e1Over(acc, ${c(E1.plan)}, 0.9 * e1Edge(p.r, 2.4) * uE1On.w);
    // E1 has no area tint for districts: green lies on freed land and on the roofs of the buildings
    // that take residents in. Tiles have no single roofs, so a district shows as a thin edge at
    // most, or with a faint tint by the root of its inflow (uE1District). Both stop at freed land.
    float outside = 1.0 - e1Area(p.r);
    acc = e1Over(acc, ${c(E1.receiving)}, step(1.5, uE1District) * (0.05 + 0.09 * p.b) * e1Area(p.g) * outside * uE1On.w);
    acc = e1Over(acc, ${c(E1.plan)}, step(0.5, uE1District) * 0.7 * e1Edge(p.g, 1.4) * (1.0 - smoothstep(0.02, 0.2, p.r)) * uE1On.w);
  }
  if (uE1On.z > 0.001) {
    vec2 uv = e1Uv(xz, uE1ExtFire);
    float m = texture2D(uE1Fire, uv).r * e1In(uv);
    float area = e1Area(m);
    acc = e1Over(acc, ${c(E1.fire)}, 0.17 * area * uE1On.z);
    acc = e1Over(acc, ${c(E1.fire)}, 0.92 * area * e1Dots(xz, mpp) * uE1On.z);
    acc = e1Over(acc, ${c(E1.fire)}, e1Edge(m, 3.0) * uE1On.z);
  }
  vec2 fuv = e1Uv(xz, uE1ExtFlood);
  float fin = e1In(fuv);
  if (uE1On.x > 0.001) {
    vec2 r = texture2D(uE1River, fuv).rg * fin;
    float d = r.r * 255.0 * uE1DepthScale;
    float area = e1Area(r.g);
    float wd = max(fwidth(d), 1e-4);
    vec3 col = mix(${c(E1.riverSteps[0])}, ${c(E1.riverSteps[1])}, smoothstep(${DEPTH_BREAKS_M[0].toFixed(1)} - wd, ${DEPTH_BREAKS_M[0].toFixed(1)} + wd, d));
    col = mix(col, ${c(E1.riverSteps[2])}, smoothstep(${DEPTH_BREAKS_M[1].toFixed(1)} - wd, ${DEPTH_BREAKS_M[1].toFixed(1)} + wd, d));
    float lines = max(e1Contour(d, ${DEPTH_BREAKS_M[0].toFixed(1)}, 1.4), e1Contour(d, ${DEPTH_BREAKS_M[1].toFixed(1)}, 1.4));
    col = mix(col, vec3(1.0), 0.67 * lines);
    acc = e1Over(acc, col, 0.85 * area * riverArea * uE1On.x);
    acc = e1Over(acc, ${c(E1.river)}, e1Edge(r.g, 3.2) * uE1On.x);
  }
  if (uE1On.y > 0.001) {
    float m = texture2D(uE1Coast, fuv).r * fin;
    float area = e1Area(m);
    acc = e1Over(acc, ${c(E1.coast)}, 0.2 * area * uE1On.y);
    acc = e1Over(acc, ${c(E1.coastLine)}, 0.92 * area * e1Hatch(xz, mpp) * uE1On.y);
    acc = e1Over(acc, ${c(E1.coastLine)}, e1Edge(m, 3.0) * uE1On.y);
  }
  return acc;
}
`;

function r8(data: Uint8Array, width: number, height: number, channels: 1 | 2): THREE.DataTexture {
  const tex = new THREE.DataTexture(data, width, height, channels === 1 ? THREE.RedFormat : THREE.RGFormat, THREE.UnsignedByteType);
  tex.magFilter = tex.minFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Smoothed zone mask of a grid: 1 where the byte is above `threshold`. With `water` (land cover
 * water share), cells that are open sea, port or lagoon (share above 0.5) are left out: two thirds
 * of the coastal flood cells lie on permanent water, and the hatch would cover the sea.
 */
function zoneTexture(grid: Grid, threshold: number, water?: Grid): THREE.DataTexture {
  const mask = new Uint8Array(grid.width * grid.height);
  const share = water ? gridSampler(water) : null;
  const [x0, zN, x1, zS] = worldExtent(grid);
  const cw = (x1 - x0) / grid.width, ch = (zS - zN) / grid.height;
  for (let i = 0; i < mask.length; i++) {
    if (grid.values[i] <= threshold) continue;
    const r = Math.floor(i / grid.width), col = i % grid.width;
    if (share && share(x0 + (col + 0.5) * cw, zN + (r + 0.5) * ch) > 0.5) continue;
    mask[i] = 1;
  }
  return r8(smoothMask(mask, grid.width, grid.height), grid.width, grid.height, 1);
}

/**
 * Zone on blocks of `block` x `block` cells: a block counts when any of its cells has a share of
 * the zone. The E1 data draw the wildfire zone on 100 m cells with any share; the API grid has
 * 20 m cells, so five by five of them make one block.
 */
function blockZoneTexture(grid: Grid, block: number): { texture: THREE.DataTexture; extent: THREE.Vector4 } {
  const bw = Math.ceil(grid.width / block), bh = Math.ceil(grid.height / block);
  const mask = new Uint8Array(bw * bh);
  for (let r = 0; r < grid.height; r++) {
    for (let col = 0; col < grid.width; col++) {
      if (grid.values[r * grid.width + col] > 0) mask[Math.floor(r / block) * bw + Math.floor(col / block)] = 1;
    }
  }
  const [x0, zN, x1, zS] = worldExtent(grid);
  const cw = (x1 - x0) / grid.width, ch = (zS - zN) / grid.height;
  return {
    texture: r8(smoothMask(mask, bw, bh), bw, bh, 1),
    extent: new THREE.Vector4(x0, zN, x0 + bw * block * cw, zN + bh * block * ch),
  };
}

/** River: depth byte in the red channel, smoothed zone mask in the green channel. */
function riverTexture(grid: Grid): THREE.DataTexture {
  const n = grid.width * grid.height;
  const mask = smoothMask(grid.values, grid.width, grid.height);
  const rg = new Uint8Array(n * 2);
  for (let i = 0; i < n; i++) {
    rg[2 * i] = grid.values[i];
    rg[2 * i + 1] = mask[i];
  }
  return r8(rg, grid.width, grid.height, 2);
}

type Ring = [number, number][];

/** Plan areas painted from the API layers: freed land in the red channel, receiving districts in green and blue. */
function planTexture(meta: CityMeta, freed?: FeatureCollection, districts?: FeatureCollection): { texture: THREE.Texture; extent: THREE.Vector4 } {
  const [x0, y0, x1, y1] = meta.extent;
  const metresPerPixel = 50;
  const width = Math.ceil((x1 - x0) / metresPerPixel), height = Math.ceil((y1 - y0) / metresPerPixel);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, width, height);
  ctx.globalCompositeOperation = "lighter";
  const paint = (fc: FeatureCollection | undefined, colour: (props: Record<string, unknown>) => string | null) => {
    if (!fc) return;
    for (const f of fc.features) {
      const fill = colour(f.properties);
      if (!fill) continue;
      ctx.fillStyle = fill;
      const g = f.geometry;
      const polys = g.type === "Polygon" ? [g.coordinates as Ring[]] : g.type === "MultiPolygon" ? (g.coordinates as Ring[][]) : [];
      for (const poly of polys) {
        ctx.beginPath();
        for (const ring of poly) {
          ring.forEach(([lon, lat], i) => {
            const [x, z] = lonLatToWorld(meta, lon, lat);
            const px = (x - x0) / metresPerPixel, py = (z + y1) / metresPerPixel;
            if (i) ctx.lineTo(px, py);
            else ctx.moveTo(px, py);
          });
          ctx.closePath();
        }
        ctx.fill("evenodd");
      }
    }
  };
  paint(freed, () => "#ff0000");
  // Districts that take residents in: green marks the area, blue grows with the root of the inflow.
  const inflow = (props: Record<string, unknown>) => Math.max(0, Number(props.residents_moved_in) || 0);
  const most = Math.max(1, ...(districts?.features ?? []).map((f) => inflow(f.properties)));
  paint(districts, (props) => {
    const moved = inflow(props);
    return moved > 0 ? `rgb(0, 255, ${Math.round(255 * Math.sqrt(moved / most))})` : null;
  });
  // Smooth the three channels like the other zones (two passes at 50 m match one pass at 100 m),
  // so the plan areas get the same rounded edge at 0.4.
  const image = ctx.getImageData(0, 0, width, height).data;
  const rgba = new Uint8Array(width * height * 4);
  for (let ch = 0; ch < 3; ch++) {
    const plane = new Float32Array(width * height);
    for (let i = 0; i < plane.length; i++) plane[i] = image[4 * i + ch] / 255;
    const smooth = smoothField(plane, width, height, 2);
    for (let i = 0; i < plane.length; i++) rgba[4 * i + ch] = Math.round(smooth[i] * 255);
  }
  const texture = new THREE.DataTexture(rgba, width, height, THREE.RGBAFormat, THREE.UnsignedByteType);
  texture.magFilter = texture.minFilter = THREE.LinearFilter;
  texture.wrapS = texture.wrapT = THREE.ClampToEdgeWrapping;
  texture.needsUpdate = true;
  // Row 0 of the canvas is north (z = -y1), like the grids.
  return { texture, extent: new THREE.Vector4(x0, -y1, x0 + width * metresPerPixel, -y1 + height * metresPerPixel) };
}

/** The smoothing kernel of smoothMask on a field of values from 0 to 1. */
function smoothField(src: Float32Array, width: number, height: number, passes: number): Float32Array {
  const a = src.slice();
  const b = new Float32Array(width * height);
  for (let k = 0; k < passes; k++) {
    for (let r = 0; r < height; r++) {
      for (let c2 = 0; c2 < width; c2++) {
        const i = r * width + c2;
        b[i] = ((c2 > 0 ? a[i - 1] : a[i]) + 2 * a[i] + (c2 < width - 1 ? a[i + 1] : a[i])) / 4;
      }
    }
    for (let r = 0; r < height; r++) {
      for (let c2 = 0; c2 < width; c2++) {
        const i = r * width + c2;
        a[i] = ((r > 0 ? b[i - width] : b[i]) + 2 * b[i] + (r < height - 1 ? b[i + width] : b[i])) / 4;
      }
    }
  }
  return a;
}

export interface E1Sources {
  meta: CityMeta;
  river: Grid;
  coast: Grid;
  fire: Grid;
  /** Land cover water share; the coastal zone leaves out permanent water. */
  water?: Grid;
  freed?: FeatureCollection;
  districts?: FeatureCollection;
}

/** One set of uniforms for every material that shows the E1 drawing. */
export function createE1Uniforms({ meta, river, coast, fire, water, freed, districts }: E1Sources): E1Uniforms {
  const plan = planTexture(meta, freed, districts);
  const fireZone = blockZoneTexture(fire, 5);
  return {
    uE1River: { value: riverTexture(river) },
    uE1Coast: { value: zoneTexture(coast, 0, water) },
    uE1Fire: { value: fireZone.texture },
    uE1Plan: { value: plan.texture },
    uE1ExtFlood: { value: new THREE.Vector4(...worldExtent(river)) },
    uE1ExtFire: { value: fireZone.extent },
    uE1ExtPlan: { value: plan.extent },
    uE1On: { value: new THREE.Vector4(0, 0, 0, 0) },
    uE1DepthScale: { value: river.encoding.scale ?? 1 },
    uE1Px: { value: 1 },
    uE1District: { value: DISTRICT_MARK.edge },
  };
}


/**
 * Lays the E1 drawing over a material, like a slide projected from above: the surface keeps its
 * own colour and light, and the drawing is mixed over the result. Works for the unlit materials of
 * the photoreal tiles and for lit standard materials. `riverArea` false leaves the river area to a
 * water surface mesh and draws only the river's edge.
 */
export function drapeE1<M extends THREE.Material>(material: M, uniforms: E1Uniforms, riverArea = true): M {
  // A flag on the material (not a module Symbol, which a hot reload renews) keeps the drawing from
  // being added twice; the check of the shader text covers a chain that already holds it.
  if (material.userData.e1Drape) return material;
  material.userData.e1Drape = true;
  const before = material.onBeforeCompile;
  material.onBeforeCompile = (shader, renderer) => {
    before?.call(material, shader, renderer);
    Object.assign(shader.uniforms, uniforms);
    if (shader.vertexShader.includes("vE1World")) return;
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vE1World;")
      .replace("#include <project_vertex>", "#include <project_vertex>\nvE1World = (modelMatrix * vec4(transformed, 1.0)).xyz;");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>\nvarying vec3 vE1World;\n${E1_GLSL}`)
      .replace(
        "#include <opaque_fragment>",
        `{
          vec4 e1 = e1Draw(vE1World, ${riverArea ? "1.0" : "0.0"});
          outgoingLight = mix(outgoingLight, e1.rgb, e1.a);
        }
        #include <opaque_fragment>`,
      );
  };
  const key = material.customProgramCacheKey?.bind(material);
  material.customProgramCacheKey = () => `${key ? key() : ""}|e1-${riverArea ? "area" : "edge"}`;
  material.needsUpdate = true;
  return material;
}
