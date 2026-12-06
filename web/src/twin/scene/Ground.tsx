import { useEffect, useMemo } from "react";
import * as THREE from "three";
import type { Grid } from "../api";
import { MODEL, MODEL_GROUND_GLOW, MODEL_SURROUND } from "../look";
import { shared } from "../materials";
import { NO_SURROUND, type Surround } from "./surroundings";
import { coverTexture, hazeWidth, worldExtent } from "./textures";

const WORLD = 90_000;

export interface Photo {
  texture: THREE.Texture;
  /** World extent x0, zNorth, x1, zSouth. */
  extent: [number, number, number, number];
}

/**
 * Keeps up to `maxSamplers` textures so shaders never exceed WebGL's 16-sampler
 * limit when an ortho set contains many 25 cm tiles: preserves the 2 coarsest
 * overview photos and composites the rest onto one 4096x4096 CanvasTexture.
 */
export function usePackedPhotos(photos: Photo[], maxSamplers = 8): Photo[] {
  const { packed, created } = useMemo(() => {
    if (photos.length <= maxSamplers) return { packed: photos, created: null as THREE.Texture | null };
    const overview = photos.slice(0, 2);
    const fine = photos.slice(2);
    let minX = Infinity;
    let minZ = Infinity;
    let maxX = -Infinity;
    let maxZ = -Infinity;
    for (const p of fine) {
      minX = Math.min(minX, p.extent[0]);
      minZ = Math.min(minZ, p.extent[1]);
      maxX = Math.max(maxX, p.extent[2]);
      maxZ = Math.max(maxZ, p.extent[3]);
    }
    const size = 4096;
    const canvas = document.createElement("canvas");
    canvas.width = size;
    canvas.height = size;
    const ctx = canvas.getContext("2d");
    if (ctx && maxX > minX && maxZ > minZ) {
      for (const p of fine) {
        const img = p.texture.image as CanvasImageSource | undefined;
        if (!img) continue;
        const dx = ((p.extent[0] - minX) / (maxX - minX)) * size;
        const dy = ((p.extent[1] - minZ) / (maxZ - minZ)) * size;
        const dw = ((p.extent[2] - p.extent[0]) / (maxX - minX)) * size;
        const dh = ((p.extent[3] - p.extent[1]) / (maxZ - minZ)) * size;
        ctx.drawImage(img, dx, dy, dw, dh);
      }
    }
    const tex = new THREE.CanvasTexture(canvas);
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.anisotropy = 8;
    tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
    tex.needsUpdate = true;
    return { packed: [...overview, { texture: tex, extent: [minX, minZ, maxX, maxZ] as Photo["extent"] }], created: tex };
  }, [photos, maxSamplers]);

  useEffect(() => () => created?.dispose(), [created]);
  return packed;
}

/**
 * Ground plane. Map mode colours it by the 20 m land cover grid with smooth organic
 * FBM detail; photo mode lays aerial photos over it, coarsest first, with subtle
 * close-range micro-detail and roughness variation.
 *
 * Model look: outside the land cover grid the ground shows a placeholder for the region
 * (MODEL_SURROUND in look.ts). Without photos the colours of the grid's rim run on, blurred and
 * with a calm structure; with wide aerial photos of the project the region shows in the colours of
 * the land cover with the open sea in the water colour (scene/surroundings.ts). The painted ground
 * runs out into it over MODEL_SURROUND.edge of the grid's width. A cell without a class shows the
 * photos as well; where the project has none it keeps the colour of the class "none". Everything
 * fades into the haze of the time of day with the distance from the grid, in both ground modes, so
 * no frame shows the end of the plate.
 */
export function Ground({
  cover,
  photos,
  mode,
  shadows = true,
  surround = NO_SURROUND,
}: {
  cover: Grid;
  photos: Photo[];
  mode: "map" | "photo";
  shadows?: boolean;
  surround?: Surround[];
}) {
  const packed = usePackedPhotos(mode === "photo" ? photos : []);
  const { material, coverTex } = useMemo(() => {
    const tex = coverTexture(cover);
    const m = new THREE.MeshStandardMaterial({
      roughness: 0.94,
      metalness: 0,
      // Push the ground slightly away so the sea (+12 cm) and road/overlay ribbons never Z-fight with it from afar.
      polygonOffset: true,
      polygonOffsetFactor: 8,
      polygonOffsetUnits: 8,
    });
    const extent = new THREE.Vector4(...worldExtent(cover));
    const used = mode === "photo" ? packed : [];
    const model = MODEL && mode === "map";
    const around = model ? surround : [];
    const uniforms: Record<string, THREE.IUniform> = {
      uCover: { value: tex },
      uExtent: { value: extent },
      uGlow: { value: MODEL ? MODEL_GROUND_GLOW : 0 },
      uNight: shared.uNight,
      uHaze: shared.uHaze,
      uHazeWidth: { value: MODEL ? hazeWidth(cover, WORLD) : 0 },
    };
    around.forEach((s, i) => {
      uniforms[`uAround${i}`] = { value: s.texture };
      uniforms[`uAroundExt${i}`] = { value: new THREE.Vector4(...s.extent) };
    });
    const aroundDecls = around.map((_, i) => `uniform sampler2D uAround${i}; uniform vec4 uAroundExt${i};`).join("\n");
    const aroundLayers = around
      .map(
        (_, i) => `{
          vec2 auv = vec2((vWorld.x - uAroundExt${i}.x) / (uAroundExt${i}.z - uAroundExt${i}.x), (vWorld.z - uAroundExt${i}.y) / (uAroundExt${i}.w - uAroundExt${i}.y));
          float aedge = min(min(auv.x, 1.0 - auv.x), min(auv.y, 1.0 - auv.y));
          around = mix(around, texture2D(uAround${i}, auv).rgb, smoothstep(0.0, 0.03, aedge));
        }`,
      )
      .join("\n");
    used.forEach((p, i) => {
      uniforms[`uPhoto${i}`] = { value: p.texture };
      uniforms[`uPhotoExt${i}`] = { value: new THREE.Vector4(...p.extent) };
    });
    // Sampler arrays cannot be indexed in a loop in GLSL ES 3.0, so unroll per photo.
    // Guard each fetch by bounds so pixels outside an orthophoto skip the texture lookup.
    const decls = used.map((_, i) => `uniform sampler2D uPhoto${i}; uniform vec4 uPhotoExt${i};`).join("\n");
    const layers = used
      .map(
        (_, i) => `{
          vec2 puv = vec2((vWorld.x - uPhotoExt${i}.x) / (uPhotoExt${i}.z - uPhotoExt${i}.x),
                          (uPhotoExt${i}.w - vWorld.z) / (uPhotoExt${i}.w - uPhotoExt${i}.y));
          if (puv.x > 0.0 && puv.x < 1.0 && puv.y > 0.0 && puv.y < 1.0) {
            float edge = min(min(puv.x, 1.0 - puv.x), min(puv.y, 1.0 - puv.y));
            float w = smoothstep(0.0, 0.03, edge);
            ground = mix(ground, texture2D(uPhoto${i}, puv).rgb, w);
          }
        }`,
      )
      .join("\n");
    m.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, uniforms);
      shader.vertexShader = shader.vertexShader
        .replace("#include <common>", "#include <common>\nvarying vec3 vWorld;")
        .replace("#include <worldpos_vertex>", "#include <worldpos_vertex>\nvWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;");
      shader.fragmentShader = shader.fragmentShader
        .replace(
          "#include <common>",
          `#include <common>
          uniform sampler2D uCover;
          uniform vec4 uExtent;
          uniform float uGlow;
          uniform float uNight;
          uniform vec3 uHaze;
          uniform float uHazeWidth;
          ${decls}
          ${aroundDecls}
          varying vec3 vWorld;
          float gh(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
          float gn(vec2 p) { return gh(floor(p)); }
          float gvn(vec2 p) {
            vec2 i = floor(p);
            vec2 f = fract(p);
            f = f * f * (3.0 - 2.0 * f);
            return mix(mix(gh(i), gh(i + vec2(1.0, 0.0)), f.x), mix(gh(i + vec2(0.0, 1.0)), gh(i + vec2(1.0, 1.0)), f.x), f.y);
          }
          float gfbm(vec2 p) {
            return 0.55 * gvn(p) + 0.3 * gvn(p * 2.17 + 5.3) + 0.15 * gvn(p * 4.91 + 11.7);
          }`,
        )
        .replace(
          "#include <map_fragment>",
          `vec2 cuv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
          vec4 coverTexel = texture2D(uCover, cuv);
          vec3 ground = coverTexel.rgb;
          float macroVar = gfbm(vWorld.xz * 0.035);
          float microVar = gfbm(vWorld.xz * 0.45);
          ${
            MODEL
              ? `ground *= 0.98 + 0.02 * gn(vWorld.xz / 4.0) + 0.02 * gn(vWorld.xz / 31.0);`
              : `ground *= 0.84 + 0.22 * macroVar + 0.12 * microVar;`
          }
          ${
            model
              ? `{
            // Placeholder beyond the grid: the colours of the grid's rim as a soft wash, with a calm structure.
            vec2 gridOut = max(abs(vWorld.xz - 0.5 * (uExtent.xy + uExtent.zw)) - 0.5 * (uExtent.zw - uExtent.xy), 0.0);
            float rimFar = clamp(length(gridOut) / uHazeWidth, 0.0, 1.0);
            vec3 around = textureLod(uCover, clamp(cuv, 0.0, 1.0), ${MODEL_SURROUND.rimBlur[0].toFixed(2)} + ${(MODEL_SURROUND.rimBlur[1] - MODEL_SURROUND.rimBlur[0]).toFixed(2)} * smoothstep(0.0, 0.25, rimFar)).rgb;
            around *= ${(1 - 0.5 * (MODEL_SURROUND.structure[0] + MODEL_SURROUND.structure[1])).toFixed(3)} + ${MODEL_SURROUND.structure[0].toFixed(3)} * gfbm(vWorld.xz * 0.0009 + 3.1) + ${MODEL_SURROUND.structure[1].toFixed(3)} * gfbm(vWorld.xz * 0.0037 + 11.9);
            ${aroundLayers}
            float inGrid = smoothstep(0.0, ${MODEL_SURROUND.edge.toFixed(3)}, min(min(cuv.x, 1.0 - cuv.x), min(cuv.y, 1.0 - cuv.y)))${around.length ? " * coverTexel.a" : ""};
            ground = mix(around, ground, inGrid);
          }`
              : ""
          }
          ${layers}
          ${
            !MODEL && used.length > 0
              ? `// Subtle close-range surface grain so 0.8-2.7 m/px aerial imagery stays crisp at street level.
                 ground *= 0.95 + 0.10 * gvn(vWorld.xz * 1.4);`
              : ""
          }
          diffuseColor.rgb *= ground;`,
        )
        .replace(
          "#include <roughnessmap_fragment>",
          `#include <roughnessmap_fragment>
          ${MODEL ? "" : "roughnessFactor = mix(0.84, 0.97, microVar);"}`,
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
    m.customProgramCacheKey = () => `ground-v4-${mode}-${used.length}-${around.length}-${MODEL ? "model" : "photoreal"}`;
    return { material: m, coverTex: tex };
  }, [cover, packed, mode, surround]);

  useEffect(() => {
    return () => {
      material.dispose();
      coverTex.dispose();
    };
  }, [material, coverTex]);

  return (
    <mesh rotation-x={-Math.PI / 2} receiveShadow={shadows} material={material}>
      <planeGeometry args={[WORLD, WORLD, 32, 32]} />
    </mesh>
  );
}
