import { useEffect, useMemo } from "react";
import * as THREE from "three";
import type { Grid } from "../api";
import { MODEL } from "../look";
import { coverTexture, worldExtent } from "./textures";

const WORLD = 90_000;

export interface Photo {
  texture: THREE.Texture;
  /** World extent x0, zNorth, x1, zSouth. */
  extent: [number, number, number, number];
}

/**
 * Ground plane. Map mode colours it by the 20 m land cover grid; photo mode lays
 * the aerial photos over it, coarsest first, each finer photo fading in at its
 * edges. Everything is sampled by world position.
 */
export function Ground({
  cover,
  photos,
  mode,
  shadows = true,
}: {
  cover: Grid;
  photos: Photo[];
  mode: "map" | "photo";
  shadows?: boolean;
}) {
  const { material, coverTex } = useMemo(() => {
    const tex = coverTexture(cover);
    const m = new THREE.MeshStandardMaterial({ roughness: 0.97, metalness: 0 });
    const extent = new THREE.Vector4(...worldExtent(cover));
    const used = mode === "photo" ? photos : [];
    const uniforms: Record<string, THREE.IUniform> = { uCover: { value: tex }, uExtent: { value: extent } };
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
          ${decls}
          varying vec3 vWorld;
          float gn(vec2 p) { return fract(sin(dot(floor(p), vec2(12.9898, 78.233))) * 43758.5453); }`,
        )
        .replace(
          "#include <map_fragment>",
          `vec2 cuv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
          vec3 ground = texture2D(uCover, cuv).rgb;
          // Fine variation: a 4 m and a 31 m noise so fields and lawns get texture up close.
          ground *= ${MODEL ? "0.98 + 0.02 * gn(vWorld.xz / 4.0) + 0.02 * gn(vWorld.xz / 31.0)" : "0.9 + 0.12 * gn(vWorld.xz / 4.0) + 0.08 * gn(vWorld.xz / 31.0)"};
          ${layers}
          diffuseColor.rgb *= ground;`,
        );
    };
    m.customProgramCacheKey = () => `ground-${mode}-${used.length}-${MODEL ? "model" : "photoreal"}`;
    return { material: m, coverTex: tex };
  }, [cover, photos, mode]);

  useEffect(() => {
    return () => {
      material.dispose();
      coverTex.dispose();
    };
  }, [material, coverTex]);

  return (
    <mesh rotation-x={-Math.PI / 2} receiveShadow={shadows} material={material}>
      <planeGeometry args={[WORLD, WORLD]} />
    </mesh>
  );
}
