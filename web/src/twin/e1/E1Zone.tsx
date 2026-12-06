import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo } from "react";
import type * as THREE from "three";
import type { TimeOfDay } from "./code";
import { createZoneMaterial, setZoneTime, type ZoneInputs, type ZoneKind } from "./zoneMaterial";

/**
 * A zone of E1 as a flat plane over its extent, for a layer to include:
 *
 *   const mask = useMemo(() => zoneMask(grids.wildfire), [grids.wildfire]);
 *   <E1Zone kind="fire" mask={mask} extent={worldExtent(grids.wildfire)} fade={() => twin.get().progress.fire ?? 0} time={time} />
 *
 * `fade` is read every frame (a number or a function), `front` likewise for the coast reveal. On a base
 * world with terrain the plane would lie under the ground, so `terrain` draws it on top (no depth test).
 */
export function E1Zone({
  kind,
  fade,
  front,
  time = "day",
  terrain = false,
  y = 0.4,
  renderOrder = 3,
  ...inputs
}: ZoneInputs & {
  kind: ZoneKind;
  fade: number | (() => number);
  front?: number | (() => number);
  time?: TimeOfDay;
  terrain?: boolean;
  y?: number;
  renderOrder?: number;
}) {
  const { mask, extent, depth, depthScale, reveal } = inputs;
  const material = useMemo(() => createZoneMaterial(kind, { mask, extent, depth, depthScale, reveal }), [kind, mask, extent, depth, depthScale, reveal]);
  useEffect(() => setZoneTime(material, kind, time), [material, kind, time]);
  useEffect(() => {
    material.depthTest = !terrain;
  }, [material, terrain]);
  useEffect(() => () => material.dispose(), [material]);
  const gl = useThree((s) => s.gl);
  useFrame(() => {
    const u = material.uniforms;
    u.uFade.value = typeof fade === "function" ? fade() : fade;
    if (front !== undefined) u.uFront.value = typeof front === "function" ? front() : front;
    u.uDpr.value = gl.getPixelRatio();
  });
  const [x0, zN, x1, zS] = extent;
  return (
    <mesh rotation-x={-Math.PI / 2} position={[(x0 + x1) / 2, y, (zN + zS) / 2]} material={material as THREE.Material} renderOrder={renderOrder}>
      <planeGeometry args={[x1 - x0, zS - zN]} />
    </mesh>
  );
}
