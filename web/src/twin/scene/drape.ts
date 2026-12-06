import * as THREE from "three";
import type { CityMeta, FeatureCollection, Grid } from "../api";
import { lonLatToWorld } from "../frame";
import { byteTexture, worldExtent } from "./textures";

/**
 * Hazard and plan layers draped on the photoreal tiles. The tiles are one textured mesh, so the
 * layers tint the tile colours in the tile shader: each fragment looks up its world X/Z in the
 * layer textures. The elevation grid gives the ground height, so a tint can stay near the ground.
 */
export interface Drape {
  uniforms: {
    uDrapeTime: { value: number };
    uElev: { value: THREE.Texture };
    uElevExtent: { value: THREE.Vector4 };
    uElevCode: { value: THREE.Vector2 };
    uAnchor: { value: THREE.Vector2 };
    uFire: { value: THREE.Texture };
    uFireExtent: { value: THREE.Vector4 };
    uFireFade: { value: number };
    uPlan: { value: THREE.Texture };
    uPlanExtent: { value: THREE.Vector4 };
    uPlanFade: { value: number };
  };
}

const blank = () => {
  const t = new THREE.DataTexture(new Uint8Array(4), 1, 1, THREE.RGBAFormat);
  t.needsUpdate = true;
  return t;
};

export function createDrape(): Drape {
  return {
    uniforms: {
      uDrapeTime: { value: 0 },
      uElev: { value: blank() },
      uElevExtent: { value: new THREE.Vector4(0, 0, 1, 1) },
      uElevCode: { value: new THREE.Vector2(0, 0) },
      uAnchor: { value: new THREE.Vector2() },
      uFire: { value: blank() },
      uFireExtent: { value: new THREE.Vector4(0, 0, 1, 1) },
      uFireFade: { value: 0 },
      uPlan: { value: blank() },
      uPlanExtent: { value: new THREE.Vector4(0, 0, 1, 1) },
      uPlanFade: { value: 0 },
    },
  };
}

export function setDrapeElevation(drape: Drape, elevation: Grid, anchor: { x: number; z: number }) {
  const u = drape.uniforms;
  u.uElev.value = byteTexture(elevation);
  u.uElevExtent.value.set(...worldExtent(elevation));
  u.uElevCode.value.set(255 * (elevation.encoding.scale ?? 1), elevation.encoding.offset ?? 0);
  u.uAnchor.value.set(anchor.x, anchor.z);
}

export function setDrapeFire(drape: Drape, wildfire: Grid) {
  drape.uniforms.uFire.value = byteTexture(wildfire);
  drape.uniforms.uFireExtent.value.set(...worldExtent(wildfire));
}

/** Adds the drape to a tile material, chained after any shader change made before (tile fading). */
export function patchTileMaterial(material: THREE.Material, drape: Drape) {
  if (material.userData.twinDrape) return;
  material.userData.twinDrape = true;
  const previous = material.onBeforeCompile;
  material.onBeforeCompile = (shader, renderer) => {
    previous.call(material, shader, renderer);
    Object.assign(shader.uniforms, drape.uniforms);
    if (shader.vertexShader.includes("vDrapeWorld")) return;
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vDrapeWorld;")
      .replace("#include <project_vertex>", "#include <project_vertex>\nvDrapeWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;");
    shader.fragmentShader = shader.fragmentShader
      .replace(
        "#include <common>",
        `#include <common>
        varying vec3 vDrapeWorld;
        uniform float uDrapeTime;
        uniform sampler2D uElev; uniform vec4 uElevExtent; uniform vec2 uElevCode; uniform vec2 uAnchor;
        uniform sampler2D uFire; uniform vec4 uFireExtent; uniform float uFireFade;
        uniform sampler2D uPlan; uniform vec4 uPlanExtent; uniform float uPlanFade;
        vec2 drapeUv(vec4 e) { return vec2((vDrapeWorld.x - e.x) / (e.z - e.x), (vDrapeWorld.z - e.y) / (e.w - e.y)); }
        float drapeInside(vec2 uv) { return step(0.0, uv.x) * step(uv.x, 1.0) * step(0.0, uv.y) * step(uv.y, 1.0); }`,
      )
      .replace(
        "#include <map_fragment>",
        `#include <map_fragment>
        if (uFireFade > 0.001 || uPlanFade > 0.001) {
          // Height above the ground: elevation grid minus the curvature of the globe from the anchor.
          vec2 d = vDrapeWorld.xz - uAnchor;
          float ground = texture2D(uElev, drapeUv(uElevExtent)).r * uElevCode.x + uElevCode.y - dot(d, d) / 12742000.0;
          float above = vDrapeWorld.y - ground;
          if (uFireFade > 0.001) {
            vec2 fu = drapeUv(uFireExtent);
            float m = texture2D(uFire, fu).r * drapeInside(fu);
            float pulse = 0.75 + 0.25 * sin(uDrapeTime * 2.2 + vDrapeWorld.x * 0.01 + vDrapeWorld.z * 0.013);
            float a = smoothstep(0.02, 0.35, m) * uFireFade * (1.0 - smoothstep(30.0, 80.0, above)) * (0.28 + 0.25 * pulse);
            diffuseColor.rgb = mix(diffuseColor.rgb, vec3(1.0, 0.3, 0.08) * (0.9 + 0.4 * pulse), a);
          }
          if (uPlanFade > 0.001) {
            vec2 pu = drapeUv(uPlanExtent);
            vec4 p = texture2D(uPlan, pu) * drapeInside(pu);
            float low = 1.0 - smoothstep(6.0, 25.0, above);
            vec3 c = diffuseColor.rgb;
            c = mix(c, vec3(0.22, 0.48, 0.16) * (0.8 + 0.4 * dot(diffuseColor.rgb, vec3(0.33))), p.b * 0.7 * uPlanFade);
            c = mix(c, vec3(0.1, 0.75, 0.68), p.r * 0.38 * uPlanFade);
            c = mix(c, vec3(0.55, 1.0, 0.93), p.g * 0.95 * uPlanFade * low);
            diffuseColor.rgb = c;
          }
        }`,
      );
  };
  const key = material.customProgramCacheKey.bind(material);
  material.customProgramCacheKey = () => `${key()}-twin-drape`;
  material.needsUpdate = true;
}

type Ring = [number, number][];

function polygons(fc: FeatureCollection): Ring[][] {
  const out: Ring[][] = [];
  for (const f of fc.features) {
    const g = f.geometry;
    if (g.type === "Polygon") out.push(g.coordinates as Ring[]);
    else if (g.type === "MultiPolygon") out.push(...(g.coordinates as Ring[][]));
  }
  return out;
}

/**
 * Plan layers rasterised into one texture over their bounding box: red = housing district,
 * green = district outline, blue = freed land. Row 0 is north, like the grids.
 */
export function setDrapePlan(drape: Drape, meta: CityMeta, districts?: FeatureCollection, freed?: FeatureCollection) {
  const layers = { districts: districts ? polygons(districts) : [], freed: freed ? polygons(freed) : [] };
  const world = (ring: Ring) => ring.map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
  let x0 = Infinity, z0 = Infinity, x1 = -Infinity, z1 = -Infinity;
  for (const poly of [...layers.districts, ...layers.freed])
    for (const [x, z] of world(poly[0])) {
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); z0 = Math.min(z0, z); z1 = Math.max(z1, z);
    }
  if (!Number.isFinite(x0)) return;
  x0 -= 100; z0 -= 100; x1 += 100; z1 += 100;
  const mPerPx = Math.max((x1 - x0) / 4096, (z1 - z0) / 4096, 2);
  const canvas = document.createElement("canvas");
  canvas.width = Math.ceil((x1 - x0) / mPerPx);
  canvas.height = Math.ceil((z1 - z0) / mPerPx);
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.globalCompositeOperation = "lighter";
  const trace = (poly: Ring[]) => {
    for (const ring of poly) {
      world(ring).forEach(([x, z], i) => {
        const px = (x - x0) / mPerPx, py = (z - z0) / mPerPx;
        if (i === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      });
      ctx.closePath();
    }
  };
  const fill = (polys: Ring[][], style: string) => {
    ctx.fillStyle = style;
    ctx.beginPath();
    polys.forEach(trace);
    ctx.fill("evenodd");
  };
  fill(layers.freed, "#0000ff");
  fill(layers.districts, "#ff0000");
  ctx.strokeStyle = "#00ff00";
  ctx.lineWidth = Math.max(1.5, 14 / mPerPx);
  ctx.lineJoin = "round";
  ctx.beginPath();
  layers.districts.forEach(trace);
  ctx.stroke();
  const tex = new THREE.CanvasTexture(canvas);
  tex.flipY = false;
  tex.generateMipmaps = false;
  tex.minFilter = THREE.LinearFilter;
  tex.magFilter = THREE.LinearFilter;
  drape.uniforms.uPlan.value = tex;
  drape.uniforms.uPlanExtent.value.set(x0, z0, x1, z1);
}
