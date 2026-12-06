import { MapControls } from "@react-three/drei";
import { ArrowLeft, ChevronDown, ChevronUp, Compass, Database, HeartPulse, Loader2, MapPin, Move, Rotate3d, RotateCcw, RotateCw } from "lucide-react";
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
import { Bloom, EffectComposer, N8AO, SMAA, ToneMapping, Vignette } from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { MapControls as MapControlsImpl } from "three-stdlib";
import {
  getCityMeta,
  getGrids,
  getNumbers,
  getOrtho,
  getTrees,
  orthoUrl,
  twinDataPath,
  type CityOrtho,
  type CityMeta,
  type CityTrees,
  type Grid,
  type NumberEntry,
} from "./api";
import { exposeTwin, shared, startFromUrl } from "./core/expose";
import { createNumbers } from "./core/numbers";
import { SurfaceMount } from "./core/surface";
import { twin, useTwin } from "./core/store";
import { applyMapView, mapViewOf, view as mapView } from "./core/view";
import { curvatureDrop, lonLatToWorld } from "./frame";
import { LAYERS } from "./layers/registry";
import type { LayerContext } from "./layers/types";
import { LOOK_ID, MODEL } from "./look";
import type { MeshArrays, Polylines, WorkerRequest, WorkerResponse } from "./geometry.worker";
import type { RoadClass } from "./api";
import { Agents } from "./scene/Agents";
import { Atmosphere, type TimeOfDay } from "./scene/Atmosphere";
import { GoogleCredits, ionToken, type Credit } from "./scene/GoogleTiles";
import { ModelEffects } from "./scene/ModelEffects";
import { WorldContext } from "./world/context";
import { GeneratedWorld } from "./world/GeneratedWorld";
import { PhotorealWorld } from "./world/PhotorealWorld";
import { freedLandShapes } from "./scene/freedLand";
import { realCityOptions, TerrainFlood, TerrainRelief, TilesDrape, TilesReady, usePlanShapes, useE1, type RealCityOptions, type RealCityState } from "./scene/RealCity";
import { tilesFrame } from "./scene/terrain";
import { elevationSampler, FLAT_WORLD, type World, type WorldKind } from "./world/types";
import type { Photo } from "./scene/Ground";
import { Network } from "./scene/Network";
import { useSurroundings } from "./scene/surroundings";
import { PlannerPanels, PlannerScene, PlannerToggle } from "./planner";

import { ProjectDataPanel } from "./ProjectDataPanel";
import { HealthPanel } from "./health/HealthPanel";
import { ViewerSettings } from "./ViewerSettings";
import {
  applyQueryOverrides,
  readViewPreferences,
  saveViewPreferences,
  TRAFFIC_COUNTS,
  type AntialiasingMode,
  type AssetDetail,
  type ViewPreferences,
} from "./viewPreferences";

type HazardKey = "flood_river" | "flood_coast" | "wildfire" | "landslide" | "liquefaction";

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
  {
    key: "landslide",
    label: "Landslide zone",
    detail: "Susceptibility moderate or higher, share of each 100 m cell",
    numbers: ["today.landslide.residents_in_zone", "plan.landslide.residents_in_zone"],
  },
  {
    key: "liquefaction",
    label: "Liquefaction zone",
    detail: "Ground that can liquefy in the 475-year earthquake, share of each 100 m cell",
    numbers: ["today.liquefaction.residents_in_zone", "plan.liquefaction.residents_in_zone"],
  },
];

// The switches come from the layers (layers/registry.ts registers them when it loads). The names of this
// scene map onto their ids.
const HAZARD_ID: Record<HazardKey, string> = { flood_river: "river", flood_coast: "coast", wildfire: "fire", landslide: "landslide", liquefaction: "liquefaction" };
if (typeof window !== "undefined") {
  exposeTwin();
  startFromUrl(window.location.search);
}

/**
 * ?cue=zones-plan, for the film's closing city overviews: once the city is ready, every counted zone
 * lights up after CUE_ZONES_S and the plan follows after CUE_PLAN_S, on the store's clock (a recorder
 * that sets the page clock moves it too).
 */
const CUE_ZONES_S = 1.0;
const CUE_PLAN_S = 3.5;
function FilmCue({ active }: { active: boolean }) {
  const t0 = useRef<number | null>(null);
  const stage = useRef(0);
  useFrame(() => {
    if (!active) return;
    const t = twin.get().t;
    if (t0.current === null) t0.current = t;
    const dt = t - t0.current;
    if (stage.current === 0 && dt >= CUE_ZONES_S) {
      twin.allWorstCases(true);
      stage.current = 1;
    }
    if (stage.current === 1 && dt >= CUE_PLAN_S) {
      twin.set({ mode: "plan" });
      stage.current = 2;
    }
  });
  return null;
}

/** Moves the clock of the store once per frame. Everything that plays reads the store, not a clock of its own. */
function TwinClock() {
  useFrame((_, dt) => {
    // While the flight runs, its layers play at the flight's rate (tour/engine.ts `rate`).
    const flight = (shared as { tour?: { rate?: number; state: () => { phase: string } } }).tour;
    twin.step(dt, flight?.rate && flight.state().phase === "run" ? flight.rate : 1);
  });
  return null;
}

interface Place {
  name: string;
  lon: number;
  lat: number;
  dist: number;
  height: number;
  /** Look north: the camera sits due south of the target (the film's overviews from above). */
  north?: boolean;
}

// Named viewpoints per project; any project gets "Whole city" from its extent.
const PLACES_BY_PROJECT: Record<string, Place[]> = {}
// São Paulo: the 9 km window north of the Tietê with the most residents in zones (twin_api.plan.city).
PLACES_BY_PROJECT.sao_paulo = [
  { name: "Brasilândia hills", lon: -46.6823, lat: -23.4546, dist: 900, height: 420 },
  { name: "Street level", lon: -46.6823, lat: -23.4546, dist: 45, height: 9 },
  { name: "Tietê floodplain", lon: -46.6769, lat: -23.5112, dist: 1100, height: 480 },
];
// Karachi: the 8 km window of the old city, Lyari and the harbour with the most residents in zones.
PLACES_BY_PROJECT.karachi = [
  { name: "Saddar", lon: 67.0354, lat: 24.8362, dist: 900, height: 420 },
  { name: "Street level", lon: 67.0354, lat: 24.8362, dist: 45, height: 9 },
  { name: "Lyari River", lon: 66.9797, lat: 24.8604, dist: 1100, height: 480 },
  { name: "Harbour coast", lon: 67.0336, lat: 24.8263, dist: 1200, height: 520 },
];
// New York and San Francisco: whole-city windows for the film's closing overview, seen from above.
PLACES_BY_PROJECT.new_york = [
  { name: "From above", lon: -73.978, lat: 40.765, dist: 6500, height: 7000, north: true },
];
PLACES_BY_PROJECT.san_francisco = [
  { name: "From above", lon: -122.448, lat: 37.774, dist: 5000, height: 6200, north: true },
];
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
    const base = `${twinDataPath(project)}/city`;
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
    getOrtho(project, ctl.signal).then(put("ortho"), () => undefined);
    return () => ctl.abort();
  }, [project]);
  return { data, error, metaFailed };
}

/** Loads the project's aerial photos from the API as textures, coarsest first. */
function usePhotos(project: string, meta?: CityMeta, ortho?: CityOrtho, wanted = false): Photo[] {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const loadedRef = useRef<Photo[]>([]);
  useEffect(() => {
    if (!meta || !ortho || !wanted || loadedRef.current.length) return;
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
    ).then(
      (list) => {
        if (!live) {
          for (const p of list) p.texture.dispose();
          return;
        }
        loadedRef.current = list;
        setPhotos(list);
      },
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [project, meta, ortho, wanted]);

  useEffect(() => {
    return () => {
      for (const p of loadedRef.current) p.texture.dispose();
      loadedRef.current = [];
    };
  }, [project]);

  return photos;
}

/**
 * Largest distance of the free camera: about the mean side of the city, so the area with data fills
 * most of the frame and the surroundings stay a margin (Valencia 22 km, Karachi 8 km; it was 30 km for every city).
 */
function maxCameraDistance(meta: CityMeta): number {
  const [x0, y0, x1, y1] = meta.extent;
  return THREE.MathUtils.clamp(1.05 * Math.sqrt((x1 - x0) * (y1 - y0)), 6000, 30000);
}

interface Flight {
  from: { pos: THREE.Vector3; target: THREE.Vector3 };
  to: { pos: THREE.Vector3; target: THREE.Vector3 };
  t: number;
}

type DragMode = "pan" | "rotate";

type CameraCommand =
  | { kind: "yaw"; delta: number; id: number }
  | { kind: "pitch"; delta: number; id: number }
  | { kind: "north"; id: number };

interface SafariGestureEvent extends Event {
  rotation?: number;
}

function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  if (target.isContentEditable) return true;
  const tag = target.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return !!target.closest("dialog[open]");
}

/** Wheel zoom in natural-log units of the camera distance: 0.1 moves the camera about 10 percent nearer or farther. */
const ZOOM_PER_PIXEL = 0.0025;
/** Pinch on a trackpad arrives as ctrl + wheel in small steps; at this rate the ground follows the fingers. */
const ZOOM_PER_PINCH_PIXEL = 0.01;
/** One notch of a mouse wheel. */
const ZOOM_PER_NOTCH = 0.2;
/** The most one wheel event may zoom, so that a burst of events cannot jump. */
const ZOOM_MAX_PER_EVENT = 0.3;
/**
 * Stiffness of the zoom glide (1/s). The camera follows the zoom asked for like a critically damped spring:
 * it starts and stops without a jolt and covers 95 percent of each step in about 0.35 s.
 */
const ZOOM_SPRING = 14;
/** Chrome and Safari on macOS report one mouse wheel notch as this many pixels, or a multiple of it. */
const MAC_WHEEL_NOTCH_PX = 4.000244140625;
const WORLD_UP = new THREE.Vector3(0, 1, 0);

/** How far one wheel event zooms, in natural-log units of the camera distance. Positive zooms out. */
function wheelZoom(e: WheelEvent, pageHeight: number): number {
  const px = e.deltaY * (e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? pageHeight : 1);
  if (px === 0) return 0;
  let amount: number;
  if (e.ctrlKey) amount = px * ZOOM_PER_PINCH_PIXEL;
  // A mouse wheel moves in whole notches: lines, steps of 50 px and more, or the macOS notch unit.
  else if (e.deltaMode !== 0 || Math.abs(px) >= 50 || Math.abs(px) % MAC_WHEEL_NOTCH_PX === 0) amount = Math.sign(px) * ZOOM_PER_NOTCH;
  else amount = px * ZOOM_PER_PIXEL;
  return THREE.MathUtils.clamp(amount, -ZOOM_MAX_PER_EVENT, ZOOM_MAX_PER_EVENT);
}

/** Camera rig: map controls (pan/rotate/zoom), trackpad gestures, HUD rotation commands, keyboard orbit, and flyover flights. */
function CameraRig({
  goal,
  target,
  start,
  meta,
  dragMode,
  trackpadOrbit,
  command,
}: {
  goal: { pos: THREE.Vector3; target: THREE.Vector3; id: number } | null;
  target: React.RefObject<THREE.Vector3>;
  start: THREE.Vector3;
  meta: CityMeta;
  dragMode: DragMode;
  trackpadOrbit: boolean;
  command: CameraCommand | null;
}) {
  const controls = useRef<MapControlsImpl>(null);
  const flight = useRef<Flight | null>(null);
  const heldKeys = useRef(new Set<string>());
  const trackpadDelta = useRef({ yaw: 0, pitch: 0 });
  // Wheel and pinch zoom still to apply (natural-log units of the camera distance) and the cursor in
  // normalized device coordinates, so that the glide zooms towards the point under the cursor.
  const zoom = useRef({ pending: 0, velocity: 0, ndc: new THREE.Vector2(), muted: false });
  const zoomScratch = useMemo(() => ({ raycaster: new THREE.Raycaster(), plane: new THREE.Plane(), anchor: new THREE.Vector3() }), []);
  const { camera, gl, size, events } = useThree();
  // drei's MapControls listen on the element the scene's events connect to (the canvas wrapper).
  const wheelTarget: HTMLElement = (events.connected as HTMLElement | undefined) ?? gl.domElement;

  useEffect(() => {
    const c = controls.current;
    if (!c) return;
    if (dragMode === "rotate") {
      c.mouseButtons = { LEFT: THREE.MOUSE.ROTATE, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.PAN };
      c.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };
    } else {
      c.mouseButtons = { LEFT: THREE.MOUSE.PAN, MIDDLE: THREE.MOUSE.DOLLY, RIGHT: THREE.MOUSE.ROTATE };
      c.touches = { ONE: THREE.TOUCH.PAN, TWO: THREE.TOUCH.DOLLY_ROTATE };
    }
  }, [dragMode]);

  useEffect(() => {
    const c = controls.current;
    if (!command || !c) return;
    mapView.release();
    flight.current = null;
    trackpadDelta.current = { yaw: 0, pitch: 0 };
    zoom.current.pending = 0;
    zoom.current.velocity = 0;
    if (command.kind === "yaw") {
      c.setAzimuthalAngle(c.getAzimuthalAngle() + command.delta);
    } else if (command.kind === "pitch") {
      c.setPolarAngle(THREE.MathUtils.clamp(c.getPolarAngle() + command.delta, 0.05, 1.54));
    } else if (command.kind === "north") {
      c.setAzimuthalAngle(0);
    }
  }, [command]);

  useEffect(() => {
    const el = gl.domElement;
    let lastRotation = 0;
    let twistActive = false;

    const onWheel = (e: WheelEvent) => {
      const c = controls.current;
      if (!c || !c.enabled) return;
      e.preventDefault();
      mapView.release();
      flight.current = null;
      if (!e.ctrlKey && !e.metaKey && (trackpadOrbit || e.altKey || e.shiftKey)) {
        // Option/Shift+scroll, or trackpad-orbit mode: scrolling orbits the camera.
        e.stopImmediatePropagation();
        const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? size.height : 1;
        trackpadDelta.current.yaw -= e.deltaX * unit * 0.0045;
        trackpadDelta.current.pitch -= e.deltaY * unit * 0.0035;
        return;
      }
      // Scrolling and pinching zoom (pinch on a macOS trackpad arrives as ctrlKey + wheel). MapControls would
      // zoom each event in one jump, so their wheel zoom stays off until the next frame turns it on again.
      // The event goes on, so the other wheel listeners still see that the user moves the map. useFrame
      // glides the zoom in over the following frames, towards the point under the cursor.
      c.enableZoom = false;
      zoom.current.muted = true;
      const rect = el.getBoundingClientRect();
      zoom.current.pending += wheelZoom(e, size.height);
      zoom.current.ndc.set(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
    };

    const onGestureStart = (e: Event) => {
      e.preventDefault();
      lastRotation = (e as SafariGestureEvent).rotation ?? 0;
      twistActive = false;
    };

    const onGestureChange = (e: Event) => {
      e.preventDefault();
      const rotation = (e as SafariGestureEvent).rotation ?? 0;
      if (!twistActive) {
        if (Math.abs(rotation) <= 3) return;
        twistActive = true;
        lastRotation = rotation;
        return;
      }
      const deltaDeg = rotation - lastRotation;
      lastRotation = rotation;
      if (Math.abs(deltaDeg) > 0.01) {
        mapView.release();
        flight.current = null;
        trackpadDelta.current.yaw -= THREE.MathUtils.degToRad(deltaDeg);
      }
    };

    const onGestureEnd = (e: Event) => {
      e.preventDefault();
      twistActive = false;
    };

    // Capture phase on the element MapControls listen on: every wheel event they would get comes here first.
    wheelTarget.addEventListener("wheel", onWheel, { capture: true, passive: false });
    el.addEventListener("gesturestart", onGestureStart, { passive: false });
    el.addEventListener("gesturechange", onGestureChange, { passive: false });
    el.addEventListener("gestureend", onGestureEnd, { passive: false });
    return () => {
      wheelTarget.removeEventListener("wheel", onWheel, true);
      el.removeEventListener("gesturestart", onGestureStart);
      el.removeEventListener("gesturechange", onGestureChange);
      el.removeEventListener("gestureend", onGestureEnd);
    };
  }, [gl, size.height, trackpadOrbit, wheelTarget]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || isTypingTarget(e.target)) return;
      const k = e.key.toLowerCase();
      if (k === "q" || k === "e" || (e.shiftKey && e.key.startsWith("Arrow"))) {
        heldKeys.current.add(e.shiftKey && e.key.startsWith("Arrow") ? `shift:${e.key}` : k);
      }
    };
    const onKeyUp = (e: KeyboardEvent) => {
      const k = e.key.toLowerCase();
      heldKeys.current.delete(k);
      heldKeys.current.delete(`shift:${e.key}`);
      if (!e.shiftKey) {
        heldKeys.current.delete("shift:ArrowLeft");
        heldKeys.current.delete("shift:ArrowRight");
        heldKeys.current.delete("shift:ArrowUp");
        heldKeys.current.delete("shift:ArrowDown");
      }
    };
    const onBlur = () => heldKeys.current.clear();
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
      window.removeEventListener("blur", onBlur);
    };
  }, []);

  useEffect(() => {
    if (!goal || !controls.current) return;
    mapView.release();
    trackpadDelta.current = { yaw: 0, pitch: 0 };
    zoom.current.pending = 0;
    zoom.current.velocity = 0;
    flight.current = {
      from: { pos: camera.position.clone(), target: controls.current.target.clone() },
      to: { pos: goal.pos.clone(), target: goal.target.clone() },
      t: 0,
    };
  }, [goal, camera]);

  // drei's MapControls reconnects (and drops a drag in progress) whenever onStart changes, so it
  // must stay the same function across renders; the twin re-renders often while tiles stream in.
  const onStart = useCallback(() => {
    mapView.release();
    trackpadDelta.current = { yaw: 0, pitch: 0 };
  }, []);

  useFrame((_, dt) => {
    const c = controls.current;
    if (!c) return;
    if (zoom.current.muted) {
      c.enableZoom = true;
      zoom.current.muted = false;
    }
    const held = heldKeys.current;
    if (held.size > 0) {
      let yaw = 0;
      let pitch = 0;
      if (held.has("q") || held.has("shift:ArrowLeft")) yaw += 1;
      if (held.has("e") || held.has("shift:ArrowRight")) yaw -= 1;
      if (held.has("shift:ArrowUp")) pitch -= 1;
      if (held.has("shift:ArrowDown")) pitch += 1;
      if (yaw !== 0 || pitch !== 0) {
        mapView.release();
        flight.current = null;
        trackpadDelta.current = { yaw: 0, pitch: 0 };
        if (yaw !== 0) c.setAzimuthalAngle(c.getAzimuthalAngle() + yaw * dt * 1.35);
        if (pitch !== 0) c.setPolarAngle(THREE.MathUtils.clamp(c.getPolarAngle() + pitch * dt * 1.0, 0.05, 1.54));
      }
    }
    const pending = trackpadDelta.current;
    if (Math.abs(pending.yaw) > 1e-5 || Math.abs(pending.pitch) > 1e-5) {
      const alpha = Math.min(1, 1 - Math.exp(-18 * dt));
      const stepYaw = pending.yaw * alpha;
      const stepPitch = pending.pitch * alpha;
      pending.yaw = Math.abs(pending.yaw - stepYaw) < 1e-5 ? 0 : pending.yaw - stepYaw;
      pending.pitch = Math.abs(pending.pitch - stepPitch) < 1e-5 ? 0 : pending.pitch - stepPitch;
      // Apply the smoothed increment directly so OrbitControls damping doesn't overwrite prior deltas.
      const prevDamping = c.enableDamping;
      c.enableDamping = false;
      if (stepYaw !== 0) c.setAzimuthalAngle(c.getAzimuthalAngle() + stepYaw);
      if (stepPitch !== 0) c.setPolarAngle(THREE.MathUtils.clamp(c.getPolarAngle() + stepPitch, 0.05, 1.54));
      c.enableDamping = prevDamping;
    }
    const z = zoom.current;
    if ((z.pending !== 0 || z.velocity !== 0) && mapView.scripted()) z.pending = z.velocity = 0;
    if (z.pending !== 0 || z.velocity !== 0) {
      // Exact step of a critically damped spring over dt, stable for long frames too. The offset is how far
      // the camera still is from the zoom asked for; each wheel event moves that goal.
      const offset = -z.pending;
      const decay = Math.exp(-ZOOM_SPRING * dt);
      const drift = (z.velocity + ZOOM_SPRING * offset) * dt;
      let nextOffset = (offset + drift) * decay;
      z.velocity = (z.velocity - ZOOM_SPRING * drift) * decay;
      if (Math.abs(nextOffset) < 1e-4 && Math.abs(z.velocity) < 1e-3) nextOffset = z.velocity = 0;
      const step = nextOffset - offset;
      z.pending = -nextOffset;
      const distance = camera.position.distanceTo(c.target);
      const wanted = distance * Math.exp(step);
      const next = THREE.MathUtils.clamp(wanted, c.minDistance, c.maxDistance);
      if (next !== wanted) z.pending = z.velocity = 0;
      const s = next / distance;
      // Camera and target scale about the ground point under the cursor by the same factor, so that point
      // stays under the cursor and the view direction does not change. Near the horizon, where that point
      // lies far away, the zoom goes towards the target instead.
      const { raycaster, plane, anchor } = zoomScratch;
      camera.updateMatrixWorld();
      raycaster.setFromCamera(z.ndc, camera);
      plane.set(WORLD_UP, -c.target.y);
      if (!raycaster.ray.intersectPlane(plane, anchor) || anchor.distanceTo(camera.position) > distance * 4) anchor.copy(c.target);
      camera.position.sub(anchor).multiplyScalar(s).add(anchor);
      c.target.sub(anchor).multiplyScalar(s).add(anchor);
    }
    const scripted = mapView.scripted();
    const f = scripted ? null : flight.current;
    if (scripted) {
      // A flight or ?view= holds the camera, in map terms (core/view.ts). The controls keep the same
      // target, so the free camera goes on from here once the user grabs it.
      flight.current = null;
      applyMapView(camera as THREE.PerspectiveCamera, size.height, meta, scripted, c.target);
      mapView.report(scripted);
    }
    if (f) {
      f.t = Math.min(1, f.t + dt / 3.2);
      const e = f.t < 0.5 ? 4 * f.t ** 3 : 1 - (-2 * f.t + 2) ** 3 / 2;
      // Arc upward mid-flight so long hops read as a flyover.
      const lift = Math.sin(Math.PI * e) * Math.min(f.from.target.distanceTo(f.to.target) * 0.25, 2500);
      camera.position.lerpVectors(f.from.pos, f.to.pos, e);
      camera.position.y += lift;
      c.target.lerpVectors(f.from.target, f.to.target, e);
      if (f.t >= 1) flight.current = null;
    }
    if (!scripted) {
      c.update();
      mapView.report(mapViewOf(camera as THREE.PerspectiveCamera, c.target, size.height, meta));
    }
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
      enableRotate
      rotateSpeed={0.85}
      zoomToCursor
      minPolarAngle={0.05}
      maxPolarAngle={1.54}
      minDistance={15}
      maxDistance={maxCameraDistance(meta)}
      screenSpacePanning={false}
      onStart={onStart}
    />
  );
}

/** Keep WebGLRenderer's native tone mapping synced when post-processing is turned off. */
function ToneMappingSync({ nativeFilmic }: { nativeFilmic: boolean }) {
  const { gl } = useThree();
  useEffect(() => {
    gl.toneMapping = nativeFilmic ? THREE.ACESFilmicToneMapping : THREE.NoToneMapping;
  }, [gl, nativeFilmic]);
  return null;
}

function PhotorealEffects({
  time,
  ambientOcclusion,
  bloom,
  antialiasing,
}: {
  time: TimeOfDay;
  ambientOcclusion: boolean;
  bloom: boolean;
  antialiasing: AntialiasingMode;
}) {
  return (
    <EffectComposer multisampling={0} enableNormalPass={false}>
      {ambientOcclusion ? <N8AO halfRes aoRadius={6} distanceFalloff={0.7} intensity={1.85} quality="medium" /> : <></>}
      {bloom ? (
        <Bloom mipmapBlur intensity={time === "night" ? 1.1 : 0.25} luminanceThreshold={time === "night" ? 0.6 : 0.98} luminanceSmoothing={0.2} />
      ) : (
        <></>
      )}
      <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
      {antialiasing === "smaa" ? <SMAA /> : <></>}
      <Vignette eskil={false} offset={0.25} darkness={0.35} />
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
  const pos = p.north
    ? new THREE.Vector3(x, p.height, z + p.dist)
    : new THREE.Vector3(x - p.dist * 0.55, p.height, z + p.dist * 0.85);
  return { pos, target, id };
}

/**
 * The real city inside the Canvas: photoreal tiles (or a relief without a token) with the worst
 * cases and the plan on real terrain in the E1 look. The river flood is a water surface at ground
 * elevation plus depth; the coast, the wildfire zone and the plan are drawn over the tiles, and the
 * freed land is pressed flat. `active` false keeps everything hidden and the tiles idle. Mode and
 * switches come from the store (core/store.ts); the layers in layers/ draw only on the generated city.
 */
function RealCity({ project, meta, grids, options, time, active, onCredits, onReady }: {
  project: string;
  meta: CityMeta;
  grids: Record<string, Grid>;
  options: RealCityOptions;
  time: TimeOfDay;
  active: boolean;
  onCredits: (c: Credit[]) => void;
  onReady: (ready: boolean) => void;
}) {
  const mode = useTwin((st) => st.mode);
  const on = useTwin((st) => st.on);
  const { freed, districts } = usePlanShapes(project);
  const state: RealCityState = { river: !!on.river, coast: !!on.coast, fire: !!on.fire, plan: mode === "plan" };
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
export function Twin({ project, name, center, revision }: {
  project: string;
  name: string;
  center?: { lon: number; lat: number };
  revision: number | null;
}) {
  const { data, error: dataError, metaFailed } = useCityData(project);
  const { meshes, error: meshError } = useCityMeshes(project);
  // Start state from the URL, so that a recorder or a link can open one view:
  // ?time=day|golden|night  ?world=photoreal|generated  ?place=<index>  ?ground=photo  ?ui=0  ?tilt=0. Mode, switches and camera:
  // core/expose.ts. For the real city see realCityOptions (?real=0  ?terrain=relief  ?river=drape  ?shift=<m>  ?exag=<factor>  ?districts=none|edge|faint).
  const query = useMemo(() => new URLSearchParams(window.location.search), []);
  // Mode and switches live in the store (core/store.ts), so that the surface, a flight and every layer see
  // the same state. The names of this scene map onto it: "proposal" is the mode "plan".
  const mode = useTwin((st) => st.mode);
  const switches = useTwin((st) => st.on);
  const scenario: "today" | "proposal" = mode === "plan" ? "proposal" : "today";
  const setScenario = (v: "today" | "proposal") => twin.set({ mode: v === "proposal" ? "plan" : "today" });
  const hazards = useMemo<Record<HazardKey, boolean>>(
    () => ({ flood_river: !!switches.river, flood_coast: !!switches.coast, wildfire: !!switches.fire, landslide: !!switches.landslide, liquefaction: !!switches.liquefaction }),
    [switches],
  );
  const setHazards = (update: (current: Record<HazardKey, boolean>) => Record<HazardKey, boolean>) => {
    const next = update(hazards);
    twin.set({ on: Object.fromEntries((Object.keys(next) as HazardKey[]).map((k) => [HAZARD_ID[k], next[k]])) });
  };
  useEffect(() => {
    document.body.dataset.mode = mode;
  }, [mode]);
  const [view, setView] = useState<ViewPreferences>(() => applyQueryOverrides(readViewPreferences(project), window.location.search));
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
  // The scene's own panels show while no surface is mounted (core/surface.ts).
  const showPanels = showUi && !SurfaceMount;
  const [goal, setGoal] = useState<{ pos: THREE.Vector3; target: THREE.Vector3; id: number } | null>(null);
  const [dragMode, setDragMode] = useState<DragMode>("pan");
  const [cameraCommand, setCameraCommand] = useState<CameraCommand | null>(null);
  const [traffic, setTraffic] = useState(() => query.get("film") !== "1"); // ?film=1 keeps cars and people out of the recording

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || e.shiftKey || isTypingTarget(e.target)) return;
      if (e.key.toLowerCase() === "r") setDragMode((m) => (m === "pan" ? "rotate" : "pan"));
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
  const groundParam = query.get("ground");
  const [groundMode, setGroundMode] = useState<"map" | "photo">(
    groundParam === "map" ? "map" : groundParam === "photo" || !MODEL ? "photo" : "map",
  );
  // Base world: one provider behind one interface (web/src/twin/world). Photoreal needs a token.
  const worldKind: WorldKind = ionToken ? view.model : "generated";
  // Real city: river, coast, wildfire and the plan stay on the photoreal tiles (RealCity above). They
  // need the elevation grid and the hazard grids; without them, with ?real=0, or with a switch the tiles
  // do not draw (heat, landslide, liquefaction), the scene switches to the generated city.
  // ?terrain=relief shows the elevation grid as a relief in place of the tiles.
  const real = useMemo(() => realCityOptions(query), [query]);
  const g = data.grids;
  const hasTerrain = !!(g?.elevation && g.flood_river && g.flood_coast && g.wildfire);
  const overlaysOn = scenario === "proposal" || Object.values(switches).some(Boolean);
  const onlyTileOverlays = !Object.entries(switches).some(([id, v]) => v && !["river", "coast", "fire"].includes(id));
  const relief = real.relief && hasTerrain;
  const activeKind: WorldKind =
    worldKind === "photoreal" && (!overlaysOn || (real.hazardsOnTiles && hasTerrain && onlyTileOverlays)) ? "photoreal" : "generated";
  const generated = !relief && activeKind === "generated";
  // The model look is the look of the generated city. The real city (Google 3D tiles, relief) keeps its own light and post-processing.
  const modelLook = MODEL && generated;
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
  const surround = useSurroundings(project, data.meta, data.grids?.water); // model look: the region outside the land cover grid

  function changeView(next: ViewPreferences) {
    setView(next);
    saveViewPreferences(project, next);
  }

  const numbers = useMemo(() => createNumbers(data.numbers, project), [data.numbers, project]);
  // For the surface: which grids this project has. A switch that names a grid shows only where the project has it.
  const gridKeys = useMemo(() => (data.grids ? Object.keys(data.grids) : undefined), [data.grids]);
  // Register ids are "<project>.<rest>"; look numbers up by the rest.
  const byId = useMemo(
    () => new Map((data.numbers ?? []).map((n) => [n.id.startsWith(`${project}.`) ? n.id.slice(project.length + 1) : n.id, n])),
    [data.numbers, project],
  );
  const places = useMemo(() => (data.meta ? placesFor(data.meta) : []), [data.meta]);
  const start = useMemo(() => {
    if (!data.meta) return null;
    const place = query.get("place");
    const index = Math.min(places.length - 1, Math.max(0, Math.trunc(Number(place) || 0)));
    const initial = place === null && center
      ? { name: "City center", lon: center.lon, lat: center.lat, dist: 700, height: 400 }
      : places[index];
    return placeGoal(data.meta, initial, 0);
  }, [center, data.meta, places, query]);
  const layerContext = useMemo<LayerContext | null>(
    () =>
      data.meta
        ? { project, meta: data.meta, grids: data.grids, numbers, target, revision, previewPose: center && !query.has("place") ? start : null, time, generated, buildings: generated ? meshes.buildings?.tiles : undefined }
        : null,
    [project, data.meta, data.grids, numbers, revision, start, center, query, time, generated, meshes.buildings],
  );
  const error = dataError ?? meshError;

  const loading = [
    ["buildings", meshes.buildings],
    ["roads", meshes.roads],
    ["ground and hazard grids", data.grids],
    ["trees", data.trees],
    ["surroundings", !surround.pending], // model look: wide photos still being prepared
  ].filter(([, v]) => !v).map(([k]) => k as string);

  const receipts = data.meta ? [...new Set(Object.values(data.meta.parts).flatMap((p) => p.receipt_ids))] : [];

  // <body data-ready="1"> once every part is built and a few frames are drawn. Recorders wait for it.
  const ready = !loading.length && !error && !!start && (!showTiles || tilesReady);
  const trafficCounts = TRAFFIC_COUNTS[view.trafficDensity];
  const activeTilt = modelLook && view.tiltShift;
  const hasComposer = view.ambientOcclusion || view.bloom || view.antialiasing === "smaa" || activeTilt;
  const envResolution = view.assetDetail === "high" ? 256 : 128;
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
    return () => {
      cancelAnimationFrame(id);
      delete document.body.dataset.ready;
    };
  }, [ready]);

  return (
    <div className="twin text-foreground bg-background fixed inset-0 overflow-hidden">
      {start ? (
        <Canvas
          shadows={{ type: THREE.PCFShadowMap }}
          flat={modelLook || hasComposer}
          dpr={[Math.min(1, view.resolutionScale), view.resolutionScale]}
          gl={{ antialias: false, powerPreference: "high-performance", logarithmicDepthBuffer: false }}
          camera={{ position: start.pos.toArray(), fov: 42, near: 2, far: 120000 }}
          onCreated={({ camera, gl }) => {
            camera.lookAt(start.target);
            target.current.copy(start.target);
            gl.shadowMap.enabled = view.shadows !== "off";
            gl.toneMapping = !modelLook && !hasComposer ? THREE.ACESFilmicToneMapping : THREE.NoToneMapping;
          }}
        >
          <Suspense fallback={null}>
            <ToneMappingSync nativeFilmic={!modelLook && !hasComposer} />
            <Atmosphere time={time} target={target} shadows={view.shadows} envResolution={envResolution} model={modelLook} />
            <TwinClock />
            <FilmCue active={ready && query.get("cue") === "zones-plan"} />
            {data.meta ? (
              follow ? (
                <FollowRig meta={data.meta} target={target} report={query.get("clock") === "1"} />
              ) : (
                <CameraRig
                  goal={goal}
                  target={target}
                  start={start.target}
                  meta={data.meta}
                  dragMode={dragMode}
                  trackpadOrbit={view.trackpadOrbit}
                  command={cameraCommand}
                />
              )
            ) : null}
            <WorldContext.Provider value={world}>
              {drawGenerated ? (
                <GeneratedWorld
                  grids={data.grids}
                  buildings={meshes.buildings?.tiles}
                  roads={meshes.roads?.meshes}
                  trees={data.trees}
                  photos={photos}
                  photoGround={photoGround}
                  surround={surround.list}
                  time={time}
                  target={target}
                  shadows={view.shadows}
                  treeDetail={view.treeDetail}
                  assetDetail={view.assetDetail}
                />
              ) : null}
              {data.meta && data.grids && hasTerrain && (tilesMounted || relief) ? (
                <RealCity
                  project={project}
                  meta={data.meta}
                  // hasTerrain checked that elevation and the three hazard grids are there.
                  grids={data.grids as Record<string, Grid>}
                  options={real}
                  time={time}
                  active={!generated}
                  onCredits={setCredits}
                  onReady={setTilesReady}
                />
              ) : data.meta && tilesMounted ? (
                <PhotorealWorld meta={data.meta} time={time} visible={showTiles} onCredits={setCredits}>
                  <TilesReady onReady={setTilesReady} />
                </PhotorealWorld>
              ) : null}
              {/* Overlays on the generated city; on the real city river, coast, fire and plan are part of RealCity. */}
              {/* LAYERS: every folder in web/src/twin/layers/ draws here, in its order (core/README.md). */}
              {layerContext ? LAYERS.map((l) => (l.Scene ? <l.Scene key={l.id} {...layerContext} /> : null)) : null}
              {meshes.roads && traffic && view.trafficDensity !== "off" && (generated || (showTiles && elevation)) ? (
                <>
                  <Agents
                    kind="cars"
                    roads={meshes.roads.drivable}
                    classes={meshes.roads.classes}
                    target={target}
                    count={trafficCounts.cars}
                    assetDetail={view.assetDetail}
                    castShadow={view.shadows === "high" || view.shadows === "ultra"}
                    time={time}
                  />
                  <Agents
                    kind="people"
                    roads={meshes.roads.walkable}
                    classes={meshes.roads.classes}
                    target={target}
                    count={trafficCounts.people}
                    assetDetail={view.assetDetail}
                    castShadow={view.shadows === "ultra"}
                  />
                </>
              ) : null}
              {data.meta ? <Network project={project} meta={data.meta} /> : null}
              {data.meta ? <PlannerScene project={project} meta={data.meta} /> : null}
            </WorldContext.Provider>
            {hasComposer ? (
              modelLook ? (
                <ModelEffects
                  time={time}
                  tilt={activeTilt}
                  ambientOcclusion={view.ambientOcclusion}
                  bloom={view.bloom}
                  antialiasing={view.antialiasing}
                  assetDetail={view.assetDetail}
                  target={target}
                />
              ) : (
                <PhotorealEffects
                  time={time}
                  ambientOcclusion={view.ambientOcclusion}
                  bloom={view.bloom}
                  antialiasing={view.antialiasing}
                />
              )
            ) : null}
          </Suspense>
        </Canvas>
      ) : null}

      {/* SURFACE: web/src/twin/surface/mount.tsx mounts here when it exists (core/surface.ts). The header, the
          panel and the footer below then give way. ?ui=0 hides both. */}
      {SurfaceMount && showUi ? (
        <SurfaceMount
          project={project}
          cityName={name}
          view={view}
          changeView={changeView}
          groundMode={groundMode}
          setGroundMode={setGroundMode}
          activeKind={activeKind}
          photoGround={photoGround}
          photorealAvailable={!!ionToken}
          loading={loading}
          error={error}
          numbers={data.numbers}
          grids={gridKeys}
        />
      ) : null}

      <header className={`pointer-events-none absolute inset-x-4 top-4 z-20 flex flex-wrap items-center gap-2 sm:gap-3 ${showPanels ? "" : "hidden"}`}>
        <Card className="pointer-events-auto mr-auto min-w-0 flex-row items-center gap-3 border-border/70 bg-background/75 px-3 py-2 shadow-lg backdrop-blur-md">
          <Button asChild variant="ghost" size="icon-sm" aria-label="All projects">
            <Link to="/">
              <ArrowLeft />
            </Link>
          </Button>
          <div className="min-w-0">
            <h1 className="truncate text-base leading-tight font-semibold">
              {name}
            </h1>
            <p className="text-muted-foreground truncate text-xs">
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
        <PlannerToggle />
        <Card className="pointer-events-auto flex-row items-center gap-1 border-border/70 bg-background/85 p-1 shadow-lg backdrop-blur-md">
          <ViewerSettings project={project} value={view} onChange={changeView} />
          <Button asChild variant="ghost" size="sm">
            <Link to={{ search: "?panel=data" }}>
              <Database /> <span className="hidden sm:inline">Data overview</span>
            </Link>
          </Button>
          <Button asChild variant="ghost" size="sm">
            <Link to={{ search: "?panel=health" }}>
              <HeartPulse /> <span className="hidden sm:inline">City health</span>
            </Link>
          </Button>
        </Card>
      </header>
      <ProjectDataPanel project={project} />
      <HealthPanel project={project} />

      <Card className={cn("absolute top-20 left-4 z-10 max-h-[calc(100%-9rem)] w-80 max-md:top-auto max-md:bottom-14 max-md:max-h-[36%] max-md:w-[min(20rem,calc(100%-2rem))] gap-4 overflow-y-auto border-border/70 bg-background/75 px-4 py-4 shadow-lg backdrop-blur-md", !showPanels && "hidden")}>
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
          <div className={cn("rounded-lg border border-transparent p-3 transition-colors", switches.heat ? "border-border bg-accent" : "bg-muted/60")}>
            <div className="flex items-center justify-between gap-2">
              <Label htmlFor="hz-heat" className="font-semibold">Extreme heat</Label>
              <Switch id="hz-heat" aria-label="Extreme heat" disabled={!data.grids?.cover} checked={!!switches.heat} onCheckedChange={(c) => twin.set({ on: { heat: c } })} />
            </div>
            <p className="text-muted-foreground mt-1 text-xs">Applies to the whole city. The twin tints the area of the land cover grid.</p>
          </div>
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
              <Label htmlFor="opt-photo">Aerial photo (ground &amp; roofs)</Label>
              <Switch id="opt-photo" aria-label="Aerial photo (ground and roofs)" checked={groundMode === "photo"} onCheckedChange={(c) => setGroundMode(c ? "photo" : "map")} />
            </div>
          ) : null}
          <div className="flex items-center justify-between gap-2">
            <Label htmlFor="opt-traffic">Cars and people</Label>
            <Switch id="opt-traffic" aria-label="Cars and people" checked={traffic} onCheckedChange={setTraffic} />
          </div>
        </section>
      </Card>

      <PlannerPanels project={project} meta={data.meta} />
      {showTiles ? <GoogleCredits credits={credits} /> : null}

      <footer className={`pointer-events-none absolute inset-x-4 bottom-3 flex flex-wrap items-center gap-1 text-[11px] text-white/80 [text-shadow:0_1px_2px_rgb(0_0_0/0.6)] ${showPanels ? "" : "hidden"}`}>
        <span>Data: PangeAI toolkit exports, receipts</span>
        {receipts.map((r) => (
          <Badge key={r} variant="outline" className="border-white/15 bg-black/40 font-mono text-[10px] text-white/90">{r}</Badge>
        ))}
        {photoGround && data.ortho ? <span>· Aerial photo: {data.ortho.attribution}</span> : surround.attribution ? <span>· Surroundings: {surround.attribution}</span> : null}
      </footer>

      <div className={`pointer-events-none absolute right-4 bottom-10 z-10 flex flex-col items-end gap-2 ${showPanels ? "" : "hidden"}`}>
        {loading.length || error ? (
          <Card role="status" className="pointer-events-auto flex-row items-center gap-2 border-border/70 bg-background/85 px-4 py-2.5 text-sm shadow-lg backdrop-blur-md">
            {error ? (
              <p role="alert" className="text-destructive">Could not load the city: {error}</p>
            ) : (
              <>
                <Loader2 className="size-4 animate-spin" /> Building {loading.join(", ")}…
              </>
            )}
          </Card>
        ) : null}
        {data.meta && !follow ? (
          <div className="pointer-events-auto flex flex-wrap items-center justify-end gap-1.5">
            <ToggleGroup
              type="single"
              value={dragMode}
              onValueChange={(v) => v && setDragMode(v as DragMode)}
              aria-label="Drag mode"
              className="border-border/70 bg-background/80 rounded-lg border shadow-lg backdrop-blur-md"
            >
              <ToggleGroupItem value="pan" title="Left-drag moves across the map (Right-drag, Shift+drag, or Option+2-finger swipe rotates). Press R to switch.">
                <Move /> <span className="hidden sm:inline">Move</span>
              </ToggleGroupItem>
              <ToggleGroupItem value="rotate" title="Left-drag or Option+2-finger swipe rotates in 3D space (Right-drag or Shift+drag moves). Press R to switch.">
                <Rotate3d /> <span className="hidden sm:inline">Rotate</span>
              </ToggleGroupItem>
            </ToggleGroup>
            <Card className="flex-row items-center gap-0.5 border-border/70 bg-background/80 p-1 shadow-lg backdrop-blur-md">
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Rotate left"
                title="Rotate left (Q)"
                onClick={() => setCameraCommand({ kind: "yaw", delta: Math.PI / 4, id: Date.now() })}
              >
                <RotateCcw />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Rotate right"
                title="Rotate right (E)"
                onClick={() => setCameraCommand({ kind: "yaw", delta: -Math.PI / 4, id: Date.now() + 1 })}
              >
                <RotateCw />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Tilt up"
                title="Tilt up (Shift+Up)"
                onClick={() => setCameraCommand({ kind: "pitch", delta: -0.22, id: Date.now() + 2 })}
              >
                <ChevronUp />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Tilt down"
                title="Tilt down (Shift+Down)"
                onClick={() => setCameraCommand({ kind: "pitch", delta: 0.22, id: Date.now() + 3 })}
              >
                <ChevronDown />
              </Button>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Reset rotation to north"
                title="Reset rotation to north"
                onClick={() => setCameraCommand({ kind: "north", id: Date.now() + 4 })}
              >
                <Compass />
              </Button>
            </Card>
          </div>
        ) : null}
      </div>

      {metaFailed ? (
        <Card className="absolute inset-x-4 top-1/2 mx-auto max-w-md -translate-y-1/2 gap-4 p-5">
          <div role="alert">
            <h2 className="font-semibold">The 3D city is unavailable</h2>
            <p className="text-muted-foreground mt-1 text-sm">Open the data overview to check the last import or start a new one.</p>
          </div>
          <Button asChild variant="outline" className="self-start">
            <Link to={{ search: "?panel=data" }}>Check project data</Link>
          </Button>
        </Card>
      ) : null}
    </div>
  );
}
