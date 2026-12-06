import { Environment, Sky } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { MODEL, MODEL_ATMOSPHERE, MODEL_SHADOW } from "../look";
import { shared as twinShared } from "../core/expose";
import { shared } from "../materials";
import { SHADOW_MAP_SIZES, type ShadowQuality } from "../viewPreferences";

export type TimeOfDay = "day" | "golden" | "night";

interface Preset {
  elevation: number; // degrees above the horizon
  azimuth: number; // degrees, 0 = north, clockwise
  sun: string;
  sunIntensity: number;
  ambient: number;
  fog: string;
  fogDensity: number;
  night: number;
  envIntensity: number;
}

export const PRESETS: Record<TimeOfDay, Preset> = {
  day: { elevation: 44, azimuth: 145, sun: "#fff2de", sunIntensity: 2.9, ambient: 0.24, fog: "#c2d2de", fogDensity: 0.000045, night: 0, envIntensity: 0.55 },
  golden: { elevation: 12, azimuth: 245, sun: "#ffb062", sunIntensity: 4.4, ambient: 0.26, fog: "#d9b38c", fogDensity: 0.000065, night: 0.25, envIntensity: 0.62 },
  night: { elevation: 35, azimuth: 120, sun: "#8fa6ff", sunIntensity: 0.35, ambient: 0.16, fog: "#070b14", fogDensity: 0.00008, night: 1, envIntensity: 0.14 },
};

function sunVector(p: Preset): THREE.Vector3 {
  const el = THREE.MathUtils.degToRad(p.elevation);
  const az = THREE.MathUtils.degToRad(p.azimuth);
  // North is -Z, east is +X.
  return new THREE.Vector3(Math.sin(az) * Math.cos(el), Math.sin(el), -Math.cos(az) * Math.cos(el));
}

/**
 * Sun, sky, image-based light from the sky, fog and a shadow frustum that
 * follows the point the camera looks at.
 */
function GradientSky({ zenith, horizon }: { zenith: string; horizon: string }) {
  const material = useMemo(
    () =>
      new THREE.ShaderMaterial({
        side: THREE.BackSide,
        depthWrite: false,
        fog: false,
        uniforms: { uZenith: { value: new THREE.Color(zenith) }, uHorizon: { value: new THREE.Color(horizon) } },
        vertexShader: `varying vec3 vDir;
          void main() {
            vDir = normalize(position);
            gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
            gl_Position.z = gl_Position.w;
          }`,
        fragmentShader: `uniform vec3 uZenith; uniform vec3 uHorizon; varying vec3 vDir;
          void main() {
            float t = smoothstep(0.0, 0.5, normalize(vDir).y);
            gl_FragColor = vec4(mix(uHorizon, uZenith, t), 1.0);
          }`,
      }),
    [zenith, horizon],
  );
  useEffect(() => () => material.dispose(), [material]);
  return (
    <mesh material={material} scale={50000} frustumCulled={false} renderOrder={-1}>
      <sphereGeometry args={[1, 32, 16]} />
    </mesh>
  );
}

export function Atmosphere({
  time,
  target,
  shadows = "high",
  envResolution = 128,
  model = MODEL,
}: {
  time: TimeOfDay;
  target: React.RefObject<THREE.Vector3>;
  shadows?: ShadowQuality;
  envResolution?: number;
  /** False where the model look does not apply: the other look, and the Google 3D tiles, which carry their own daylight. */
  model?: boolean;
}) {
  // The model look keeps the sun position of the preset (except by day) and brings its own colours and sky light.
  const look = model ? MODEL_ATMOSPHERE[time] : null;
  const preset = useMemo<Preset>(() => {
    const p = PRESETS[time];
    return look
      ? { ...p, elevation: look.elevation ?? p.elevation, azimuth: look.azimuth ?? p.azimuth, sun: look.sun, sunIntensity: look.sunIntensity, fog: look.fog, fogDensity: look.fogDensity ?? p.fogDensity, envIntensity: look.env }
      : p;
  }, [time, look]);
  const sun = useRef<THREE.DirectionalLight>(null);
  const sunDir = useMemo(() => sunVector(preset), [preset]);
  const dir = sunDir;
  const { scene, gl } = useThree();
  const shadowsOn = shadows !== "off";
  const shadowMapSize = shadows === "off" ? 1024 : Math.max(SHADOW_MAP_SIZES[shadows], look?.shadowMap ?? 0);
  // The model look keeps shadows in views of a whole district (MODEL_SHADOW).
  const maxShadowReach = look
    ? MODEL_SHADOW.reach[shadows === "off" ? "medium" : shadows]
    : shadows === "ultra" ? 1600 : shadows === "high" ? 1250 : 900;

  useEffect(() => {
    scene.fog = new THREE.FogExp2(preset.fog, preset.fogDensity);
    scene.background = look ? new THREE.Color(look.horizon) : time === "night" ? new THREE.Color("#060a14") : null;
    scene.environmentIntensity = preset.envIntensity;
    shared.uNight.value = preset.night;
    // Ground and sea of the model look fade into the sky's colour at the horizon (scene/Ground.tsx).
    shared.uHaze.value.set(look ? look.horizon : preset.fog);
  }, [scene, preset, time, look]);

  useEffect(() => {
    gl.shadowMap.enabled = shadowsOn;
    gl.shadowMap.needsUpdate = true;
    const light = sun.current;
    if (light) {
      light.shadow.mapSize.set(shadowMapSize, shadowMapSize);
      if (light.shadow.map) {
        light.shadow.map.dispose();
        light.shadow.map = null;
      }
    }
  }, [gl, shadowsOn, shadowMapSize]);

  // A recorder can move the sun during a take (a time lapse over a square): window.twin.shared.sun =
  // { elevation, azimuth } in degrees overrides the preset's position for as long as it is set. The colours stay
  // those of the time of day.
  const moved = useMemo(() => new THREE.Vector3(), []);
  useFrame((state, dt) => {
    shared.uTime.value += dt;
    const t = target.current;
    const light = sun.current;
    if (!t || !light) return;
    const o = twinShared.sun as { elevation?: number; azimuth?: number } | undefined;
    const dir = o ? moved.copy(sunVector({ ...preset, elevation: o.elevation ?? preset.elevation, azimuth: o.azimuth ?? preset.azimuth })) : sunDir;
    // Thin the haze as the camera rises, so the whole-city view stays readable.
    if (scene.fog instanceof THREE.FogExp2) {
      scene.fog.density = preset.fogDensity / Math.max(1, state.camera.position.y / 900);
    }
    if (!shadowsOn) {
      light.position.set(t.x + dir.x * 3000, dir.y * 3000, t.z + dir.z * 3000);
      return;
    }
    // Quantize shadow box size to 25 m steps so damping does not rebuild projection every frame,
    // while keeping street-level views crisp (~15-25 cm shadow texels).
    const rawReach = THREE.MathUtils.clamp(state.camera.position.distanceTo(t) * (look?.shadowReach ?? 0.65), 160, maxShadowReach);
    const reach = Math.round(rawReach / 25) * 25;
    // The light stands far enough away that the whole box lies in front of it; 3 km covers a box of up
    // to about 1.8 km, the model look's box reaches farther.
    const away = Math.max(3000, reach * 1.6);
    const cam = light.shadow.camera as THREE.OrthographicCamera;
    if (cam.right !== reach) {
      cam.left = -reach;
      cam.right = reach;
      cam.top = reach;
      cam.bottom = -reach;
      cam.far = Math.max(7000, away * 2.2);
      cam.updateProjectionMatrix();
      // A wide box has large shadow texels; the offset along the normal grows with them, so flat roofs do not shade themselves.
      if (look) light.shadow.normalBias = Math.max(0.6, ((2 * reach) / shadowMapSize) * 1.2);
    }
    // Snap to shadow texels so edges do not shimmer while panning.
    const texel = (2 * reach) / shadowMapSize;
    const sx = Math.round(t.x / texel) * texel;
    const sz = Math.round(t.z / texel) * texel;
    light.target.position.set(sx, 0, sz);
    light.position.set(sx + dir.x * away, dir.y * away, sz + dir.z * away);
    light.target.updateMatrixWorld();
  });

  const skySun = useMemo(
    () => (time === "night" ? new THREE.Vector3(0, -0.3, -1) : dir.clone().multiplyScalar(1000)),
    [time, dir],
  );

  return (
    <>
      {look ? (
        <GradientSky key={`sky-${time}`} zenith={look.zenith} horizon={look.horizon} />
      ) : (
        <Sky key={`sky-${time}`} distance={450000} sunPosition={skySun} turbidity={time === "golden" ? 6 : 3.5} rayleigh={time === "golden" ? 2.2 : 1.2} mieCoefficient={0.004} mieDirectionalG={0.85} />
      )}
      <Environment key={`env-${time}-${envResolution}`} frames={1} resolution={envResolution} environmentIntensity={preset.envIntensity}>
        <Sky sunPosition={skySun} turbidity={4} rayleigh={1.5} />
        <mesh rotation-x={-Math.PI / 2} position-y={-2} scale={1000}>
          <circleGeometry args={[1, 32]} />
          <meshBasicMaterial color={time === "night" ? "#0b101c" : time === "golden" ? "#9e7c5a" : "#b8a88c"} />
        </mesh>
        {time === "night" ? <ambientLight intensity={0.2} color="#203050" /> : null}
      </Environment>
      {look ? (
        <hemisphereLight args={[look.hemiSky, look.hemiGround, look.hemi]} />
      ) : (
        <hemisphereLight args={[time === "night" ? "#263656" : "#d6e6ff", time === "night" ? "#0b0f16" : "#9c8a72", preset.ambient]} />
      )}
      {look?.fill ? (
        <directionalLight
          color={look.fill.color}
          intensity={look.fill.intensity}
          position={sunVector({ ...preset, elevation: look.fill.elevation, azimuth: look.fill.azimuth }).multiplyScalar(1000)}
        />
      ) : null}
      <directionalLight
        ref={sun}
        color={preset.sun}
        intensity={preset.sunIntensity}
        castShadow={shadowsOn}
        shadow-mapSize={[shadowMapSize, shadowMapSize]}
        shadow-radius={look ? (look.shadowRadius ?? MODEL_SHADOW.radius) : 2.0}
        shadow-bias={-0.0004}
        shadow-normalBias={0.6}
        shadow-camera-near={10}
        shadow-camera-far={7000}
      />
    </>
  );
}
