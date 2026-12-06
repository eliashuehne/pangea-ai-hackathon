import { MapControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, N8AO, SMAA, ToneMapping, Vignette } from "@react-three/postprocessing";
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
import { lonLatToWorld } from "./frame";
import type { MeshArrays, Polylines, WorkerRequest, WorkerResponse } from "./geometry.worker";
import type { RoadClass } from "./api";
import { Agents } from "./scene/Agents";
import { Atmosphere, type TimeOfDay } from "./scene/Atmosphere";
import { Buildings, Roads } from "./scene/CityMeshes";
import { GoogleCredits, GoogleTiles, ionToken, type Credit } from "./scene/GoogleTiles";
import { Ground, type Photo } from "./scene/Ground";
import { Proposal } from "./scene/Proposal";
import { Trees } from "./scene/Trees";
import { Flood, HazardOverlay, Sea } from "./scene/Water";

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
    run({ kind: "buildings", url: `${base}/buildings`, tileSize: 1200 });
    run({ kind: "roads", url: `${base}/roads` });
    return () => workers.forEach((w) => w.terminate());
  }, [project]);
  return { meshes, error };
}

interface Data {
  meta?: CityMeta;
  grids?: Record<string, Grid>;
  trees?: CityTrees;
  numbers?: NumberEntry[];
  districts?: FeatureCollection;
  freed?: FeatureCollection;
  ortho?: CityOrtho;
}

function useCityData(project: string) {
  const [data, setData] = useState<Data>({});
  const [error, setError] = useState<string>();
  useEffect(() => {
    const ctl = new AbortController();
    const put = <K extends keyof Data>(key: K) => (value: Data[K]) => setData((d) => ({ ...d, [key]: value }));
    const fail = (e: unknown) => {
      if (!ctl.signal.aborted) setError(e instanceof Error ? e.message : String(e));
    };
    getCityMeta(project, ctl.signal).then(put("meta"), fail);
    getGrids(project, ctl.signal).then(put("grids"), fail);
    getTrees(project, ctl.signal).then(put("trees"), fail);
    getNumbers(project, ctl.signal).then(put("numbers"), fail);
    getLayer(project, "plan.districts", ctl.signal).then(put("districts"), () => undefined);
    getLayer(project, "plan.freed_land", ctl.signal).then(put("freed"), () => undefined);
    getOrtho(project, ctl.signal).then(put("ortho"), () => undefined);
    return () => ctl.abort();
  }, [project]);
  return { data, error };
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

function placeGoal(meta: CityMeta, p: Place, id: number) {
  const [x, z] = lonLatToWorld(meta, p.lon, p.lat);
  const target = new THREE.Vector3(x, 0, z);
  const pos = new THREE.Vector3(x - p.dist * 0.55, p.height, z + p.dist * 0.85);
  return { pos, target, id };
}

function formatValue(n: NumberEntry) {
  if (typeof n.value === "number") return `${n.value.toLocaleString("en-US")} ${n.unit}`;
  return `${n.value ?? "?"} ${n.unit}`;
}

/** The 3D twin of one project. Loads every layer, number and receipt from the API. */
export function Twin({ project }: { project: string }) {
  const { data, error: dataError } = useCityData(project);
  const { meshes, error: meshError } = useCityMeshes(project);
  const [scenario, setScenario] = useState<"today" | "proposal">("today");
  const [hazards, setHazards] = useState<Record<HazardKey, boolean>>({ flood_river: false, flood_coast: false, wildfire: false });
  const [time, setTime] = useState<TimeOfDay>("golden");
  const [goal, setGoal] = useState<{ pos: THREE.Vector3; target: THREE.Vector3; id: number } | null>(null);
  const [traffic, setTraffic] = useState(true);
  const [groundMode, setGroundMode] = useState<"map" | "photo">("map");
  // Photoreal: Google 3D tiles of today's city in place of the generated buildings, roads and trees.
  // The proposal and the worst cases use the generated city: the tiles cannot be rebuilt, and the
  // water and hazard surfaces stand on flat ground at y = 0 while the tiles carry real terrain.
  const [photoreal, setPhotoreal] = useState(!!ionToken);
  const generated = !photoreal || scenario === "proposal" || Object.values(hazards).some(Boolean);
  const [credits, setCredits] = useState<Credit[]>([]);
  const target = useRef(new THREE.Vector3());
  const photos = usePhotos(project, data.meta, data.ortho, groundMode === "photo");
  const photoGround = groundMode === "photo" && photos.length > 0;

  // Register ids are "<project>.<rest>"; look numbers up by the rest.
  const byId = useMemo(
    () => new Map((data.numbers ?? []).map((n) => [n.id.startsWith(`${project}.`) ? n.id.slice(project.length + 1) : n.id, n])),
    [data.numbers, project],
  );
  const places = useMemo(() => (data.meta ? placesFor(data.meta) : []), [data.meta]);
  const start = useMemo(() => (data.meta ? placeGoal(data.meta, places[0], 0) : null), [data.meta, places]);
  const error = dataError ?? meshError;

  const loading = [
    ["buildings", meshes.buildings],
    ["roads", meshes.roads],
    ["ground and hazard grids", data.grids],
    ["trees", data.trees],
  ].filter(([, v]) => !v).map(([k]) => k as string);

  const receipts = data.meta ? [...new Set(Object.values(data.meta.parts).flatMap((p) => p.receipt_ids))] : [];

  return (
    <div className="twin">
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
            <CameraRig goal={goal} target={target} start={start.target} />
            {data.grids ? (
              <>
                {generated ? <Ground cover={data.grids.cover} photos={photos} mode={photoGround ? "photo" : "map"} /> : null}
                {generated ? <Sea water={data.grids.water} /> : null}
                <Flood grid={data.grids.flood_river} visible={hazards.flood_river} color="#8a7650" />
                <Flood grid={data.grids.flood_coast} visible={hazards.flood_coast} color="#2f5560" />
                <HazardOverlay grid={data.grids.wildfire} visible={hazards.wildfire} color="#ff5a1f" />
              </>
            ) : null}
            {data.meta ? <GoogleTiles meta={data.meta} visible={!generated} onCredits={setCredits} /> : null}
            {meshes.roads && generated && !photoGround ? <Roads meshes={meshes.roads.meshes} /> : null}
            {meshes.buildings && generated ? <Buildings tiles={meshes.buildings.tiles} /> : null}
            {data.trees && generated ? <Trees data={data.trees} target={target} /> : null}
            {meshes.roads && traffic && generated ? (
              <>
                <Agents kind="cars" roads={meshes.roads.drivable} classes={meshes.roads.classes} target={target} count={2200} />
                <Agents kind="people" roads={meshes.roads.walkable} classes={meshes.roads.classes} target={target} count={2600} />
              </>
            ) : null}
            {data.meta ? <Proposal meta={data.meta} districts={data.districts} freed={data.freed} visible={scenario === "proposal"} /> : null}
            <EffectComposer multisampling={0} enableNormalPass={false}>
              <N8AO halfRes aoRadius={8} distanceFalloff={0.6} intensity={2.2} quality="medium" />
              <Bloom mipmapBlur intensity={time === "night" ? 1.1 : 0.35} luminanceThreshold={time === "night" ? 0.6 : 0.95} luminanceSmoothing={0.2} />
              <ToneMapping mode={ToneMappingMode.ACES_FILMIC} />
              <SMAA />
              <Vignette eskil={false} offset={0.25} darkness={0.45} />
            </EffectComposer>
          </Suspense>
        </Canvas>
      ) : null}

      <header className="twin-bar">
        <div className="twin-title">
          <h1>{data.meta ? `${data.meta.project[0].toUpperCase()}${data.meta.project.slice(1)} twin` : "City twin"}</h1>
          <p>{data.meta ? `${data.meta.parts.buildings.count.toLocaleString("en-US")} buildings, ${data.meta.parts.roads.count.toLocaleString("en-US")} road lines, ${data.meta.parts.trees.count.toLocaleString("en-US")} trees` : "Loading the city"}</p>
        </div>
        <div className="seg" role="group" aria-label="Scenario">
          <button type="button" aria-pressed={scenario === "today"} onClick={() => setScenario("today")}>Today</button>
          <button type="button" aria-pressed={scenario === "proposal"} onClick={() => setScenario("proposal")}>Proposal</button>
        </div>
        {ionToken ? (
          <div className="seg" role="group" aria-label="City model">
            <button type="button" aria-pressed={photoreal} onClick={() => setPhotoreal(true)} title="Google Photorealistic 3D Tiles via Cesium ion">Photoreal</button>
            <button type="button" aria-pressed={!photoreal} onClick={() => setPhotoreal(false)} title="Buildings, roads and trees from the PangeAI exports">Generated</button>
          </div>
        ) : null}
        <div className="seg" role="group" aria-label="Time of day">
          {(["day", "golden", "night"] as const).map((t) => (
            <button key={t} type="button" aria-pressed={time === t} onClick={() => setTime(t)}>
              {t === "golden" ? "Golden hour" : t[0].toUpperCase() + t.slice(1)}
            </button>
          ))}
        </div>
      </header>

      <aside className="twin-panel">
        <h2>Worst cases</h2>
        {HAZARDS.map((h) => (
          <div key={h.key} className={`hazard ${hazards[h.key] ? "on" : ""}`}>
            <label>
              <input type="checkbox" checked={hazards[h.key]} onChange={(e) => setHazards((s) => ({ ...s, [h.key]: e.target.checked }))} />
              <span>{h.label}</span>
            </label>
            <p className="detail">{h.detail}</p>
            {hazards[h.key] ? (
              <dl>
                {h.numbers.map((id) => byId.get(id)).filter((n): n is NumberEntry => !!n).filter((n) => scenario === "proposal" || !n.id.includes(".plan.")).map((n) => (
                  <div key={n.id} title={n.text}>
                    <dt>{n.id.includes(".plan.") ? "Proposal" : n.id.includes(".limits.") ? "Level" : "Today"}</dt>
                    <dd>
                      {formatValue(n)} <code>{n.call_id}</code>
                    </dd>
                  </div>
                ))}
              </dl>
            ) : null}
          </div>
        ))}
        <h2>Fly to</h2>
        <div className="places">
          {places.map((p, i) => (
            <button key={p.name} type="button" disabled={!data.meta} onClick={() => data.meta && setGoal(placeGoal(data.meta, p, Date.now() + i))}>
              {p.name}
            </button>
          ))}
        </div>
        {data.ortho ? (
          <label className="toggle">
            <input type="checkbox" checked={groundMode === "photo"} onChange={(e) => setGroundMode(e.target.checked ? "photo" : "map")} /> Aerial photo ground
          </label>
        ) : null}
        <label className="toggle">
          <input type="checkbox" checked={traffic} onChange={(e) => setTraffic(e.target.checked)} /> Cars and people
        </label>
      </aside>

      {!generated ? <GoogleCredits credits={credits} /> : null}

      <footer className="twin-receipts">
        Data: PangeAI toolkit exports, receipts {receipts.map((r) => <code key={r}>{r}</code>)}
        {photoGround && data.ortho ? <span className="photo-credit"> · Aerial photo: {data.ortho.attribution}</span> : null}
      </footer>

      {loading.length || error ? (
        <div className="twin-loading" role="status">
          {error ? <p role="alert">Could not load the city: {error}</p> : <p>Building {loading.join(", ")}…</p>}
        </div>
      ) : null}
    </div>
  );
}
