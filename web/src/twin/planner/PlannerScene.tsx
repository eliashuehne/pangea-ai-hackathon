import { Html, Line } from "@react-three/drei";
import { useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useCallback, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { Line2, LineSegments2 } from "three-stdlib";
import type { CityMeta, Grid } from "../api";
import { lonLatToWorld } from "../frame";
import { worldExtent } from "../scene/textures";
import {
  useEvaluation,
  useImpactModel,
  useImpactObjects,
  useOptimization,
  type Candidate,
  type ChangedCell,
  type Flow,
  type Geom,
  type ImpactObject,
} from "./api";
import {
  cellFrame,
  centroid,
  extruded,
  flatFill,
  footprintCells,
  outlineRings,
  outlineSegments,
  ownerOf,
  rectangleAt,
  translate,
  worldDeltaToLonLat,
  type CellFrame,
} from "./geometry";
import { applyCandidate, commitMove, placeObject, sceneObjects, setPlanner, usePlanner, type SceneObject } from "./store";
import { formatScore, typeStyle, USE_COLOR } from "./style";

const EMPTY: ImpactObject[] = [];
const UP = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
// Heights of the planner layers above the ground (m), above the plan layers of Proposal (0.45 to 0.6).
const Y = { heat: 0.7, plan: 0.9, cells: 1.1, active: 1.3, origin: 1.25, candidate: 1.5 };

/** Planner layers in the R3F scene. Renders nothing while the Planner is off. */
export function PlannerScene({ project, meta }: { project: string; meta: CityMeta }) {
  const on = usePlanner((s) => s.on);
  return on ? <PlannerLayers project={project} meta={meta} /> : null;
}

function worldToLonLat(meta: CityMeta, x: number, z: number): [number, number] {
  const o = meta.frame.origin;
  return [o.lon + x / o.m_per_deg_lon, o.lat - z / o.m_per_deg_lat];
}

function setCursor(c: string) {
  document.body.style.cursor = c;
}

/** Drags an object over the ground; the camera stands still meanwhile. */
function useDrag(meta: CityMeta, frame: CellFrame | null, objects: ImpactObject[]) {
  const camera = useThree((s) => s.camera);
  const gl = useThree((s) => s.gl);
  const controls = useThree((s) => s.controls) as unknown as { enabled: boolean } | null;
  return useCallback(
    (key: string, geometry: Geom, e: ThreeEvent<PointerEvent>) => {
      if (e.button !== 0) return;
      const p0 = e.ray.intersectPlane(UP, new THREE.Vector3());
      if (!p0) return;
      if (controls) controls.enabled = false;
      setCursor("grabbing");
      const raycaster = new THREE.Raycaster();
      const ndc = new THREE.Vector2();
      const hit = new THREE.Vector3();
      let last: Geom | null = null;
      let step = "0,0";
      const move = (ev: PointerEvent) => {
        const r = gl.domElement.getBoundingClientRect();
        ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
        raycaster.setFromCamera(ndc, camera);
        if (!raycaster.ray.intersectPlane(UP, hit)) return;
        const [dlon, dlat] = worldDeltaToLonLat(meta, hit.x - p0.x, hit.z - p0.z, frame);
        const s = `${dlon},${dlat}`;
        if (s === step) return; // same cell step: nothing to update
        step = s;
        last = translate(geometry, dlon, dlat);
        setPlanner({ live: { key, to: last } });
      };
      const up = () => {
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        if (controls) controls.enabled = true;
        setCursor("auto");
        if (last && step !== "0,0") commitMove(key, last, objects);
        else setPlanner({ live: null });
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
    },
    [camera, gl, controls, meta, frame, objects],
  );
}

function PlannerLayers({ project, meta }: { project: string; meta: CityMeta }) {
  const model = useImpactModel(project, true).data;
  const objects = useImpactObjects(project, true).data?.objects ?? EMPTY;
  const actions = usePlanner((s) => s.actions);
  const live = usePlanner((s) => s.live);
  const selected = usePlanner((s) => s.selected);
  const tool = usePlanner((s) => s.tool);
  const sizes = usePlanner((s) => s.sizes);
  const showHeat = usePlanner((s) => s.showHeat);
  const evaluation = useEvaluation(project, usePlanner((s) => s.evalBody)).data;
  const optimization = useOptimization(project, usePlanner((s) => s.optimize)).data;
  const frame = useMemo(() => cellFrame(model), [model]);
  const startDrag = useDrag(meta, frame, objects);

  const all = useMemo(() => sceneObjects(objects, actions, live), [objects, actions, live]);
  // Plan objects untouched by the scenario; keyed by the touched ids so a drag does not rebuild them.
  const touched = useMemo(() => [...actions.map((a) => a.object_id ?? ""), live?.key ?? ""].join("|"), [actions, live?.key]);
  const plan = useMemo(() => sceneObjects(objects, actions, live).filter((o) => o.status === "plan"), [objects, touched]);
  const active = all.filter((o) => o.status === "moved" || o.status === "placed");
  const types = useMemo(() => [...new Set(plan.map((o) => o.type))], [plan]);

  const pick = (o: SceneObject, e: ThreeEvent<PointerEvent>) => {
    setPlanner({ selected: o.key });
    if (o.planObject && !o.planObject.movable) return;
    startDrag(o.key, o.geometry, e);
  };
  // An object reacts to the pointer with the Select tool or the tool of its own type.
  const handles = (type: string) => tool === "select" || tool === type;

  const onGround = (e: ThreeEvent<MouseEvent>) => {
    if (e.delta > 5) return; // the camera moved
    if (!(e.nativeEvent.target instanceof HTMLCanvasElement)) return; // a label over the canvas, not the ground
    if (tool === "select") {
      setPlanner({ selected: null });
      return;
    }
    const type = model?.object_types.find((t) => t.key === tool);
    if (!type) return;
    const size = sizes[type.key] ?? type.default_size;
    const [lon, lat] = worldToLonLat(meta, e.point.x, e.point.z);
    placeObject(type.key, size, rectangleAt(meta, lon, lat, footprintCells(type, size, model?.grid.cell_ha ?? ((model?.grid.cell_m ?? 100) ** 2) / 10_000), frame, model?.grid.cell_m));
  };

  const selectedObj = all.find((o) => o.key === selected && o.status !== "removed");
  const typeLabel = (key: string) => model?.object_types.find((t) => t.key === key)?.label ?? key;
  const unitOf = (key: string) => model?.object_types.find((t) => t.key === key)?.size_unit ?? "";

  return (
    <group>
      <mesh rotation-x={-Math.PI / 2} position-y={0.2} onClick={onGround}>
        <planeGeometry args={[90_000, 90_000]} />
        <meshBasicMaterial visible={false} />
      </mesh>
      {types.map((t) => (
        <PlanTypeLayer
          key={t}
          meta={meta}
          type={t}
          list={plan.filter((o) => o.type === t)}
          emphasis={tool === t ? "strong" : tool === "select" ? "normal" : "dim"}
          interactive={handles(t)}
          onPick={pick}
        />
      ))}
      {active.map((o) => (
        <ActiveObject key={o.key} meta={meta} o={o} selected={o.key === selected} interactive={handles(o.type)} onPick={pick} />
      ))}
      {selectedObj ? (
        <SelectedLabel
          meta={meta}
          o={selectedObj}
          text={`${selectedObj.label || typeLabel(selectedObj.type)}, ${selectedObj.size.toLocaleString("en-US")} ${selectedObj.sizeUnit || unitOf(selectedObj.type)}`}
        />
      ) : null}
      {evaluation?.changed_cells?.features.length ? <ChangedCells meta={meta} cells={evaluation.changed_cells.features} /> : null}
      {evaluation?.relocations.flows.length ? <Flows meta={meta} flows={evaluation.relocations.flows} /> : null}
      {optimization ? (
        <>
          <Suitability grid={optimization.grid} visible={showHeat} />
          {optimization.candidates.map((c) => (
            <CandidateOutline key={c.rank} meta={meta} c={c} onApply={() => applyCandidate(c.geometry, objects)} />
          ))}
        </>
      ) : null}
    </group>
  );
}

/** Plan objects of one type: one merged fill for picking and one merged outline. */
function PlanTypeLayer({
  meta,
  type,
  list,
  emphasis,
  interactive,
  onPick,
}: {
  meta: CityMeta;
  type: string;
  list: SceneObject[];
  emphasis: "dim" | "normal" | "strong";
  interactive: boolean;
  onPick: (o: SceneObject, e: ThreeEvent<PointerEvent>) => void;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const { fill, starts, lines } = useMemo(() => {
    const geoms = list.map((o) => o.geometry);
    const { geometry, starts } = flatFill(meta, geoms, Y.plan);
    return { fill: geometry, starts, lines: outlineSegments(meta, geoms, Y.plan + 0.05) };
  }, [meta, list]);
  const color = typeStyle(type).color;
  const fillOpacity = { dim: 0.05, normal: 0.14, strong: 0.3 }[emphasis];
  const lineOpacity = { dim: 0.2, normal: 0.55, strong: 0.95 }[emphasis];
  const hovered = hover != null ? list[hover] : null;
  const hoverRings = useMemo(() => (hovered ? outlineRings(meta, hovered.geometry, Y.plan + 0.1) : []), [meta, hovered]);

  const owner = (e: ThreeEvent<PointerEvent | MouseEvent>) => (e.faceIndex == null ? null : ownerOf(starts, e.faceIndex));

  return (
    <group>
      <mesh
        geometry={fill}
        renderOrder={6}
        onPointerDown={(e) => {
          if (!interactive) return;
          const i = owner(e);
          if (i == null) return;
          e.stopPropagation();
          onPick(list[i], e);
        }}
        onClick={(e) => interactive && e.stopPropagation()}
        onPointerMove={(e) => {
          if (!interactive) return;
          const i = owner(e);
          if (i !== hover) setHover(i);
          setCursor("grab");
        }}
        onPointerOut={() => {
          setHover(null);
          setCursor("auto");
        }}
      >
        <meshBasicMaterial color={color} transparent opacity={fillOpacity} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
      </mesh>
      <lineSegments geometry={lines} renderOrder={7}>
        <lineBasicMaterial color={color} transparent opacity={lineOpacity} depthWrite={false} toneMapped={false} />
      </lineSegments>
      {interactive
        ? hoverRings.map((ring, i) => <Line key={i} points={ring} color={color} lineWidth={2.5} transparent opacity={0.95} renderOrder={8} />)
        : null}
    </group>
  );
}

const WALL_HEIGHT: Record<string, number> = { housing: 30, shelter: 20, solar_field: 8, park: 14, wetland: 10 };

/** A moved or placed object: lit footprint with a glow wall, and the dashed origin with an arrow. */
function ActiveObject({
  meta,
  o,
  selected,
  interactive,
  onPick,
}: {
  meta: CityMeta;
  o: SceneObject;
  selected: boolean;
  interactive: boolean;
  onPick: (o: SceneObject, e: ThreeEvent<PointerEvent>) => void;
}) {
  const color = typeStyle(o.type).color;
  const parts = useMemo(() => {
    const fill = flatFill(meta, [o.geometry], Y.active).geometry;
    const wall = extruded(meta, o.geometry, WALL_HEIGHT[o.type] ?? 8);
    const rings = outlineRings(meta, o.geometry, Y.active + 0.1);
    const origin = o.origin ? outlineRings(meta, o.origin, Y.origin) : [];
    const originFill = o.origin ? flatFill(meta, [o.origin], Y.origin - 0.05).geometry : null;
    let arrow: THREE.Vector3[] | null = null;
    if (o.origin) {
      const [a, b] = [centroid(o.origin), centroid(o.geometry)].map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
      const dist = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (dist > 50) {
        const h = Math.min(Math.max(dist * 0.2, 40), 600);
        const curve = new THREE.QuadraticBezierCurve3(
          new THREE.Vector3(a[0], 4, a[1]),
          new THREE.Vector3((a[0] + b[0]) / 2, h * 2, (a[1] + b[1]) / 2),
          new THREE.Vector3(b[0], 4, b[1]),
        );
        arrow = curve.getPoints(40);
      }
    }
    return { fill, wall, rings, origin, originFill, arrow };
  }, [meta, o.geometry, o.origin, o.type]);

  const wallMat = useRef<THREE.MeshBasicMaterial>(null);
  const arrowRef = useRef<Line2 | LineSegments2>(null);
  useFrame((state, dt) => {
    if (wallMat.current) wallMat.current.opacity = selected ? 0.22 + 0.1 * Math.sin(state.clock.elapsedTime * 3) : 0.16;
    if (arrowRef.current) arrowRef.current.material.dashOffset -= dt * 60;
  });

  const down = (e: ThreeEvent<PointerEvent>) => {
    if (!interactive) return;
    e.stopPropagation();
    onPick(o, e);
  };

  return (
    <group>
      {parts.originFill ? (
        <mesh geometry={parts.originFill} renderOrder={6}>
          <meshBasicMaterial color="#0f172a" transparent opacity={0.35} depthWrite={false} side={THREE.DoubleSide} />
        </mesh>
      ) : null}
      {parts.origin.map((ring, i) => (
        <Line key={`o${i}`} points={ring} color="#e2e8f0" lineWidth={1.6} dashed dashSize={18} gapSize={12} transparent opacity={0.85} depthTest={false} renderOrder={11} />
      ))}
      {parts.arrow ? (
        <Line ref={arrowRef} points={parts.arrow} color={color} lineWidth={2.2} dashed dashSize={30} gapSize={20} transparent opacity={0.9} renderOrder={9} />
      ) : null}
      <mesh
        geometry={parts.fill}
        renderOrder={7}
        onPointerDown={down}
        onClick={(e) => interactive && e.stopPropagation()}
        onPointerOver={() => interactive && setCursor("grab")}
        onPointerOut={() => setCursor("auto")}
      >
        <meshBasicMaterial color={color} transparent opacity={selected ? 0.5 : 0.38} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
      </mesh>
      <mesh geometry={parts.wall} renderOrder={8} onPointerDown={down} onClick={(e) => interactive && e.stopPropagation()}>
        <meshBasicMaterial ref={wallMat} color={color} transparent opacity={0.16} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
      </mesh>
      {parts.rings.map((ring, i) => (
        <Line key={i} points={ring} color={selected ? "#ffffff" : color} lineWidth={selected ? 3.5 : 2.5} transparent opacity={1} depthTest={false} renderOrder={11} />
      ))}
    </group>
  );
}

function SelectedLabel({ meta, o, text }: { meta: CityMeta; o: SceneObject; text: string }) {
  const [lon, lat] = centroid(o.geometry);
  const [x, z] = lonLatToWorld(meta, lon, lat);
  return (
    <Html position={[x, (WALL_HEIGHT[o.type] ?? 8) + 20, z]} center zIndexRange={[30, 0]} style={{ pointerEvents: "none" }}>
      <div className="rounded-md border border-white/15 bg-black/70 px-2 py-1 text-[11px] font-medium whitespace-nowrap text-white shadow-lg backdrop-blur">
        {text}
      </div>
    </Html>
  );
}

/** Cells whose use or residents the scenario changes, coloured by the use after it. */
function ChangedCells({ meta, cells }: { meta: CityMeta; cells: ChangedCell[] }) {
  const { fill, lines } = useMemo(() => {
    const geoms = cells.map((c) => c.geometry);
    const colors = cells.map((c) => new THREE.Color(USE_COLOR[c.properties.use_after] ?? USE_COLOR.other));
    return { fill: flatFill(meta, geoms, Y.cells, colors).geometry, lines: outlineSegments(meta, geoms, Y.cells + 0.05) };
  }, [meta, cells]);
  return (
    <group>
      <mesh geometry={fill} renderOrder={6}>
        <meshBasicMaterial vertexColors transparent opacity={0.45} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
      </mesh>
      <lineSegments geometry={lines} renderOrder={7}>
        <lineBasicMaterial color="#ffffff" transparent opacity={0.35} depthWrite={false} toneMapped={false} />
      </lineSegments>
    </group>
  );
}

/** Relocation flows as arcs from the cells residents leave to the cells they move to. */
function Flows({ meta, flows }: { meta: CityMeta; flows: Flow[] }) {
  const arcs = useMemo(() => {
    const max = Math.max(...flows.map((f) => f.residents), 1);
    const ranked = [...flows].sort((a, b) => b.residents - a.residents);
    return flows.map((f) => {
      const [x0, z0] = lonLatToWorld(meta, f.from[0], f.from[1]);
      const [x1, z1] = lonLatToWorld(meta, f.to[0], f.to[1]);
      const dist = Math.hypot(x1 - x0, z1 - z0);
      const h = Math.min(Math.max(dist * 0.12, 30), 350);
      const curve = new THREE.QuadraticBezierCurve3(
        new THREE.Vector3(x0, 3, z0),
        new THREE.Vector3((x0 + x1) / 2, h * 2, (z0 + z1) / 2),
        new THREE.Vector3(x1, 3, z1),
      );
      return {
        points: curve.getPoints(48),
        apex: curve.getPoint(0.5),
        end: new THREE.Vector3(x1, 3, z1),
        width: 1.5 + 4.5 * Math.sqrt(f.residents / max),
        residents: f.residents,
        labelled: ranked.indexOf(f) < 6,
      };
    });
  }, [meta, flows]);
  const refs = useRef<(Line2 | LineSegments2 | null)[]>([]);
  useFrame((_, dt) => {
    for (const l of refs.current) if (l) l.material.dashOffset -= dt * 120;
  });
  return (
    <group>
      {arcs.map((a, i) => (
        <group key={i}>
          <Line
            ref={(l) => {
              refs.current[i] = l;
            }}
            points={a.points}
            color="#fb923c"
            lineWidth={a.width}
            dashed
            dashSize={60}
            gapSize={30}
            transparent
            opacity={0.95}
            renderOrder={10}
          />
          <mesh position={a.end} rotation-x={-Math.PI / 2} renderOrder={10}>
            <ringGeometry args={[18, 30, 32]} />
            <meshBasicMaterial color="#fb923c" transparent opacity={0.9} depthWrite={false} toneMapped={false} />
          </mesh>
          {a.labelled ? (
            <Html position={a.apex} center zIndexRange={[25, 0]} style={{ pointerEvents: "none" }}>
              <div className="rounded border border-orange-300/30 bg-black/70 px-1.5 py-0.5 font-mono text-[10px] whitespace-nowrap text-orange-200">
                {a.residents.toLocaleString("en-US")} residents
              </div>
            </Html>
          ) : null}
        </group>
      ))}
    </group>
  );
}

/** The optimizer's suitability grid as a heat map; 0 (not allowed) stays clear. */
function Suitability({ grid, visible }: { grid: Grid; visible: boolean }) {
  const fade = useRef(0);
  const { material, size, centre } = useMemo(() => {
    const [x0, z0, x1, z1] = worldExtent(grid);
    const tex = new THREE.DataTexture(grid.values, grid.width, grid.height, THREE.RedFormat, THREE.UnsignedByteType);
    tex.magFilter = tex.minFilter = THREE.NearestFilter;
    tex.unpackAlignment = 1;
    tex.needsUpdate = true;
    const m = new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      toneMapped: false,
      uniforms: { uMask: { value: tex }, uExtent: { value: new THREE.Vector4(x0, z0, x1, z1) }, uFade: { value: 0 } },
      vertexShader: `
        varying vec3 vWorld;
        void main() {
          vec4 w = modelMatrix * vec4(position, 1.0);
          vWorld = w.xyz;
          gl_Position = projectionMatrix * viewMatrix * w;
        }`,
      fragmentShader: `
        uniform sampler2D uMask; uniform vec4 uExtent; uniform float uFade;
        varying vec3 vWorld;
        vec3 ramp(float t) {
          vec3 c0 = vec3(0.16, 0.05, 0.36), c1 = vec3(0.62, 0.12, 0.52), c2 = vec3(0.96, 0.42, 0.20), c3 = vec3(1.0, 0.92, 0.42);
          if (t < 0.33) return mix(c0, c1, t / 0.33);
          if (t < 0.66) return mix(c1, c2, (t - 0.33) / 0.33);
          return mix(c2, c3, (t - 0.66) / 0.34);
        }
        void main() {
          vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
          if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
          float b = texture2D(uMask, uv).r * 255.0;
          if (b < 0.5) discard;
          float t = clamp((b - 1.0) / 254.0, 0.0, 1.0);
          gl_FragColor = vec4(ramp(t), (0.35 + 0.35 * t) * uFade);
        }`,
    });
    return { material: m, size: [x1 - x0, z1 - z0] as [number, number], centre: [(x0 + x1) / 2, (z0 + z1) / 2] as [number, number] };
  }, [grid]);
  const mesh = useRef<THREE.Mesh>(null);
  useFrame((_, dt) => {
    fade.current += ((visible ? 1 : 0) - fade.current) * Math.min(1, dt * 3);
    material.uniforms.uFade.value = fade.current;
    if (mesh.current) mesh.current.visible = fade.current > 0.01;
  });
  return (
    <mesh ref={mesh} rotation-x={-Math.PI / 2} position={[centre[0], Y.heat, centre[1]]} material={material} renderOrder={5}>
      <planeGeometry args={size} />
    </mesh>
  );
}

/** One optimizer candidate: outline, rank label, click to apply. */
function CandidateOutline({ meta, c, onApply }: { meta: CityMeta; c: Candidate; onApply: () => void }) {
  const hoverRank = usePlanner((s) => s.hoverCandidate);
  const hot = hoverRank === c.rank;
  const { fill, rings, label } = useMemo(() => {
    const [lon, lat] = centroid(c.geometry);
    const [x, z] = lonLatToWorld(meta, lon, lat);
    return {
      fill: flatFill(meta, [c.geometry], Y.candidate).geometry,
      rings: outlineRings(meta, c.geometry, Y.candidate + 0.1),
      label: new THREE.Vector3(x, 30, z),
    };
  }, [meta, c.geometry]);
  const color = c.rank === 1 ? "#fde047" : "#f8fafc";
  return (
    <group>
      <mesh
        geometry={fill}
        renderOrder={9}
        onClick={(e) => {
          e.stopPropagation();
          onApply();
        }}
        onPointerOver={() => {
          setPlanner({ hoverCandidate: c.rank });
          setCursor("pointer");
        }}
        onPointerOut={() => {
          setPlanner({ hoverCandidate: null });
          setCursor("auto");
        }}
      >
        <meshBasicMaterial color={color} transparent opacity={hot ? 0.35 : 0.12} depthWrite={false} side={THREE.DoubleSide} toneMapped={false} />
      </mesh>
      {rings.map((ring, i) => (
        <Line key={i} points={ring} color={color} lineWidth={hot ? 4 : 2.5} transparent opacity={1} depthTest={false} renderOrder={11} />
      ))}
      <Html position={label} center zIndexRange={[28, 0]}>
        <button
          type="button"
          // DOM events from Html content bubble to the canvas wrapper, where R3F would read them as a ground click.
          onPointerDown={(e) => e.stopPropagation()}
          onPointerUp={(e) => e.stopPropagation()}
          onClick={(e) => {
            e.stopPropagation();
            onApply();
          }}
          onPointerEnter={() => setPlanner({ hoverCandidate: c.rank })}
          onPointerLeave={() => setPlanner({ hoverCandidate: null })}
          className="rounded-md border border-yellow-200/40 bg-black/75 px-1.5 py-0.5 font-mono text-[11px] whitespace-nowrap text-yellow-100 shadow-lg hover:bg-black/90"
        >
          #{c.rank} {formatScore(c.score)}
        </button>
      </Html>
    </group>
  );
}
