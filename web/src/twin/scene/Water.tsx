import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../api";
import { MODEL, MODEL_SEA } from "../look";
import { createWaterMaterial } from "../materials";
import { useWorld } from "../world/context";
import { byteTexture, worldExtent } from "./textures";

/** Sea, port and lagoon: a flat surface where the land cover water share is above half. */
export function Sea({ water }: { water: Grid }) {
  const material = useMemo(() => {
    const m = createWaterMaterial({
      color: MODEL ? MODEL_SEA : "#1d4d5c",
      mask: byteTexture(water),
      extent: worldExtent(water),
      threshold: 0.5,
      opacity: 1,
      waveScale: 1,
    });
    if (MODEL) {
      // The sea lies 12 cm above the ground. From far away the depth buffer cannot tell the two apart and
      // the light sea of the model look showed stripes of ground colour. Pull the sea toward the camera.
      m.polygonOffset = true;
      m.polygonOffsetFactor = -8;
      m.polygonOffsetUnits = -8;
    }
    return m;
  }, [water]);
  return (
    <mesh rotation-x={-Math.PI / 2} position-y={0.12} material={material} receiveShadow>
      <planeGeometry args={[90_000, 90_000]} />
    </mesh>
  );
}

/**
 * Worst-case flood water. Each vertex sits on a grid cell centre at the cell's
 * water depth (from the API grid, metres = byte x scale). `rise` animates from
 * 0 to 1 when the scenario is switched on.
 */
export function Flood({ grid, visible, color }: { grid: Grid; visible: boolean; color: string }) {
  const mesh = useRef<THREE.Mesh>(null);
  const rise = useRef(0);
  const world = useWorld();
  const { geometry, material } = useMemo(() => {
    const [x0, z0, x1, z1] = worldExtent(grid);
    const cw = (x1 - x0) / grid.width;
    const ch = (z1 - z0) / grid.height;
    const g = new THREE.PlaneGeometry(cw * (grid.width - 1), ch * (grid.height - 1), grid.width - 1, grid.height - 1);
    g.rotateX(-Math.PI / 2);
    g.translate((x0 + x1) / 2, 0, (z0 + z1) / 2);
    const pos = g.attributes.position as THREE.BufferAttribute;
    const depth = new Float32Array(pos.count);
    const scale = grid.encoding.scale ?? 1;
    // Rows of PlaneGeometry run from -Z (north) to +Z, like the grid rows.
    // Dry cells take the depth of their wettest neighbour so the surface stays level at the edge.
    for (let r = 0; r < grid.height; r++) {
      for (let c = 0; c < grid.width; c++) {
        const i = r * grid.width + c;
        let d = grid.values[i];
        if (d === 0) {
          for (const [dr, dc] of [[-1, 0], [1, 0], [0, -1], [0, 1]]) {
            const rr = r + dr, cc = c + dc;
            if (rr >= 0 && rr < grid.height && cc >= 0 && cc < grid.width) d = Math.max(d, grid.values[rr * grid.width + cc]);
          }
        }
        // The surface stands on the base world's ground (0 on the flat generated city).
        pos.setY(i, world.surfaceY(pos.getX(i), pos.getZ(i)) + 0.25);
        depth[i] = d * scale;
      }
    }
    g.setAttribute("aDepth", new THREE.BufferAttribute(depth, 1));
    const m = createWaterMaterial({
      color,
      mask: byteTexture(grid),
      extent: [x0, z0, x1, z1],
      threshold: 0.002,
      opacity: 1,
      waveScale: 0.6,
      depthStep: scale,
      rising: true,
    });
    return { geometry: g, material: m };
  }, [grid, color, world]);

  useFrame((_, dt) => {
    const target = visible ? 1 : 0;
    rise.current += (target - rise.current) * Math.min(1, dt * 0.9);
    if (mesh.current) {
      mesh.current.visible = rise.current > 0.01;
      material.userData.uniforms.uRise.value = rise.current;
    }
  });

  return <mesh ref={mesh} geometry={geometry} material={material} visible={false} renderOrder={2} />;
}

/** A pulsing tinted overlay on the ground where a hazard grid share is above 0 (wildfire). */
export function HazardOverlay({ grid, visible, color }: { grid: Grid; visible: boolean; color: string }) {
  const fade = useRef(0);
  const { terrain } = useWorld();
  const material = useMemo(() => {
    const [x0, z0, x1, z1] = worldExtent(grid);
    return new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      // On a base world with terrain the flat overlay would sit under the ground, so it draws on top.
      depthTest: !terrain,
      uniforms: {
        uMask: { value: byteTexture(grid) },
        uExtent: { value: new THREE.Vector4(x0, z0, x1, z1) },
        uColor: { value: new THREE.Color(color) },
        uTime: { value: 0 },
        uFade: { value: 0 },
      },
      vertexShader: `
        varying vec3 vWorld;
        void main() {
          vec4 w = modelMatrix * vec4(position, 1.0);
          vWorld = w.xyz;
          gl_Position = projectionMatrix * viewMatrix * w;
        }`,
      fragmentShader: `
        uniform sampler2D uMask; uniform vec4 uExtent; uniform vec3 uColor; uniform float uTime; uniform float uFade;
        varying vec3 vWorld;
        void main() {
          vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
          if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
          float m = texture2D(uMask, uv).r;
          if (m < 0.02) discard;
          float pulse = 0.75 + 0.25 * sin(uTime * 2.2 + vWorld.x * 0.01 + vWorld.z * 0.013);
          gl_FragColor = vec4(uColor * (1.4 + pulse), m * 0.55 * pulse * uFade);
        }`,
    });
  }, [grid, color, terrain]);
  useFrame((state, dt) => {
    fade.current += ((visible ? 1 : 0) - fade.current) * Math.min(1, dt * 2);
    material.uniforms.uTime.value = state.clock.elapsedTime;
    material.uniforms.uFade.value = fade.current;
  });
  return (
    <mesh rotation-x={-Math.PI / 2} position-y={0.4} material={material} renderOrder={3}>
      <planeGeometry args={[40_000, 40_000]} />
    </mesh>
  );
}
