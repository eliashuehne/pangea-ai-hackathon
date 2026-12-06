import { useFrame } from "@react-three/fiber";
import { Bloom, EffectComposer, HueSaturation, N8AO, SMAA, TiltShift2 } from "@react-three/postprocessing";
import { useRef } from "react";
import * as THREE from "three";
import { MODEL_POST } from "../look";
import type { AntialiasingMode, AssetDetail } from "../viewPreferences";
import type { TimeOfDay } from "./Atmosphere";

const forward = new THREE.Vector3();

/**
 * Post-processing of the model look (values in look.ts, MODEL_POST): bluish contact shade whose
 * strength and radius follow the camera distance, no film tone curve, no vignette, and frame edges
 * that blur more the flatter the camera looks.
 *
 * The contact shade has a radius in screen pixels. Close up it gives blocks and street canyons
 * depth; from far away the same strength laid a grey veil over the whole built area, so it falls
 * back to a light setting.
 */
export function ModelEffects({
  time,
  tilt,
  ambientOcclusion,
  bloom,
  antialiasing,
  assetDetail,
  target,
}: {
  time: TimeOfDay;
  tilt: boolean;
  ambientOcclusion: boolean;
  bloom: boolean;
  antialiasing: AntialiasingMode;
  assetDetail: AssetDetail;
  /** The point the camera looks at; the contact shade follows the distance to it. */
  target: React.RefObject<THREE.Vector3>;
}) {
  const across = useRef<React.ComponentRef<typeof TiltShift2>>(null);
  const down = useRef<React.ComponentRef<typeof TiltShift2>>(null);
  const shade = useRef<React.ComponentRef<typeof N8AO>>(null);
  const A = MODEL_POST.ao;
  const T = MODEL_POST.tilt;
  useFrame((state) => {
    const pass = shade.current as unknown as { configuration?: { intensity: number; aoRadius: number } } | null;
    if (pass?.configuration) {
      const distance = target.current ? state.camera.position.distanceTo(target.current) : A.far.distance;
      const k = THREE.MathUtils.smoothstep(distance, A.near.distance, A.far.distance);
      const intensity = A.near.intensity + (A.far.intensity - A.near.intensity) * k;
      const radius = A.near.radiusPx + (A.far.radiusPx - A.near.radiusPx) * k;
      if (Math.abs(pass.configuration.intensity - intensity) > 0.01) pass.configuration.intensity = intensity;
      if (Math.abs(pass.configuration.aoRadius - radius) > 0.05) pass.configuration.aoRadius = radius;
    }
    if (!tilt) return;
    // Pitch from the camera itself (0 looks straight down), so it holds under the map controls, a flight and ?view=.
    state.camera.getWorldDirection(forward);
    const pitch = (Math.acos(THREE.MathUtils.clamp(-forward.y, -1, 1)) * 180) / Math.PI;
    const blur = T.blur[0] + (T.blur[1] - T.blur[0]) * THREE.MathUtils.smoothstep(pitch, T.pitch[0], T.pitch[1]);
    if (across.current) across.current.blur = blur;
    if (down.current) down.current.blur = blur;
  });
  const samples = assetDetail === "high" ? T.samples : T.samples / 2;
  const activeBloom = bloom && time === "night";
  return (
    <EffectComposer multisampling={0} enableNormalPass={false}>
      {ambientOcclusion ? (
        <N8AO ref={shade} halfRes screenSpaceRadius aoRadius={A.far.radiusPx} distanceFalloff={A.falloff} intensity={A.far.intensity} color={A.color} quality="medium" />
      ) : (
        <></>
      )}
      {activeBloom ? <Bloom mipmapBlur intensity={0.8} luminanceThreshold={0.55} luminanceSmoothing={0.2} /> : <></>}
      {tilt ? <TiltShift2 ref={across} blur={T.blur[0]} taper={T.taper} start={[0, 0.5]} end={[1, 0.5]} samples={samples} direction={[1, 0]} /> : <></>}
      {tilt ? <TiltShift2 ref={down} blur={T.blur[0]} taper={T.taper} start={[0, 0.5]} end={[1, 0.5]} samples={samples} direction={[0, 1]} /> : <></>}
      <HueSaturation saturation={MODEL_POST.saturation} />
      {antialiasing === "smaa" ? <SMAA /> : <></>}
    </EffectComposer>
  );
}
