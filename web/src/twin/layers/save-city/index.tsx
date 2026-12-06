import { Line } from "@react-three/drei";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/app/api/client";
import { useEffect, useMemo } from "react";
import { DoubleSide, type Vector3Tuple } from "three";
import type { SaveCityScene } from "@/app/api/saveCity";
import { twin } from "../../core/store";
import { e1Set } from "../../e1/code";
import { lonLatToWorld } from "../../frame";
import type { Geom, Ring } from "../../planner/api";
import { flatFill } from "../../planner/geometry";
import { changeMode, sceneEvidence, useCityChanges } from "../../tour/saveCity";
import { useTourState } from "../../tour/tours";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

type Coordinate = [number, number];
type Ground = (x: number, z: number) => number;

const valid = (point: unknown): point is Coordinate =>
  Array.isArray(point) && point.length >= 2 && Number.isFinite(point[0]) && Number.isFinite(point[1])
  && Math.abs(point[0]) <= 180 && Math.abs(point[1]) <= 90;

const positions = (value: unknown, count: number): Ring | null =>
  Array.isArray(value) && value.length >= count && value.every(valid) ? value : null;

function overlayOf(scene: SaveCityScene, meta: LayerContext["meta"], ground: Ground) {
  const polygons: Geom[] = [];
  const lines: Vector3Tuple[] = [];
  const origins: Vector3Tuple[] = [];
  const points: Vector3Tuple[] = [];
  const world = ([lon, lat]: Coordinate): Vector3Tuple => {
    const [x, z] = lonLatToWorld(meta, lon, lat);
    return [x, ground(x, z) + 3, z];
  };
  const addLine = (raw: unknown, into = lines, closed = false) => {
    const coordinates = positions(raw, closed ? 3 : 2);
    if (!coordinates) return;
    const path = coordinates.map(world);
    if (closed) path.push(path[0]);
    for (let i = 1; i < path.length; i++) into.push(path[i - 1], path[i]);
  };
  const addPolygon = (raw: unknown, origin: boolean) => {
    if (!Array.isArray(raw) || !raw.length) return;
    const rings = raw.map((ring) => positions(ring, 3));
    if (!rings.every((ring): ring is Ring => ring !== null)) return;
    if (!origin) polygons.push({ type: "Polygon", coordinates: rings });
    for (const ring of rings) addLine(ring, origin ? origins : lines, true);
  };
  const addPoint = (raw: unknown) => {
    if (valid(raw)) points.push(world(raw));
  };

  for (const { geometry, properties } of scene.features.features) {
    if (!geometry) continue;
    const { type, coordinates } = geometry;
    const origin = properties?.action === "move_from";
    switch (type) {
      case "Point": addPoint(coordinates); break;
      case "MultiPoint": if (Array.isArray(coordinates)) coordinates.forEach(addPoint); break;
      case "LineString": addLine(coordinates, origin ? origins : lines); break;
      case "MultiLineString": if (Array.isArray(coordinates)) coordinates.forEach((line) => addLine(line, origin ? origins : lines)); break;
      case "Polygon": addPolygon(coordinates, origin); break;
      case "MultiPolygon": if (Array.isArray(coordinates)) coordinates.forEach((polygon) => addPolygon(polygon, origin)); break;
    }
  }

  const fill = polygons.length ? flatFill(meta, polygons, 2).geometry : null;
  if (fill) {
    const positions = fill.attributes.position;
    for (let index = 0; index < positions.count; index++) positions.setY(index, ground(positions.getX(index), positions.getZ(index)) + 2);
    positions.needsUpdate = true;
    fill.computeBoundingSphere();
  }
  return { fill, lines, origins, points };
}

const PROPOSAL_LAYERS = new Set(["housing", "roads", "transmission", "parks"]);

export function ChangeGeometry({ scene, project, meta, time, focused, commit, reason }: {
  scene: SaveCityScene;
  project: string;
  meta: LayerContext["meta"];
  time: LayerContext["time"];
  focused: boolean;
  commit?: string;
  reason?: string;
}) {
  const { surfaceY } = useWorld();
  const key = `save-city.${scene.id}`;
  const stored = useQuery({
    queryKey: ["projects", project, "proposal-layer", commit, key],
    queryFn: ({ signal }) => api.getStateLayer(project, key, commit!, signal),
    enabled: !!commit && PROPOSAL_LAYERS.has(scene.id),
    staleTime: Infinity,
  }).data;
  const features = stored?.type === "FeatureCollection" && stored.features.length ? stored : scene.features;
  const { fill, lines, origins, points } = useMemo(() => overlayOf({ ...scene, features }, meta, surfaceY), [scene, features, meta, surfaceY]);
  useEffect(() => () => fill?.dispose(), [fill]);
  const appearance = e1Set(time);
  const select = () => twin.select(sceneEvidence(scene, reason));

  return (
    <group>
      {fill ? (
        <mesh geometry={fill} renderOrder={12} onClick={(event) => { event.stopPropagation(); select(); }}>
          <meshBasicMaterial color={appearance.hue.plan} transparent opacity={focused ? 0.52 : 0.26} polygonOffset polygonOffsetFactor={-1} side={DoubleSide} depthWrite={false} />
        </mesh>
      ) : null}
      {lines.length ? (
        <Line points={lines} segments color={appearance.hue.plan} lineWidth={focused ? 4 : 2.5} transparent depthTest={false} depthWrite={false} renderOrder={13}
          onClick={(event) => { event.stopPropagation(); select(); }} />
      ) : null}
      {origins.length ? (
        <Line points={origins} segments color={appearance.plan.ghost.color} lineWidth={2} transparent depthTest={false} depthWrite={false} renderOrder={13} />
      ) : null}
      {points.map(([x, y, z], index) => (
        <mesh key={index} position={[x, y + 9, z]} renderOrder={13} onClick={(event) => { event.stopPropagation(); select(); }}>
          <cylinderGeometry args={[10, 10, 20, 10]} />
          <meshBasicMaterial color={appearance.hue.plan} transparent depthTest={false} depthWrite={false} />
        </mesh>
      ))}
    </group>
  );
}

function Proposal({ changes, meta, time }: Pick<LayerContext, "meta" | "time"> & { changes: NonNullable<ReturnType<typeof useCityChanges>> }) {
  const state = useTourState(changes.tour);
  if (changeMode(changes, state) !== "plan") return null;
  const focused = changes.scenes.findIndex((scene) => scene.id === state.scene);
  const fullPlan = changes.comparison === "plan" || (state.holding && focused === changes.scenes.length - 1);
  const end = fullPlan ? changes.scenes.length : focused + (state.caption?.step != null ? 1 : 0);
  return changes.scenes.slice(0, end)
    .filter((scene) => scene.mode !== "today" && scene.features.features.length)
    .map((scene) => (
      <ChangeGeometry key={scene.id} scene={scene} project={changes.project} meta={meta} time={time} focused={scene.id === state.scene}
        commit={fullPlan ? changes.commit : undefined} reason={changes.reasons[scene.id]} />
    ));
}

function Scene({ project, meta, time }: LayerContext) {
  const changes = useCityChanges(project);
  return changes ? <Proposal key={changes.commit} changes={changes} meta={meta} time={time} /> : null;
}

const layer: LayerDef = { id: "save-city", order: 45, Scene };
export default layer;
