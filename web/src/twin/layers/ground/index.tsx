// Hazards of the ground that the second cities of the demo have and Valencia does not: the landslide zone
// (São Paulo) and the liquefaction zone (Karachi). Both are 100 m zone grids of the API (twin_api.city.build,
// keys "landslide" and "liquefaction"); a city without the grid draws nothing.
//
// The look follows E1 "area and edge" (scene/Hazards.tsx): a flat tint, a clear edge and a pattern in screen
// space, played from the store. E1 has no colours for these two hazards; the tones and patterns below are a
// proposal of the session "Digitaler Zwilling Valencia" for the design session.

import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../../api";
import { smooth, twin } from "../../core/store";
import { worldExtent } from "../../scene/textures";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions
const SLIDE = { tint: "#9a5b2c", edge: "#9a5b2c", opacity: 0.17, pattern: 1, lift: 0.52 }; // hatch from the other side than the coast
const LIQUEFACTION = { tint: "#7a6bb3", edge: "#7a6bb3", opacity: 0.17, pattern: 2, lift: 0.38 }; // level lines

const VERTEX = `
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }`;

const FRAGMENT = `
  uniform sampler2D uMask; uniform vec4 uExtent; uniform vec3 uTint; uniform vec3 uEdge;
  uniform float uOpacity; uniform float uFade; uniform int uPattern;
  varying vec3 vWorld;
  void main() {
    vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
    float m = texture2D(uMask, uv).r;
    float inside = smoothstep(0.37, 0.43, m);
    float edge = 1.0 - smoothstep(1.0, 2.2, abs(m - 0.4) / max(fwidth(m), 1e-5));
    if (inside <= 0.0 && edge <= 0.0) discard;
    float pattern = 0.0;
    if (uPattern == 1) pattern = step(mod(gl_FragCoord.x - gl_FragCoord.y, 11.0), 2.6) * 0.55;
    if (uPattern == 2) pattern = step(mod(gl_FragCoord.y, 9.0), 2.0) * 0.55;
    float fill = max(uOpacity, pattern) * inside;
    gl_FragColor = vec4(mix(uTint, uEdge, edge), max(fill, edge) * uFade);
    #include <colorspace_fragment>
  }`;

/** 255 on cells with a share in the zone, else 0. Sampled with linear filtering, the level 0.4 is the outline. */
function maskTexture(g: Grid): THREE.DataTexture {
  const bytes = new Uint8Array(g.values.length);
  for (let i = 0; i < bytes.length; i++) bytes[i] = g.values[i] > 0 ? 255 : 0;
  const tex = new THREE.DataTexture(bytes, g.width, g.height, THREE.RedFormat, THREE.UnsignedByteType);
  tex.magFilter = tex.minFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

function Zone({ id, grid, look }: { id: string; grid: Grid; look: typeof SLIDE }) {
  const mesh = useRef<THREE.Mesh>(null);
  const { terrain } = useWorld();
  const extent = useMemo(() => worldExtent(grid), [grid]);
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        transparent: true,
        depthWrite: false,
        // On a base world with terrain a flat area would sit under the ground, so it draws on top.
        depthTest: !terrain,
        uniforms: {
          uMask: { value: maskTexture(grid) },
          uExtent: { value: new THREE.Vector4(...extent) },
          uTint: { value: new THREE.Color(look.tint) },
          uEdge: { value: new THREE.Color(look.edge) },
          uOpacity: { value: look.opacity },
          uPattern: { value: look.pattern },
          uFade: { value: 0 },
        },
        vertexShader: VERTEX,
        fragmentShader: FRAGMENT,
      }),
    [grid, extent, look, terrain],
  );
  useFrame(() => {
    const p = twin.get().progress[id] ?? 0;
    if (mesh.current) mesh.current.visible = p > 0;
    material.uniforms.uFade.value = smooth(p);
  });
  const [x0, zN, x1, zS] = extent;
  return (
    <mesh ref={mesh} rotation-x={-Math.PI / 2} position={[(x0 + x1) / 2, look.lift, (zN + zS) / 2]} material={material} visible={false} renderOrder={3}>
      <planeGeometry args={[x1 - x0, zS - zN]} />
    </mesh>
  );
}

function Scene({ grids }: LayerContext) {
  return (
    <>
      {grids?.landslide ? <Zone id="slide" grid={grids.landslide} look={SLIDE} /> : null}
      {grids?.liquefaction ? <Zone id="liquefaction" grid={grids.liquefaction} look={LIQUEFACTION} /> : null}
    </>
  );
}

const layer: LayerDef = {
  id: "ground",
  order: 21,
  controls: [
    { id: "slide", label: "Landslide zone", note: "susceptibility moderate or higher", color: SLIDE.tint, duration_s: 4, counter: { today: "today.landslide.residents_in_zone", plan: "plan.landslide.residents_in_zone" } },
    { id: "liquefaction", label: "Liquefaction zone", note: "ground that can liquefy in the 475-year earthquake", color: LIQUEFACTION.tint, duration_s: 4, counter: { today: "today.liquefaction.residents_in_zone", plan: "plan.liquefaction.residents_in_zone" } },
  ],
  Scene,
};

export default layer;
