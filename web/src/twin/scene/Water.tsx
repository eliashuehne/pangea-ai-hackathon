import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { Grid } from "../api";
import { MODEL, MODEL_GROUND_GLOW, MODEL_SEA } from "../look";
import { createWaterMaterial } from "../materials";
import { useWorld } from "../world/context";
import { NO_SURROUND, type Surround } from "./surroundings";
import { bridgeEmptyLines, byteTexture, hazeWidth, worldExtent } from "./textures";

/**
 * Sea, port and lagoon: an opaque surface (early-Z friendly) where water cover exceeds half. In the
 * model look the surface continues beyond the land cover grid where the surroundings mark open sea
 * (scene/surroundings.ts). Where the project has no surroundings it hands over to the ground at the edge
 * of the grid (edgeDissolve in materials.ts): the edge cells of the grid running on drew stripes to the
 * horizon beside a harbour, and a surface cut off at the grid ended in a straight line. The other look
 * lets them run on.
 */
export function Sea({ water, shadows = true, surround = NO_SURROUND }: { water: Grid; shadows?: boolean; surround?: Surround[] }) {
  const { mask, material } = useMemo(() => {
    // A line without values between two tiles of the grid is water where both of its neighbours are.
    const tex = byteTexture(water, bridgeEmptyLines(water, Math.min));
    const m = createWaterMaterial({
      color: MODEL ? MODEL_SEA : "#1d4d5c",
      mask: tex,
      extent: worldExtent(water),
      threshold: 0.5,
      opacity: 1,
      transparent: false,
      waveScale: 1,
      outer: MODEL ? surround : undefined,
      glow: MODEL ? MODEL_GROUND_GLOW : 0,
      hazeWidth: MODEL ? hazeWidth(water) : 0,
      // Without surroundings the sea would end in a straight line at the grid: the ground's run-out ends it there.
      edgeDissolve: MODEL && surround.length === 0,
    });
    // The sea lies 12 cm above the ground. From far away the depth buffer cannot tell the two apart and
    // shows stripes or tile-cull blocks of ground colour. Pull the sea slightly toward the camera (while
    // staying behind roads at -2 and overlays at -4); Ground also pushes itself back with positive offset.
    m.polygonOffset = true;
    m.polygonOffsetFactor = -1;
    m.polygonOffsetUnits = -1;
    return { mask: tex, material: m };
  }, [water, surround]);

  useEffect(() => {
    return () => {
      material.dispose();
      mask.dispose();
    };
  }, [material, mask]);

  return (
    <mesh rotation-x={-Math.PI / 2} position-y={0.12} material={material} receiveShadow={shadows}>
      <planeGeometry args={[90_000, 90_000, 32, 32]} />
    </mesh>
  );
}

/**
 * Worst-case flood water. Built lazily on first display and emitted only for
 * wet cells (plus a 1-cell border so flood edges stay level) instead of meshing
 * the entire city grid.
 */
export function Flood({ grid, visible, color }: { grid: Grid; visible: boolean; color: string }) {
  const mesh = useRef<THREE.Mesh>(null);
  const rise = useRef(0);
  const world = useWorld();
  const [activated, setActivated] = useState(visible);

  useEffect(() => {
    if (visible && !activated) setActivated(true);
  }, [visible, activated]);

  const { geometry, material, mask } = useMemo(() => {
    if (!activated) return { geometry: null, material: null, mask: null };
    const [x0, z0, x1, z1] = worldExtent(grid);
    const w = grid.width;
    const h = grid.height;
    const cw = (x1 - x0) / w;
    const ch = (z1 - z0) / h;
    const scale = grid.encoding.scale ?? 1;

    // Dilate wet cells by 1 cell so edge vertices sit at the wet neighbour's level.
    const dilated = new Uint8Array(w * h);
    for (let r = 0; r < h; r++) {
      for (let c = 0; c < w; c++) {
        const i = r * w + c;
        let d = grid.values[i];
        if (d === 0) {
          if (r > 0) d = Math.max(d, grid.values[i - w]);
          if (r + 1 < h) d = Math.max(d, grid.values[i + w]);
          if (c > 0) d = Math.max(d, grid.values[i - 1]);
          if (c + 1 < w) d = Math.max(d, grid.values[i + 1]);
        }
        dilated[i] = d;
      }
    }

    const vertIndex = new Int32Array(w * h).fill(-1);
    const pos: number[] = [];
    const nor: number[] = [];
    const depth: number[] = [];
    const idx: number[] = [];

    const ensureVert = (r: number, c: number) => {
      const cell = r * w + c;
      const existing = vertIndex[cell];
      if (existing >= 0) return existing;
      const x = x0 + (c + 0.5) * cw;
      const z = z0 + (r + 0.5) * ch;
      const y = world.surfaceY(x, z) + 0.25;
      const v = pos.length / 3;
      vertIndex[cell] = v;
      pos.push(x, y, z);
      nor.push(0, 1, 0);
      depth.push(dilated[cell] * scale);
      return v;
    };

    for (let r = 0; r < h - 1; r++) {
      for (let c = 0; c < w - 1; c++) {
        const i = r * w + c;
        if (dilated[i] === 0 && dilated[i + 1] === 0 && dilated[i + w] === 0 && dilated[i + w + 1] === 0) {
          continue;
        }
        const a = ensureVert(r, c);
        const b = ensureVert(r, c + 1);
        const d = ensureVert(r + 1, c);
        const e = ensureVert(r + 1, c + 1);
        idx.push(a, d, b, b, d, e);
      }
    }

    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute("normal", new THREE.Float32BufferAttribute(nor, 3));
    g.setAttribute("aDepth", new THREE.Float32BufferAttribute(depth, 1));
    g.setIndex(idx);
    g.computeBoundingSphere();

    const tex = byteTexture(grid);
    const m = createWaterMaterial({
      color,
      mask: tex,
      extent: [x0, z0, x1, z1],
      threshold: 0.002,
      opacity: 1,
      waveScale: 0.6,
      depthStep: scale,
      rising: true,
    });
    return { geometry: g, material: m, mask: tex };
  }, [activated, grid, color, world]);

  useEffect(() => {
    return () => {
      geometry?.dispose();
      material?.dispose();
      mask?.dispose();
    };
  }, [geometry, material, mask]);

  useFrame((_, dt) => {
    if (!material || !mesh.current) return;
    const target = visible ? 1 : 0;
    rise.current += (target - rise.current) * Math.min(1, dt * 0.9);
    mesh.current.visible = rise.current > 0.01;
    material.userData.uniforms.uRise.value = rise.current;
  });

  if (!activated || !geometry || !material) return null;
  return <mesh ref={mesh} geometry={geometry} material={material} visible={false} renderOrder={2} />;
}

/** A pulsing tinted overlay on the ground where a hazard grid share is above 0 (wildfire). */
export function HazardOverlay({ grid, visible, color }: { grid: Grid; visible: boolean; color: string }) {
  const mesh = useRef<THREE.Mesh>(null);
  const fade = useRef(0);
  const { terrain } = useWorld();
  const [activated, setActivated] = useState(visible);

  useEffect(() => {
    if (visible && !activated) setActivated(true);
  }, [visible, activated]);

  const extent = useMemo(() => worldExtent(grid), [grid]);

  const { material, mask } = useMemo(() => {
    if (!activated) return { material: null, mask: null };
    const [x0, z0, x1, z1] = extent;
    const tex = byteTexture(grid);
    const mat = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      // On a base world with terrain the flat overlay would sit under the ground, so it draws on top.
      depthTest: !terrain,
      uniforms: {
        uMask: { value: tex },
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
    return { material: mat, mask: tex };
  }, [activated, extent, grid, color, terrain]);

  useEffect(() => {
    return () => {
      material?.dispose();
      mask?.dispose();
    };
  }, [material, mask]);

  useFrame((state, dt) => {
    if (!material || !mesh.current) return;
    fade.current += ((visible ? 1 : 0) - fade.current) * Math.min(1, dt * 2);
    const isVisible = fade.current > 0.01;
    mesh.current.visible = isVisible;
    if (!isVisible) return;
    material.uniforms.uTime.value = state.clock.elapsedTime;
    material.uniforms.uFade.value = fade.current;
  });

  if (!activated || !material) return null;
  const [x0, z0, x1, z1] = extent;
  return (
    <mesh
      ref={mesh}
      position={[(x0 + x1) / 2, 0.4, (z0 + z1) / 2]}
      rotation-x={-Math.PI / 2}
      material={material}
      visible={false}
      renderOrder={3}
    >
      <planeGeometry args={[x1 - x0, z1 - z0]} />
    </mesh>
  );
}
