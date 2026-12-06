import { useFrame, useThree } from "@react-three/fiber";
import { TilesRendererContext } from "3d-tiles-renderer/r3f";
import { useContext, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { CityMeta, FeatureCollection, Grid } from "../api";
import { PhotorealWorld } from "../world/PhotorealWorld";
import type { TimeOfDay } from "./Atmosphere";
import type { Credit } from "./GoogleTiles";
import { createE1Uniforms, DISTRICT_MARK, drapeE1, E1_GLSL, type DistrictMark, type E1Uniforms } from "./e1";
import { decodeElevation, flatPosition, tilesFrame, tilesPosition, waterLevel } from "./terrain";

// The E1 drawing on the real city. The photoreal world carries real terrain, so the river flood
// stands at ground elevation plus depth (both from the city grids of the API), and the coastal
// zone, the wildfire zone and the plan areas are laid over the tiles themselves in the E1 look
// ("area and edge", twin/e1/manifest.json on twin-design). `E1World` is a base world like
// PhotorealWorld with that drawing on it; the pieces below it work in any R3F scene.

/** Options read once from the URL, so recordings and screenshots are reproducible. */
export interface RealCityOptions {
  /** ?e1=1 draws the worst cases and the plan in the E1 look on the photoreal world. */
  e1: boolean;
  /** ?terrain=relief shows the elevation grid as a plain relief in place of the tiles (needs no token). */
  relief: boolean;
  /** ?river=drape draws the river flood only as colour on the ground, without the water surface. */
  riverSurface: boolean;
  /** ?shift=<m> moves the tiles and everything placed on them up or down (datum of the tiles). */
  shift: number;
  /** ?exag=<factor> stretches heights in the relief view, to check the water against the ground. */
  exaggeration: number;
  /** ?districts=none|edge|faint: how receiving districts show in the plan. Default: edge only. */
  districts: DistrictMark;
}

export function realCityOptions(query = new URLSearchParams(window.location.search)): RealCityOptions {
  const num = (key: string, fallback: number) => {
    const v = Number(query.get(key));
    return query.has(key) && Number.isFinite(v) ? v : fallback;
  };
  return {
    e1: query.get("e1") === "1",
    relief: query.get("terrain") === "relief",
    riverSurface: query.get("river") !== "drape",
    shift: num("shift", 0),
    exaggeration: Math.max(1, num("exag", 1)),
    districts: (["none", "edge", "faint"] as const).find((d) => d === query.get("districts")) ?? "edge",
  };
}

// Animation time comes from the timestamp of requestAnimationFrame. A frame-by-frame recorder
// slows that clock down, so the flood rises at film speed however long a frame takes to render.
let rafTime = 0;
let rafRunning = false;
function rafNow(): number {
  if (!rafRunning) {
    rafRunning = true;
    const tick = (t: number) => {
      rafTime = t;
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  return rafTime;
}

export interface RealCityState {
  river: boolean;
  coast: boolean;
  fire: boolean;
  plan: boolean;
}

/** The four grids of the API that the E1 drawing on terrain reads. */
export interface E1Grids {
  elevation: Grid;
  river: Grid;
  coast: Grid;
  fire: Grid;
}

/** Uniforms of the E1 drawing for this city; fades follow `state`. Call inside the Canvas. */
export function useE1(meta: CityMeta, grids: E1Grids, freed: FeatureCollection | undefined, districts: FeatureCollection | undefined, state: RealCityState, mark: DistrictMark = "edge"): E1Uniforms {
  const { river, coast, fire } = grids;
  const uniforms = useMemo(
    () => createE1Uniforms({ meta, river, coast, fire, freed, districts }),
    [meta, river, coast, fire, freed, districts],
  );
  const last = useRef(0);
  const pixelRatio = useThree((s) => s.gl.getPixelRatio());
  useEffect(() => {
    uniforms.uE1Px.value = pixelRatio;
    uniforms.uE1District.value = DISTRICT_MARK[mark];
  }, [uniforms, pixelRatio, mark]);
  useFrame(() => {
    const now = rafNow();
    const dt = last.current ? Math.min(0.1, (now - last.current) / 1000) : 0;
    last.current = now;
    const on = uniforms.uE1On.value;
    const step = dt / 0.6; // areas fade in over 0.6 s
    const ease = (v: number, target: boolean) => THREE.MathUtils.clamp(v + (target ? step : -step), 0, 1);
    on.set(ease(on.x, state.river), ease(on.y, state.coast), ease(on.z, state.fire), ease(on.w, state.plan));
  });
  return uniforms;
}

type Surface = "tiles" | "flat";

function cellPlacer(meta: CityMeta, grid: Grid, surface: Surface, shift: number) {
  const [x0, y0, x1, y1] = grid.extent;
  const cw = (x1 - x0) / grid.width, ch = (y1 - y0) / grid.height;
  const frame = tilesFrame(meta);
  // Position of the centre of cell (row, column) at a height above sea level.
  return (r: number, col: number, msl: number) => {
    const x = x0 + (col + 0.5) * cw, y = y1 - (r + 0.5) * ch;
    return surface === "tiles" ? tilesPosition(meta, frame, x, y, msl, shift) : flatPosition(x, y, msl);
  };
}

/** Grid mesh over the cells where `height` is known; `extra` adds one float per vertex. */
function gridGeometry(grid: Grid, place: (r: number, c: number, msl: number) => [number, number, number], height: Float32Array, extra?: { name: string; value: (i: number, r: number, c: number) => number }) {
  const { width, height: rows } = grid;
  const index = new Int32Array(width * rows).fill(-1);
  const positions: number[] = [];
  const extras: number[] = [];
  for (let r = 0; r < rows; r++) {
    for (let col = 0; col < width; col++) {
      const i = r * width + col;
      if (Number.isNaN(height[i])) continue;
      index[i] = positions.length / 3;
      positions.push(...place(r, col, height[i]));
      if (extra) extras.push(extra.value(i, r, col));
    }
  }
  const faces: number[] = [];
  for (let r = 0; r + 1 < rows; r++) {
    for (let col = 0; col + 1 < width; col++) {
      const a = index[r * width + col], b = index[r * width + col + 1];
      const d = index[(r + 1) * width + col], e = index[(r + 1) * width + col + 1];
      if (a < 0 || b < 0 || d < 0 || e < 0) continue;
      // Rows run south (+Z) and columns east (+X): this winding faces up.
      faces.push(a, d, b, b, d, e);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  if (extra) g.setAttribute(extra.name, new THREE.Float32BufferAttribute(extras, 1));
  g.setIndex(faces);
  g.computeVertexNormals();
  return g;
}

/**
 * River flood on real terrain: a calm surface at ground elevation plus water depth, both from the
 * city grids (elevation and flood_river, 50 m cells). It rises from the ground when switched on.
 * The surface carries the E1 drawing, so depth classes and the zone edge match the ground below.
 */
export function TerrainFlood({ meta, depth, elevation, uniforms, visible, surface, shift = 0 }: { meta: CityMeta; depth: Grid; elevation: Grid; uniforms: E1Uniforms; visible: boolean; surface: Surface; shift?: number }) {
  const mesh = useRef<THREE.Mesh>(null);
  const rise = useRef(0);
  const last = useRef(0);
  const { geometry, material } = useMemo(() => {
    const water = waterLevel(depth, decodeElevation(elevation));
    const place = cellPlacer(meta, depth, surface, shift);
    const geometry = gridGeometry(depth, place, water.level, {
      name: "aGround",
      // Scene height of the ground under the vertex; rim cells outside the boundary start at the level.
      value: (i, r, col) => place(r, col, Number.isNaN(water.ground[i]) ? water.level[i] : Math.min(water.ground[i], water.level[i]))[1],
    });
    const material = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      fog: true,
      uniforms: { ...THREE.UniformsLib.fog, ...uniforms, uRise: { value: 0 } },
      vertexShader: /* glsl */ `
        #include <common>
        #include <fog_pars_vertex>
        attribute float aGround;
        uniform float uRise;
        varying vec3 vE1World;
        void main() {
          vec3 p = position;
          p.y = mix(aGround, position.y, uRise);
          vec4 world = modelMatrix * vec4(p, 1.0);
          vE1World = world.xyz;
          vec4 mvPosition = viewMatrix * world;
          gl_Position = projectionMatrix * mvPosition;
          #include <fog_vertex>
        }`,
      fragmentShader: /* glsl */ `
        #include <common>
        #include <fog_pars_fragment>
        varying vec3 vE1World;
        uniform float uRise;
        ${E1_GLSL}
        void main() {
          float zone = texture2D(uE1River, e1Uv(vE1World.xz, uE1ExtFlood)).g;
          float keep = smoothstep(0.3, 0.36, zone);
          if (keep < 0.01) discard;
          vec4 e1 = e1Draw(vE1World, 1.0);
          gl_FragColor = vec4(e1.rgb, e1.a * keep * smoothstep(0.0, 0.12, uRise));
          #include <tonemapping_fragment>
          #include <colorspace_fragment>
          #include <fog_fragment>
        }`,
    });
    return { geometry, material };
  }, [meta, depth, elevation, uniforms, surface, shift]);
  useEffect(() => () => {
    geometry.dispose();
    material.dispose();
  }, [geometry, material]);

  useFrame(() => {
    const now = rafNow();
    const dt = last.current ? Math.min(0.1, (now - last.current) / 1000) : 0;
    last.current = now;
    // The water takes 4 s to reach its level and 1 s to go.
    rise.current = THREE.MathUtils.clamp(rise.current + (visible ? dt / 4 : -dt), 0, 1);
    const t = rise.current;
    material.uniforms.uRise.value = t * t * (3 - 2 * t);
    if (mesh.current) mesh.current.visible = t > 0.001;
  });

  return <mesh ref={mesh} geometry={geometry} material={material} visible={false} renderOrder={2} frustumCulled={false} />;
}

/**
 * Plain relief of the elevation grid with the E1 drawing on it. It stands in for the photoreal
 * tiles where no token is set, and checks the water surface against the ground it was built on.
 */
export function TerrainRelief({ meta, elevation, uniforms, surface, shift = 0 }: { meta: CityMeta; elevation: Grid; uniforms: E1Uniforms; surface: Surface; shift?: number }) {
  const { geometry, material } = useMemo(() => {
    const geometry = gridGeometry(elevation, cellPlacer(meta, elevation, surface, shift), decodeElevation(elevation));
    const material = drapeE1(new THREE.MeshStandardMaterial({ color: "#e9e6df", roughness: 0.95, metalness: 0 }), uniforms);
    return { geometry, material };
  }, [meta, elevation, uniforms, surface, shift]);
  useEffect(() => () => {
    geometry.dispose();
    material.dispose();
  }, [geometry, material]);
  return <mesh geometry={geometry} material={material} receiveShadow frustumCulled={false} />;
}

/** Inside <TilesRenderer>: lays the E1 drawing over every tile as it loads. */
export function TilesDrape({ uniforms }: { uniforms: E1Uniforms }) {
  const tiles = useContext(TilesRendererContext);
  useEffect(() => {
    if (!tiles) return;
    const patch = (scene: THREE.Object3D) =>
      scene.traverse((o) => {
        const m = (o as THREE.Mesh).material;
        if (m) (Array.isArray(m) ? m : [m]).forEach((mat) => drapeE1(mat, uniforms));
      });
    const onModel = (e: { scene: unknown }) => patch(e.scene as THREE.Object3D);
    tiles.addEventListener("load-model", onModel);
    tiles.forEachLoadedModel((scene) => patch(scene));
    return () => tiles.removeEventListener("load-model", onModel);
  }, [tiles, uniforms]);
  return null;
}

const NOTHING: RealCityState = { river: false, coast: false, fire: false, plan: false };

/**
 * A base world with the E1 drawing on it: the photoreal tiles, or the terrain relief where no
 * token is set. With `e1` false it shows the bare world, so the scene's own overlays draw on it.
 */
export function E1World({ meta, grids, freed, districts, options, e1, relief, state, time, onCredits, onReady }: {
  meta: CityMeta;
  grids: E1Grids;
  freed?: FeatureCollection;
  districts?: FeatureCollection;
  options: RealCityOptions;
  e1: boolean;
  relief: boolean;
  state: RealCityState;
  time: TimeOfDay;
  onCredits: (c: Credit[]) => void;
  onReady?: (ready: boolean) => void;
}) {
  const uniforms = useE1(meta, grids, freed, districts, e1 ? state : NOTHING, options.districts);
  const stretch = relief ? options.exaggeration : 1;
  return (
    <>
      {relief ? (
        <group scale-y={stretch}>
          <TerrainRelief meta={meta} elevation={grids.elevation} uniforms={uniforms} surface="flat" />
        </group>
      ) : (
        <PhotorealWorld meta={meta} time={time} onCredits={onCredits} shift={options.shift} onReady={onReady}>
          <TilesDrape uniforms={uniforms} />
        </PhotorealWorld>
      )}
      {e1 && options.riverSurface ? (
        <group scale-y={stretch}>
          <TerrainFlood meta={meta} depth={grids.river} elevation={grids.elevation} uniforms={uniforms} visible={state.river} surface={relief ? "flat" : "tiles"} shift={relief ? 0 : options.shift} />
        </group>
      ) : null}
    </>
  );
}
