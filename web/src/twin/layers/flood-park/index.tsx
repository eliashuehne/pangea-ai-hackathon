import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { getLayer, type Feature } from "../../api";
import { shared } from "../../core/expose";
import type { Numbers } from "../../core/numbers";
import { smooth, twin, type Card } from "../../core/store";
import { e1Set } from "../../e1/code";
import { lonLatToWorld } from "../../frame";
import type { Geom } from "../../planner/api";
import { flatFill, outlineSegments, ownerOf } from "../../planner/geometry";
import { legend, legends } from "../../surface/legends";
import type { Picker } from "../../tour/engine";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

const LAYER = "features.utopia";
const PARK_NUMBER = "features.flood_park.area_km2";
const PARK_STAGES = new Set(["park_stage_1", "park_stage_2", "park_stage_3"]);

interface Stage {
  geometry: Geom;
  title: string;
  note: string;
  numbers: string[];
}

const NO_STAGES: Stage[] = [];

function parkStages(features: Feature[]): Stage[] {
  return features.flatMap(({ geometry, properties }) => {
    if (!PARK_STAGES.has(String(properties.kind))
      || (geometry.type !== "Polygon" && geometry.type !== "MultiPolygon")) return [];
    return [{
      geometry: geometry as Geom,
      title: String(properties.title ?? "Flood park"),
      note: String(properties.why_here ?? ""),
      numbers: Array.isArray(properties.numbers)
        ? properties.numbers.filter((id): id is string => typeof id === "string")
        : [],
    }];
  });
}

function stageCard(stage: Stage, numbers: Numbers): Card {
  return {
    kicker: "Valencia flood park",
    title: stage.title,
    note: stage.note,
    rows: stage.numbers.filter((id) => numbers.verified(id)).map((id) => ({
      label: id.endsWith(".area_km2") ? "Park area" : "Water volume at modeled river flood depth",
      number: id,
    })),
    source: "PangeAI river flood data and park boundaries checked with read_sites.",
  };
}

function drape(geometry: THREE.BufferGeometry, height: (x: number, z: number) => number, offset: number) {
  const positions = geometry.getAttribute("position");
  for (let i = 0; i < positions.count; i++) {
    positions.setY(i, height(positions.getX(i), positions.getZ(i)) + offset);
  }
  geometry.computeBoundingSphere();
}

function Scene({ project, meta, numbers, time }: LayerContext) {
  const { surfaceY } = useWorld();
  const hasPark = !!numbers.verified(PARK_NUMBER);
  const [loaded, setLoaded] = useState<{ project: string; stages: Stage[] }>();
  const stages = hasPark && loaded?.project === project ? loaded.stages : NO_STAGES;
  const group = useRef<THREE.Group>(null);
  const mesh = useRef<THREE.Mesh>(null);
  const fillMaterial = useRef<THREE.MeshBasicMaterial>(null);
  const edgeMaterial = useRef<THREE.LineBasicMaterial>(null);
  const appearance = e1Set(time);

  useEffect(() => {
    if (!hasPark) return;
    const controller = new AbortController();
    getLayer(project, LAYER, controller.signal).then(
      (layer) => {
        if (!controller.signal.aborted) setLoaded({ project, stages: parkStages(layer.features) });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) console.warn("Flood park layer unavailable", error);
      },
    );
    return () => controller.abort();
  }, [project, hasPark]);

  const surfaces = useMemo(() => {
    const geoms = stages.map((stage) => stage.geometry);
    const fill = flatFill(meta, geoms, 0);
    const outline = outlineSegments(meta, geoms, 0);
    drape(fill.geometry, surfaceY, 0.7);
    drape(outline, surfaceY, 1);
    return { fill, outline };
  }, [meta, stages, surfaceY]);

  useEffect(() => () => {
    surfaces.fill.geometry.dispose();
    surfaces.outline.dispose();
  }, [surfaces]);

  useEffect(() => {
    if (!stages.length) return;
    const ray = new THREE.Raycaster();
    const pick: Picker = ({ longitude, latitude }) => {
      if (!mesh.current || twin.get().plan < 0.5) return null;
      const [x, z] = lonLatToWorld(meta, longitude, latitude);
      ray.ray.origin.set(x, surfaceY(x, z) + 1000, z);
      ray.ray.direction.set(0, -1, 0);
      const hit = ray.intersectObject(mesh.current)[0];
      if (hit?.faceIndex == null) return null;
      return stageCard(stages[ownerOf(surfaces.fill.starts, hit.faceIndex)], numbers);
    };
    const pickers = (shared.pickers ??= {}) as Record<string, Picker>;
    pickers["flood-park"] = pick;
    const removeLegend = legends.set("flood-park", () => twin.get().mode === "plan"
      ? legend("Flood park", ["The Turia park stages follow the toolkit’s river flood extents. Click a stage to read its evidence."])
      : "", ["flood-park"], "plan");
    return () => {
      if (pickers["flood-park"] === pick) delete pickers["flood-park"];
      removeLegend();
    };
  }, [meta, numbers, stages, surfaceY, surfaces]);

  useFrame(() => {
    const alpha = smooth(twin.get().plan);
    if (group.current) group.current.visible = alpha > 0;
    if (fillMaterial.current) fillMaterial.current.opacity = alpha * 0.32;
    if (edgeMaterial.current) edgeMaterial.current.opacity = alpha * appearance.plan.edge.alpha;
  });

  function selectStage(event: ThreeEvent<MouseEvent>) {
    if (event.faceIndex == null || twin.get().plan < 0.5) return;
    const stage = stages[ownerOf(surfaces.fill.starts, event.faceIndex)];
    if (!stage) return;
    event.stopPropagation();
    twin.select(stageCard(stage, numbers));
  }

  if (!stages.length) return null;
  return (
    <group ref={group} visible={false}>
      <mesh ref={mesh} geometry={surfaces.fill.geometry} renderOrder={5} onClick={selectStage}>
        <meshBasicMaterial ref={fillMaterial} color={appearance.hue.plan} transparent depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
      <lineSegments geometry={surfaces.outline} renderOrder={6} raycast={() => null}>
        <lineBasicMaterial ref={edgeMaterial} color={appearance.hue.plan} transparent depthWrite={false} depthTest={false} />
      </lineSegments>
    </group>
  );
}

const layer: LayerDef = { id: "flood-park", order: 31, Scene };
export default layer;
