import { useMemo } from "react";
import * as THREE from "three";
import type { Grid } from "../api";
import { coverTexture, worldExtent } from "./textures";

const WORLD = 90_000;

/**
 * Ground plane coloured by the 20 m land cover grid, sampled by world position
 * (row 0 of the grid is north). Outside the grid the edge cells extend outward.
 */
export function Ground({ cover }: { cover: Grid }) {
  const material = useMemo(() => {
    const tex = coverTexture(cover);
    const m = new THREE.MeshStandardMaterial({ roughness: 0.97, metalness: 0 });
    const extent = new THREE.Vector4(...worldExtent(cover));
    m.onBeforeCompile = (shader) => {
      shader.uniforms.uCover = { value: tex };
      shader.uniforms.uExtent = { value: extent };
      shader.vertexShader = shader.vertexShader
        .replace("#include <common>", "#include <common>\nvarying vec3 vWorld;")
        .replace("#include <worldpos_vertex>", "#include <worldpos_vertex>\nvWorld = (modelMatrix * vec4(transformed, 1.0)).xyz;");
      shader.fragmentShader = shader.fragmentShader
        .replace(
          "#include <common>",
          `#include <common>
          uniform sampler2D uCover;
          uniform vec4 uExtent;
          varying vec3 vWorld;
          float gn(vec2 p) { return fract(sin(dot(floor(p), vec2(12.9898, 78.233))) * 43758.5453); }`,
        )
        .replace(
          "#include <map_fragment>",
          `vec2 cuv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
          vec3 cover = texture2D(uCover, cuv).rgb;
          // Fine variation: a 4 m and a 31 m noise so fields and lawns get texture up close.
          float v = 0.9 + 0.12 * gn(vWorld.xz / 4.0) + 0.08 * gn(vWorld.xz / 31.0);
          diffuseColor.rgb *= cover * v;`,
        );
    };
    m.customProgramCacheKey = () => "ground-v1";
    return m;
  }, [cover]);
  return (
    <mesh rotation-x={-Math.PI / 2} receiveShadow material={material}>
      <planeGeometry args={[WORLD, WORLD]} />
    </mesh>
  );
}
