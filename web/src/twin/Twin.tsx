import { MapControls } from "@react-three/drei";
import { ArrowLeft, Database, Loader2, MapPin } from "lucide-react";
import { Link } from "react-router";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { cn } from "@/lib/utils";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, HueSaturation, N8AO, SMAA, TiltShift2, ToneMapping, Vignette } from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { MapControls as MapControlsImpl } from "three-stdlib";
import {
  getCityMeta,
  getGrids,
  getLayer,
  getNumbers,
  getOrtho,
  getTrees,
  orthoUrl,
  type CityOrtho,
  type CityMeta,
  type CityTrees,
  type FeatureCollection,
  type Grid,
  type NumberEntry,
} from "./api";
import { curvatureDrop, lonLatToWorld } from "./frame";
import { LOOK_ID, MODEL, MODEL_HAZARD } from "./look";
import type { MeshArrays, Polylines, WorkerRequest, WorkerResponse } from "./geometry.worker";
import type { RoadClass } from "./api";
import { Agents } from "./scene/Agents";
import { Atmosphere, type TimeOfDay } from "./scene/Atmosphere";
import { GoogleCredits, ionToken, type Credit } from "./scene/GoogleTiles";
import { WorldContext } from "./world/context";
import { GeneratedWorld } from "./world/GeneratedWorld";
import { PhotorealWorld } from "./world/PhotorealWorld";
import { elevationSampler, FLAT_WORLD, type World, type WorldKind } from "./world/types";
import type { Photo } from "./scene/Ground";
import { freedLandShapes, Proposal } from "./scene/Proposal";
import { realCityOptions, TerrainFlood, TerrainRelief, TilesDrape, TilesReady, useE1, type RealCityOptions, type RealCityState } from "./scene/RealCity";
import { tilesFrame } from "./scene/terrain";
import { Flood, HazardOverlay } from "./scene/Water";

import { ViewerSettings } from "./ViewerSettings";
import { readViewPreferences, saveViewPreferences, type ViewPreferences } from "./viewPreferences";

type HazardKey = "flood_river" | "flood_coast" | "wildfire";

const HAZARDS: { key: HazardKey; label: string; detail: string; numbers: string[] }[] = [
  {
    key: "flood_river",
    label: "River flood",
    detail: "1-in-500-year, water depth from the flood_river grid",
    numbers: ["today.flood_river.residents_in_zone", "plan.flood_river.residents_in_zone"],
  },
  {
    key: "flood_coast",
    label: "Coastal flood",
    detail: "Sea level of 2100 plus the 1-in-1000-year storm tide",
    numbers: ["today.flood_coast.residents_in_zone", "plan.flood_coast.residents_in_zone", "limits.flood_coast.level_m"],
  },
  {
    key: "wildfire",
    label: "Wildfire zone",
    detail: "wildfire:in_zone share of each 20 m cell",
    numbers: ["today.wildfire.residents_in_zone", "plan.wildfire.residents_in_zone"],
  },
];

interface Place {
  name: string;
  lon: number;
  lat: number;
  dist: number;
  height: number;
}

// Named viewpoints per project; any project gets "Whole city" from its extent.
const PLACES_BY_PROJECT: Record<string, Place[]> = {}
PLACES_BY_PROJECT.valencia = [
  { name: "Old town", lon: -0.3763, lat: 39.4699, dist: 520, height: 300 },
  { name: "Street level", lon: -0.3764, lat: 39.4697, dist: 45, height: 9 },
  { name: "Turia garden", lon: -0.3556, lat: 39.4598, dist: 900, height: 420 },
  { name: "City of Arts and Sciences", lon: -0.3527, lat: 39.4545, dist: 650, height: 260 },
  { name: "Port and beach", lon: -0.3265, lat: 39.4655, dist: 1400, height: 700 },
];

function placesFor(meta: CityMeta): Place[] {
  const o = meta.frame.origin;
  const [x0, y0, x1, y1] = meta.extent;
  const size = Math.max(x1 - x0, y1 - y0);
  const centre = {
    lon: o.lon + (x0 + x1) / 2 / o.m_per_deg_lon,
    lat: o.lat + (y0 + y1) / 2 / o.m_per_deg_lat,
  };
  const whole: Place = { name: "Whole city", ...centre, dist: size * 0.45, height: size * 0.45 };
  const named = PLACES_BY_PROJECT[meta.project];
  return named ? [...named, whole] : [{ ...whole, name: "City centre", dist: 700, height: 400 }, whole];
}

interface Meshes {
  buildings?: { tiles: MeshArrays[]; count: number };
  roads?: { meshes: MeshArrays[]; drivable: Polylines; walkable: Polylines; classes: RoadClass[] };
}

function useCityMeshes(project: string) {
  const [meshes, setMeshes] = useState<Meshes>({});
  const [error, setError] = useState<string>();
  useEffect(() => {
    const workers: Worker[] = [];
    const run = (req: WorkerRequest) => {
      const worker = new Worker(new URL("./geometry.worker.ts", import.meta.url), { type: "module" });
      workers.push(worker);
      worker.onmessage = (e: MessageEvent<WorkerResponse>) => {
        const msg = e.data;
        if (msg.kind === "error") setError(msg.message);
        else if (msg.kind === "buildings") setMeshes((m) => ({ ...m, buildings: { tiles: msg.tiles, count: msg.count } }));
        else setMeshes((m) => ({ ...m, roads: msg }));
        worker.terminate();
      };
      worker.postMessage(req);
    };
    const base = `/api/v1/projects/${project}/city`;
    run({ kind: "buildings", url: `${base}/buildings`, tileSize: 1200, look: LOOK_ID });
    run({ kind: "roads", url: `${base}/roads`, look: LOOK_ID });
    return () => workers.forEach((w) => w.terminate());
  }, [project]);
  return { meshes, error };
}

interface Data {
  meta?: CityMeta;
  grids?: Partial<Record<string, Grid>>;
  trees?: CityTrees;
  numbers?: NumberEntry[];
  districts?: FeatureCollection;
  freed?: FeatureCollection;
  ortho?: CityOrtho;
}

function useCityData(project: string) {
  const [data, setData] = useState<Data>({});
  const [error, setError] = useState<string>();
  const [metaFailed, setMetaFailed] = useState(false);
  useEffect(() => {
    const ctl = new AbortController();
    const put = <K extends keyof Data>(key: K) => (value: Data[K]) => setData((d) => ({ ...d, [key]: value }));
    const fail = (e: unknown) => {
      if (!ctl.signal.aborted) setError(e instanceof Error ? e.message : String(e));
    };
    getCityMeta(project, ctl.signal).then(put("meta"), (error: unknown) => {
      if (ctl.signal.aborted) return;
      setMetaFailed(true);
      fail(error);
    });
    getGrids(project, ctl.signal).then(put("grids"), fail);
    getTrees(project, ctl.signal).then(put("trees"), fail);
    getNumbers(project, ctl.signal).then(put("numbers"), fail);
    getLayer(project, "plan.districts", ctl.signal).then(put("districts"), () => undefined);
    getLayer(project, "plan.freed_land", ctl.signal).then(put("freed"), () => undefined);
    getOrtho(project, ctl.signal).then(put("ortho"), () => undefined);
    return () => ctl.abort();
  }, [project]);
  return { data, error, metaFailed };
}

/** Loads the project's aerial photos from the API as textures, coarsest first. */
function usePhotos(project: string, meta?: CityMeta, ortho?: CityOrtho, wanted = false): Photo[] {
  const [photos, setPhotos] = useState<Photo[]>([]);
  useEffect(() => {
    if (!meta || !ortho || !wanted || photos.length) return;
    let live = true;
    const loader = new THREE.TextureLoader();
    Promise.all(
      ortho.images.map(async (im) => {
        const texture = await loader.loadAsync(orthoUrl(project, im.file));
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.anisotropy = 8;
        texture.wrapS = texture.wrapT = THREE.ClampToEdgeWrapping;
        const [w, s, e, n] = im.bounds_lonlat;
        const [x0, zN] = lonLatToWorld(meta, w, n);
        const [x1, zS] = lonLatToWorld(meta, e, s);
        return { texture, extent: [x0, zN, x1, zS] as Photo["extent"] };
      }),
    ).then((list) => live && setPhotos(list), () => undefined);
    return () => {
      live = false;
    };
  }, [project, meta, ortho, wanted, photos.length]);
  return photos;
}

interface Flight {
  from: { pos: THREE.Vector3; target: THREE.Vector3 };
  to: { pos: THREE.Vector3; target: THREE.Vector3 };
  t: number;
}

/** Camera rig: map controls plus smooth flights between places; exposes the look-at point. */
function CameraRig({ goal, target, start }: { goal: { pos: THREE.Vector3; target: THREE.Vector3; id: number } | null; target: React.RefObject<THREE.Vector3>; start: THREE.Vector3 }) {
  const controls = useRef<MapControlsImpl>(null);
  const flight = useRef<Flight | null>(null);
  const { camera } = useThree();

  useEffect(() => {
    if (!goal || !controls.current) return;
    flight.current = {
      from: { pos: camera.position.clone(), target: controls.current.target.clone() },
      to: { pos: goal.pos.clone(), target: goal.target.clone() },
      t: 0,
    };
  }, [goal, camera]);

  useFrame((_, dt) => {
    const c = controls.current;
    if (!c) return;
    const f = flight.current;
    if (f) {
      f.t = Math.min(1, f.t + dt / 3.2);
      const e = f.t < 0.5 ? 4 * f.t ** 3 : 1 - (-2 * f.t + 2) ** 3 / 2;
      // Arc upward mid-flight so long hops read as a flyover.
      const lift = Math.sin(Math.PI * e) * Math.min(f.from.target.distanceTo(f.to.target) * 0.25, 2500);
      camera.position.lerpVectors(f.from.pos, f.to.pos, e).add(new THREE.Vector3(0, lift, 0));
      c.target.lerpVectors(f.from.target, f.to.target, e);
      if (f.t >= 1) flight.current = null;
    }
    c.update();
    target.current?.copy(c.target);
    // Keep depth precision where the camera looks: push the near plane out as it rises.
    const near = THREE.MathUtils.clamp(camera.position.distanceTo(c.target) / 250, 1, 80);
    if (Math.abs(camera.near - near) > near * 0.1) {
      camera.near = near;
      camera.updateProjectionMatrix();
    }
  });

  return (
    <MapControls
      ref={controls}
      makeDefault
      target={start}
      enableDamping
      dampingFactor={0.08}
      maxPolarAngle={1.48}
      minDistance={15}
      maxDistance={30000}
      screenSpacePanning={false}
    />
  );
}

/**
 * Post-processing of the model look: bluish contact shade, no film tone curve, no vignette, and frame
 * edges that blur more the flatter the camera looks (values of design-study/world/src/looks.js, post).
 */
function ModelEffects({ time, tilt }: { time: TimeOfDay; tilt: boolean }) {
  const across = useRef<React.ComponentRef<typeof TiltShift2>>(null);
  const down = useRef<React.ComponentRef<typeof TiltShift2>>(null);
  useFrame((state) => {
    const controls = state.controls as unknown as { getPolarAngle?: () => number } | null;
    if (!controls?.getPolarAngle) return;
    const pitch = (controls.getPolarAngle() * 180) / Math.PI;
    const blur = tilt ? 0.025 + 0.085 * THREE.MathUtils.smoothstep(pitch, 45, 72) : 0;
    if (across.current) across.current.blur = blur;
    if (down.current) down.current.blur = blur;
  });
  return (
    <EffectComposer multisampling={0} enableNormalPass={false}>
      <N8AO halfRes aoRadius={8} distanceFalloff={0.6} intensity={1.5} color="#566283" quality="medium" />
      <Bloom mipmapBlur intensity={time === "night" ? 0.8 : 0} luminanceThreshold={time === "night" ? 0.55 : 2} luminanceSmoothing={0.2} />
      <TiltShift2 ref={across} blur={0.025} taper={0.5} start={[0, 0.5]} end={[1, 0.5]} samples={12} direction={[1, 0]} />
      <TiltShift2 ref={down} blur={0.025} taper={0.5} start={[0, 0.5]} end={[1, 0.5]} samples={12} direction={[0, 1]} />
      <HueSaturation saturation={0.14} />
      <SMAA />
    </EffectComposer>
  );
}

interface MapViewState {
  longitude: number;
  latitude: number;
  zoom: number;
  pitch: number;
  bearing: number;
}

/**
 * Camera that follows a map view sent by a parent page (?follow=1): the deck.gl twin keeps its layers
 * and its flight in a transparent canvas above this scene and posts {type: "twin-view", view} on every
 * change. The camera reproduces deck.gl's MapView: field of view 2 atan(1/3), camera 1.5 viewport
 * heights from the point in the screen centre. The scene is stretched by under one percent, so that a
 * degree of longitude and latitude covers the same distance as in the Web Mercator map above it.
 */
function FollowRig({ meta, target, report }: { meta: CityMeta; target: React.RefObject<THREE.Vector3>; report: boolean }) {
  const view = useRef<MapViewState | null>(null);
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      if (e.data && e.data.type === "twin-view" && e.data.view) view.current = e.data.view as MapViewState;
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);
  useFrame((state) => {
    const v = view.current;
    if (!v) return;
    const cam = state.camera as THREE.PerspectiveCamera;
    const o = meta.frame.origin;
    const lat = (v.latitude * Math.PI) / 180;
    const SPHERE_M_PER_DEG = 111319.49;
    const sx = (SPHERE_M_PER_DEG * Math.cos(lat)) / o.m_per_deg_lon;
    const sz = SPHERE_M_PER_DEG / o.m_per_deg_lat;
    state.scene.scale.set(sx, 1, sz);
    const [lx, lz] = lonLatToWorld(meta, v.longitude, v.latitude);
    target.current?.set(lx, 0, lz);
    const x = lx * sx;
    const z = lz * sz;
    const metresPerPixel = (40075016.686 * Math.cos(lat)) / (512 * 2 ** v.zoom);
    const d = 1.5 * state.size.height * metresPerPixel;
    const pitch = (Math.max(0, Math.min(89, v.pitch)) * Math.PI) / 180;
    const bearing = (v.bearing * Math.PI) / 180;
    cam.position.set(x - d * Math.sin(pitch) * Math.sin(bearing), d * Math.cos(pitch), z + d * Math.sin(pitch) * Math.cos(bearing));
    // Looking straight down, "up" on screen is the compass direction of the view.
    if (pitch < 0.02) cam.up.set(Math.sin(bearing), 0, -Math.cos(bearing));
    else cam.up.set(0, 1, 0);
    cam.lookAt(x, 0, z);
    cam.fov = (2 * Math.atan(1 / 3) * 180) / Math.PI;
    cam.near = THREE.MathUtils.clamp(d / 250, 1, 80);
    cam.far = Math.max(120000, d * 40);
    cam.updateProjectionMatrix();
    // ?clock=1: tell the parent which view this frame shows and what time this page has, so that a
    // recording can be checked for a lag between the two pages and for a clock that runs apart.
    if (report && window.parent !== window) {
      window.parent.postMessage({ type: "twin-under-frame", view: v, now: performance.now(), elapsed: state.clock.elapsedTime }, "*");
    }
  });
  return null;
}

function placeGoal(meta: CityMeta, p: Place, id: number) {
  const [x, z] = lonLatToWorld(meta, p.lon, p.lat);
  const target = new THREE.Vector3(x, 0, z);
  const pos = new THREE.Vector3(x - p.dist * 0.55, p.height, z + p.dist * 0.85);
  return { pos, target, id };
}

/**
 * The real city inside the Canvas: photoreal tiles (or a relief without a token) with the worst
 * cases and the plan on real terrain in the E1 look. The river flood is a water surface at ground
 * elevation plus depth; the coast, the wildfire zone and the plan are drawn over the tiles, and the
 * freed land is pressed flat. `active` false keeps everything hidden and the tiles idle.
 */
function RealCity({ meta, grids, freed, districts, options, time, active, state, onCredits, onReady }: {
  meta: CityMeta;
  grids: Record<string, Grid>;
  freed?: FeatureCollection;
  districts?: FeatureCollection;
  options: RealCityOptions;
  time: TimeOfDay;
  active: boolean;
  state: RealCityState;
  onCredits: (c: Credit[]) => void;
  onReady: (ready: boolean) => void;
}) {
  const shown: RealCityState = active ? state : { river: false, coast: false, fire: false, plan: false };
  const uniforms = useE1(meta, grids, freed, districts, shown, options.districts);
  const surface = options.relief ? "flat" : "tiles";
  const flattenShapes = useMemo(() => {
    if (!freed) return null;
    const { x, z } = tilesFrame(meta);
    return freedLandShapes(meta, freed, grids.elevation, { x, z }, options.shift);
  }, [meta, freed, grids.elevation, options.shift]);
  return (
    <>
      {options.relief ? null : (
        <PhotorealWorld meta={meta} time={time} visible={active} onCredits={onCredits} shift={options.shift} flatten={shown.plan ? flattenShapes : null}>
          <TilesDrape uniforms={uniforms} />
          <TilesReady onReady={onReady} />
        </PhotorealWorld>
      )}
      <group scale-y={options.relief ? options.exaggeration : 1} visible={active}>
        {options.relief ? <TerrainRelief meta={meta} elevation={grids.elevation} uniforms={uniforms} surface={surface} /> : null}
        {options.riverSurface ? (
          <TerrainFlood meta={meta} depth={grids.flood_river} elevation={grids.elevation} uniforms={uniforms} visible={shown.river} surface={surface} shift={options.relief ? 0 : options.shift} />
        ) : null}
      </group>
    </>
  );
}

function formatValue(n: NumberEntry) {
  if (typeof n.value === "number") return `${n.value.toLocaleString("en-US")} ${n.unit}`;
  return `${n.value ?? "?"} ${n.unit}`;
}

/** The 3D twin of one project. Loads every layer, number and receipt from the API. */
export function Twin({ project, name }: { project: string; name: string }) {
  const { data, error: dataError, metaFailed } = useCityData(project);
  const { meshes, error: meshError } = useCityMeshes(project);
  // Start state from the URL, so that a recorder or a link can open one view:
  // ?time=day|golden|night  ?world=photoreal|generated  ?scenario=proposal  ?on=flood_river,flood_coast,wildfire
  // ?place=<index>  ?ground=photo  ?ui=0  ?tilt=0  ?follow=1  ?clock=1; for the real city see realCityOptions
  // (?real=0  ?terrain=relief  ?river=drape  ?shift=<m>  ?exag=<factor>  ?districts=none|edge|faint).
  const query = useMemo(() => new URLSearchParams(window.location.search), []);
  const on = useMemo(() => new Set((query.get("on") ?? "").split(",")), [query]);
  const [scenario, setScenario] = useState<"today" | "proposal">(query.get("scenario") === "proposal" ? "proposal" : "today");
  const [hazards, setHazards] = useState<Record<HazardKey, boolean>>({ flood_river: on.has("flood_river"), flood_coast: on.has("flood_coast"), wildfire: on.has("wildfire") });
  const [view, setView] = useState<ViewPreferences>(() => {
    const saved = readViewPreferences(project);
    const t = query.get("time");
    const w = query.get("world");
    return {
      time: t === "day" || t === "golden" || t === "night" ? t : saved.time,
      model: w === "photoreal" || w === "generated" ? w : saved.model,
    };
  });
  const { time } = view;
  const follow = query.get("follow") === "1";
  // In follow mode the parent page can also set the time of day: {type: "twin-time", time}.
  useEffect(() => {
    if (!follow) return;
    const onMessage = (e: MessageEvent) => {
      const t = e.data && e.data.type === "twin-time" ? e.data.time : null;
      if (t === "day" || t === "golden" || t === "night") setView((v) => ({ ...v, time: t }));
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [follow]);
  const showUi = query.get("ui") !== "0" && !follow;
  const [goal, setGoal] = useState<{ pos: THREE.Vector3; target: THREE.Vector3; id: number } | null>(null);
  const [traffic, setTraffic] = useState(true);
  const [groundMode, setGroundMode] = useState<"map" | "photo">(query.get("ground") === "photo" ? "photo" : "map");
  // Base world: one provider behind one interface (web/src/twin/world). Photoreal needs a token.
  const worldKind: WorldKind = ionToken ? view.model : "generated";
  // Real city: the worst cases and the plan stay on the photoreal tiles (scene/RealCity). They need
  // the elevation grid and the hazard grids; without them, or with ?real=0, they switch to the
  // generated city. ?terrain=relief shows the elevation grid as a relief in place of the tiles.
  const real = useMemo(() => realCityOptions(query), [query]);
  const g = data.grids;
  const hasTerrain = !!(g?.elevation && g.flood_river && g.flood_coast && g.wildfire);
  const overlaysOn = scenario === "proposal" || Object.values(hazards).some(Boolean);
  const relief = real.relief && hasTerrain;
  const activeKind: WorldKind = worldKind === "photoreal" && (!overlaysOn || (real.hazardsOnTiles && hasTerrain)) ? "photoreal" : "generated";
  const generated = !relief && activeKind === "generated";
  const showTiles = !generated && !relief;
  // The tiles stay mounted (idle) once shown, so switching back does not stream them again.
  const [tilesMounted, setTilesMounted] = useState(false);
  useEffect(() => {
    if (showTiles) setTilesMounted(true);
  }, [showTiles]);
  const elevation = useMemo(() => elevationSampler(data.grids?.elevation), [data.grids]);
  const world = useMemo<World>(() => {
    if (!showTiles || !elevation || !data.meta) return FLAT_WORLD;
    // The tiles lie on a plane tangent at their anchor, so the ground falls away with the globe.
    const { x, z } = tilesFrame(data.meta);
    return { kind: "photoreal", terrain: true, surfaceY: (px, pz) => elevation(px, pz) - curvatureDrop(px - x, pz - z) };
  }, [showTiles, elevation, data.meta]);
  const [tilesReady, setTilesReady] = useState(false);
  // After a switch to Photoreal the tiles take seconds to stream in, and until then nothing covers
  // the empty scene. The generated city stays drawn until the tiles in view report idle once.
  const [tilesShown, setTilesShown] = useState(false);
  useEffect(() => {
    if (showTiles && tilesReady) setTilesShown(true);
  }, [showTiles, tilesReady]);
  const drawGenerated = generated || (showTiles && !tilesShown);
  const [credits, setCredits] = useState<Credit[]>([]);
  const target = useRef(new THREE.Vector3());
  const photos = usePhotos(project, data.meta, data.ortho, groundMode === "photo");
  const photoGround = !!data.grids?.cover && groundMode === "photo" && photos.length > 0;

  function changeView(next: ViewPreferences) {
    setView(next);
    saveViewPreferences(project, next);
  }

  // Register ids are "<project>.<rest>"; look numbers up by the rest.
  const byId = useMemo(
    () => new Map((data.numbers ?? []).map((n) => [n.id.startsWith(`${project}.`) ? n.id.slice(project.length + 1) : n.id, n])),
    [data.numbers, project],
  );
  const places = useMemo(() => (data.meta ? placesFor(data.meta) : []), [data.meta]);
  const start = useMemo(
    () => (data.meta ? placeGoal(data.meta, places[Math.min(places.length - 1, Math.max(0, Number(query.get("place")) || 0))], 0) : null),
    [data.meta, places, query],
  );
  const error = dataError ?? meshError;

  const loading = [
    ["buildings", meshes.buildings],
    ["roads", meshes.roads],
    ["ground and hazard grids", data.grids],
    ["trees", data.trees],
  ].filter(([, v]) => !v).map(([k]) => k as string);

  const receipts = data.meta ? [...new Set(Object.values(data.meta.parts).flatMap((p) => p.receipt_ids))] : [];

  // <body data-ready="1"> once every part is built, the photoreal tiles in view are loaded and a
  // few frames are drawn. Recorders wait for it.
  const ready = !loading.length && !error && !!start && (!showTiles || tilesReady);
  useEffect(() => {
    if (!ready) return;
    let n = 0;
    let id = 0;
    const tick = () => {
      if (++n >= 20) {
        document.body.dataset.ready = "1";
        if (window.parent !== window) window.parent.postMessage({ type: "twin-under-ready" }, "*");
      } else id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [ready]);

  return (
    <div className="twin text-foreground bg-background fixed inset-0 overflow-hidden">
      {start ? (
        <Canvas
          shadows={{ type: THREE.PCFShadowMap }}
          flat
          dpr={[1, 2]}
          gl={{ antialias: false, powerPreference: "high-performance", logarithmicDepthBuffer: false }}
          camera={{ position: start.pos.toArray(), fov: 42, near: 2, far: 120000 }}
          onCreated={({ camera }) => {
            camera.lookAt(start.target);
            target.current.copy(start.target);
          }}
        >
          <Suspense fallback={null}>
            <Atmosphere time={time} target={target} />
            {follow && data.meta ? <FollowRig meta={data.meta} target={target} report={query.get("clock") === "1"} /> : <CameraRig goal={goal} target={target} start={start.target} />}
            <WorldContext.Provider value={world}>
              {drawGenerated ? (
                <GeneratedWorld
                  grids={data.grids}
                  buildings={meshes.buildings?.tiles}
                  roads={meshes.roads?.meshes}
                  trees={data.trees}
                  photos={photos}
                  photoGround={photoGround}
                  time={time}
                  target={target}
                />
              ) : null}
              {data.meta && data.grids && hasTerrain && (tilesMounted || relief) ? (
                <RealCity
                  meta={data.meta}
                  // hasTerrain checked that elevation and the three hazard grids are there.
                  grids={data.grids as Record<string, Grid>}
                  freed={data.freed}
                  districts={data.districts}
                  options={real}
                  time={time}
                  active={!generated}
                  state={{ river: hazards.flood_river, coast: hazards.flood_coast, fire: hazards.wildfire, plan: scenario === "proposal" }}
                  onCredits={setCredits}
                  onReady={setTilesReady}
                />
              ) : data.meta && tilesMounted ? (
                <PhotorealWorld meta={data.meta} time={time} visible={showTiles} onCredits={setCredits}>
                  <TilesReady onReady={setTilesReady} />
                </PhotorealWorld>
              ) : null}
              {/* Overlays on the generated city; on the real city they are part of RealCity. */}
              {data.grids?.flood_river ? (
                <Flood grid={data.grids.flood_river} visible={hazards.flood_river && generated} color={MODEL ? MODEL_HAZARD.flood_river : "#8a7650"} />
              ) : null}
              {data.grids?.flood_coast ? (
                <Flood grid={data.grids.flood_coast} visible={hazards.flood_coast && generated} color={MODEL ? MODEL_HAZARD.flood_coast : "#2f5560"} />
              ) : null}
              {data.grids?.wildfire ? (
                <HazardOverlay grid={data.grids.wildfire} visible={hazards.wildfire && generated} color={MODEL ? MODEL_HAZARD.wildfire : "#ff5a1f"} />
              ) : null}
              {meshes.roads && traffic && (generated || (showTiles && elevation)) ? (
                <>
                  <Agents kind="cars" roads={meshes.roads.drivable} classes={meshes.roads.classes} target={target} count={2200} />
                  <Agents kind="people" roads={meshes.roads.walkable} classes={meshes.roads.classes} target={target} count={2600} />
                </>
              ) : null}
              {data.meta ? <Proposal meta={data.meta} districts={data.districts} freed={data.freed} visible={scenario === "proposal" && generated} /> : null}
            </WorldContext.Provider>
            {MODEL ? (
              <ModelEffects time={time} tilt={query.get("tilt") !== "0"} />
            ) : (
              <EffectComposer multisampling={0} enableNormalPass={false}>
                <N8AO halfRes aoRadius={8} distanceFalloff={0.6} intensity={2.2} quality="medium" />
                <Bloom mipmapBlur intensity={time === "night" ? 1.1 : 0.35} luminanceThreshold={time === "night" ? 0.6 : 0.95} luminanceSmoothing={0.2} />
                <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
                <SMAA />
                <Vignette eskil={false} offset={0.25} darkness={0.45} />
              </EffectComposer>
            )}
          </Suspense>
        </Canvas>
      ) : null}

      <header className={`pointer-events-none absolute inset-x-4 top-4 flex flex-wrap items-center gap-3 ${showUi ? "" : "hidden"}`}>
        <Card className="pointer-events-auto mr-auto flex-row items-center gap-3 border-border/70 bg-background/75 px-3 py-2 shadow-lg backdrop-blur-md">
          <Button asChild variant="ghost" size="icon-sm" aria-label="All projects">
            <Link to="/">
              <ArrowLeft />
            </Link>
          </Button>
          <div>
            <h1 className="text-base leading-tight font-semibold">
              {name}
            </h1>
            <p className="text-muted-foreground text-xs">
              {data.meta
                ? `${data.meta.parts.buildings.count.toLocaleString("en-US")} buildings, ${data.meta.parts.roads.count.toLocaleString("en-US")} road lines, ${data.meta.parts.trees.count.toLocaleString("en-US")} trees`
                : "Loading the city"}
            </p>
          </div>
        </Card>
        <ToggleGroup type="single" value={scenario} onValueChange={(v) => v && setScenario(v as "today" | "proposal")} aria-label="Scenario" className="pointer-events-auto border-border/70 bg-background/75 rounded-lg border shadow-lg backdrop-blur-md">
          <ToggleGroupItem value="today">Today</ToggleGroupItem>
          <ToggleGroupItem value="proposal">Proposal</ToggleGroupItem>
        </ToggleGroup>
        <Card className="pointer-events-auto flex-row items-center gap-1 border-border/70 bg-background/85 p-1 shadow-lg backdrop-blur-md">
          <ViewerSettings value={view} onChange={changeView} />
          <Button asChild variant="ghost" size="sm">
            <Link to={`/projects/${encodeURIComponent(project)}/data`}>
              <Database /> Data overview
            </Link>
          </Button>
        </Card>
      </header>

      <Card className={cn("absolute top-20 left-4 max-h-[calc(100%-9rem)] w-80 max-md:top-auto max-md:bottom-14 max-md:max-h-[36%] max-md:w-[min(20rem,calc(100%-2rem))] gap-4 overflow-y-auto border-border/70 bg-background/75 px-4 py-4 shadow-lg backdrop-blur-md", !showUi && "hidden")}>
        <section className="grid gap-2">
          <h2 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Worst cases</h2>
          {HAZARDS.map((h) => (
            <div key={h.key} className={cn("rounded-lg border border-transparent p-3 transition-colors", hazards[h.key] ? "border-border bg-accent" : "bg-muted/60")}>
              <div className="flex items-center justify-between gap-2">
                <Label htmlFor={`hz-${h.key}`} className="font-semibold">{h.label}</Label>
                <Switch id={`hz-${h.key}`} aria-label={h.label} disabled={!data.grids?.[h.key]} checked={hazards[h.key]} onCheckedChange={(c) => setHazards((s) => ({ ...s, [h.key]: c }))} />
              </div>
              <p className="text-muted-foreground mt-1 text-xs">{data.grids && !data.grids[h.key] ? "Unavailable for this city" : h.detail}</p>
              {hazards[h.key] ? (
                <dl className="mt-2 grid gap-1 text-xs">
                  {h.numbers
                    .map((id) => byId.get(id))
                    .filter((n): n is NumberEntry => !!n)
                    .filter((n) => scenario === "proposal" || !n.id.includes(".plan."))
                    .map((n) => (
                      <div key={n.id} title={n.text} className="flex items-center justify-between gap-2">
                        <dt className="text-muted-foreground">{n.id.includes(".plan.") ? "Proposal" : n.id.includes(".limits.") ? "Level" : "Today"}</dt>
                        <dd className="flex items-center gap-1.5">
                          {formatValue(n)}
                          <Badge variant="secondary" className="font-mono text-[10px]">{n.call_id}</Badge>
                        </dd>
                      </div>
                    ))}
                </dl>
              ) : null}
            </div>
          ))}
        </section>
        <Separator />
        <section className="grid gap-2">
          <h2 className="text-muted-foreground text-xs font-medium tracking-wider uppercase">Fly to</h2>
          <div className="flex flex-wrap gap-1.5">
            {places.map((p, i) => (
              <Button key={p.name} variant="outline" size="sm" className="h-7 rounded-full" disabled={!data.meta} onClick={() => data.meta && setGoal(placeGoal(data.meta, p, Date.now() + i))}>
                <MapPin /> {p.name}
              </Button>
            ))}
          </div>
        </section>
        <Separator />
        <section className="grid gap-3">
          {data.ortho ? (
            <div className="flex items-center justify-between gap-2">
              <Label htmlFor="opt-photo">Aerial photo ground</Label>
              <Switch id="opt-photo" aria-label="Aerial photo ground" checked={groundMode === "photo"} onCheckedChange={(c) => setGroundMode(c ? "photo" : "map")} />
            </div>
          ) : null}
          <div className="flex items-center justify-between gap-2">
            <Label htmlFor="opt-traffic">Cars and people</Label>
            <Switch id="opt-traffic" aria-label="Cars and people" checked={traffic} onCheckedChange={setTraffic} />
          </div>
        </section>
      </Card>

      {showTiles ? <GoogleCredits credits={credits} /> : null}

      <footer className={`pointer-events-none absolute inset-x-4 bottom-3 flex flex-wrap items-center gap-1 text-[11px] text-white/80 [text-shadow:0_1px_2px_rgb(0_0_0/0.6)] ${showUi ? "" : "hidden"}`}>
        <span>Data: PangeAI toolkit exports, receipts</span>
        {receipts.map((r) => (
          <Badge key={r} variant="outline" className="border-white/15 bg-black/40 font-mono text-[10px] text-white/90">{r}</Badge>
        ))}
        {photoGround && data.ortho ? <span>· Aerial photo: {data.ortho.attribution}</span> : null}
      </footer>

      {metaFailed ? (
        <Card className="absolute inset-x-4 top-1/2 mx-auto max-w-md -translate-y-1/2 gap-4 p-5">
          <div role="alert">
            <h2 className="font-semibold">The 3D city is unavailable</h2>
            <p className="text-muted-foreground mt-1 text-sm">Open the data overview to check the last import or start a new one.</p>
          </div>
          <Button asChild variant="outline" className="self-start">
            <Link to={`/projects/${encodeURIComponent(project)}/data`}>Check project data</Link>
          </Button>
        </Card>
      ) : loading.length || error ? (
        <Card role="status" className="absolute right-4 bottom-10 flex-row items-center gap-2 border-border/70 bg-background/85 px-4 py-2.5 text-sm shadow-lg backdrop-blur-md">
          {error ? (
            <p role="alert" className="text-destructive">Could not load the city: {error}</p>
          ) : (
            <>
              <Loader2 className="size-4 animate-spin" /> Building {loading.join(", ")}…
            </>
          )}
        </Card>
      ) : null}
    </div>
  );
}
