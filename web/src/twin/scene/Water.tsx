import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../api";
import { createWaterMaterial } from "../materials";
import { curvatureDrop } from "../frame";
import { byteTexture, gridSampler, gridValue, worldExtent } from "./textures";

/** Sea, port and lagoon: a flat surface where the land cover water share is above half. */
export function Sea({ water }: { water: Grid }) {
  const material = useMemo(
    () =>
      createWaterMaterial({
        color: "#1d4d5c",
        mask: byteTexture(water),
        extent: worldExtent(water),
        threshold: 0.5,
        opacity: 1,
        waveScale: 1,
      }),
    [water],
  );
  return (
    <mesh rotation-x={-Math.PI / 2} position-y={0.12} material={material} receiveShadow>
      <planeGeometry args={[90_000, 90_000]} />
    </mesh>
  );
}

/** Real terrain under the photoreal tiles: the elevation grid and the anchor of the curved tiles. */
export interface Terrain {
  elevation: Grid;
  anchor: { x: number; z: number };
}

const NEIGHBOURS = [[-1, -1], [-1, 0], [-1, 1], [0, -1], [0, 1], [1, -1], [1, 0], [1, 1]];

/**
 * Worst-case flood water. Each vertex sits on a grid cell centre. Over the generated city the
 * ground is flat at y = 0, so the surface is the cell's water depth (byte x scale). Over the
 * photoreal tiles (`terrain` set) the surface is the cell's elevation plus its water depth, lowered
 * by the curvature of the globe, so the water stands in the real river bed and the depth test
 * against the tiles cuts its shoreline. `rise` animates from 0 to 1 when the scenario is switched
 * on: each vertex moves from just below the ground to its surface.
 */
export function Flood({
  grid,
  visible,
  color,
  terrain,
  permanentWater,
}: {
  grid: Grid;
  visible: boolean;
  color: string;
  terrain?: Terrain;
  /** Land cover water share: cells that are open sea, port or lagoon (share above 0.5) are not drawn. */
  permanentWater?: Grid;
}) {
  const mesh = useRef<THREE.Mesh>(null);
  const rise = useRef(0);
  const { geometry, material } = useMemo(() => {
    const [x0, z0, x1, z1] = worldExtent(grid);
    const cw = (x1 - x0) / grid.width;
    const ch = (z1 - z0) / grid.height;
    const g = new THREE.PlaneGeometry(cw * (grid.width - 1), ch * (grid.height - 1), grid.width - 1, grid.height - 1);
    g.rotateX(-Math.PI / 2);
    g.translate((x0 + x1) / 2, 0, (z0 + z1) / 2);
    const pos = g.attributes.position as THREE.BufferAttribute;
    const floor = new Float32Array(pos.count);
    const scale = grid.encoding.scale ?? 1;
    const { width: w, height: h } = grid;
    let values = grid.values;
    if (permanentWater) {
      const share = gridSampler(permanentWater);
      values = values.map((v, i) => (v > 0 && share(pos.getX(i), pos.getZ(i)) > 0.5 ? 0 : v));
    }
    // Ground height of each vertex: 0 over the generated city, the elevation grid over the tiles.
    const ground = new Float32Array(pos.count);
    if (terrain) {
      const e = terrain.elevation;
      const sameCells = e.width === w && e.height === h && e.extent.every((v, k) => Math.abs(v - grid.extent[k]) < 1);
      const sample = gridSampler(e, 0);
      for (let i = 0; i < pos.count; i++) ground[i] = sameCells ? gridValue(e, e.values[i]) : sample(pos.getX(i), pos.getZ(i));
    }
    // Wet cells: ground plus depth. Rows of PlaneGeometry run from -Z (north) to +Z, like the grid rows.
    const surface = new Float32Array(pos.count).fill(NaN);
    for (let i = 0; i < pos.count; i++) if (values[i] > 0) surface[i] = ground[i] + values[i] * scale;
    // Dry cells take the surface of their highest wet neighbour so the water stays level at the edge
    // (the mask discards the dry part).
    for (let r = 0; r < h; r++) {
      for (let c = 0; c < w; c++) {
        const i = r * w + c;
        if (values[i] > 0) continue;
        let best = NaN;
        for (const [dr, dc] of NEIGHBOURS) {
          const rr = r + dr, cc = c + dc;
          if (rr < 0 || rr >= h || cc < 0 || cc >= w) continue;
          const s = surface[rr * w + cc];
          if (values[rr * w + cc] > 0 && !(s <= best)) best = s;
        }
        surface[i] = Number.isNaN(best) ? ground[i] : best;
      }
    }
    for (let i = 0; i < pos.count; i++) {
      const drop = terrain ? curvatureDrop(pos.getX(i) - terrain.anchor.x, pos.getZ(i) - terrain.anchor.z) : 0;
      const wet = values[i] > 0;
      pos.setY(i, (terrain ? 0.15 : 0.25) + surface[i] - drop);
      floor[i] = (wet ? ground[i] : surface[i]) - (terrain ? 1.5 : 0) - drop;
    }
    g.setAttribute("aFloor", new THREE.BufferAttribute(floor, 1));
    g.computeVertexNormals();
    const m = createWaterMaterial({
      color,
      mask: byteTexture({ ...grid, values }),
      extent: [x0, z0, x1, z1],
      threshold: 0.002,
      opacity: 1,
      waveScale: 0.6,
      depthStep: scale,
      rise: true,
    });
    return { geometry: g, material: m };
  }, [grid, color, terrain, permanentWater]);

  useFrame((_, dt) => {
    const target = visible ? 1 : 0;
    rise.current += (target - rise.current) * Math.min(1, dt * 0.9);
    if (mesh.current) mesh.current.visible = rise.current > 0.01;
    material.userData.uniforms.uRise.value = rise.current;
  });

  return <mesh ref={mesh} geometry={geometry} material={material} visible={false} renderOrder={2} frustumCulled={false} />;
}

/** A pulsing tinted overlay on the ground where a hazard grid share is above 0 (wildfire). */
export function HazardOverlay({ grid, visible, color }: { grid: Grid; visible: boolean; color: string }) {
  const fade = useRef(0);
  const material = useMemo(() => {
    const [x0, z0, x1, z1] = worldExtent(grid);
    return new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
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
  }, [grid, color]);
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
