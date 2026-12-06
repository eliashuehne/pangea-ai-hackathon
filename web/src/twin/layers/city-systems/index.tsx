import { useFrame, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { getLayer, type CityMeta, type Feature } from "../../api";
import { shared } from "../../core/expose";
import type { Numbers } from "../../core/numbers";
import { twin, type Card } from "../../core/store";
import { e1Set, type TimeOfDay } from "../../e1/code";
import { lonLatToWorld } from "../../frame";
import type { Geom } from "../../planner/api";
import { flatFill } from "../../planner/geometry";
import { legend, legends } from "../../surface/legends";
import type { Picker } from "../../tour/engine";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

type Position = [number, number];
type System = "power" | "shade" | "shelters" | "transit";

interface Site {
  category: System;
  feature: Feature;
  coords: Position[][];
}

const TYPE: Record<string, { category: System; label: string }> = {
  ground_pv: { category: "power", label: "Ground solar" },
  rooftop_pv: { category: "power", label: "Rooftop solar" },
  tree_row: { category: "shade", label: "Street trees" },
  wetland: { category: "shade", label: "Wetland" },
  existing_building: { category: "shelters", label: "Shelter" },
  new_shelter: { category: "shelters", label: "New shelter" },
  cool_refuge: { category: "shelters", label: "Cool refuge" },
  crossing: { category: "transit", label: "Checked transit crossing candidate" },
};

const CATEGORIES: System[] = ["power", "shade", "shelters", "transit"];
const WIDTH = { power: 0, shade: 8, shelters: 24, transit: 14 };
const NO_FEATURES: Feature[] = [];

function sitesOf(features: Feature[]): Site[] {
  return features.flatMap((feature) => {
    const type = TYPE[String(feature.properties.kind)];
    if (!type || feature.properties.verified !== true || typeof feature.properties.receipt !== "string") return [];
    const { geometry } = feature;
    let coords: Position[][] = [];
    if (geometry.type === "Point") coords = [[geometry.coordinates as Position]];
    if (geometry.type === "LineString") coords = [geometry.coordinates as Position[]];
    if (geometry.type === "MultiLineString") coords = geometry.coordinates as Position[][];
    return [{ category: type.category, feature, coords }];
  });
}

interface SystemCard extends Card {
  shelterId?: string;
}

function siteCard(site: Site, numbers: Numbers): SystemCard {
  const p = site.feature.properties;
  const title = TYPE[String(p.kind)].label;
  const id = site.category === "shelters" ? p.shelter_id ?? p.id : undefined;
  const shelterId = typeof id === "string" ? id : undefined;
  const propertyNumbers = Array.isArray(p.numbers)
    ? p.numbers.filter((n): n is string => typeof n === "string")
    : [];
  const refuge = p.kind === "cool_refuge";
  const shelterNumbers = shelterId ? [
    [refuge ? "Shelter catchment" : "Residents served", "residents"],
    [refuge ? "Longest shelter walk" : "Longest walk", "walk_max_m"],
    [refuge ? "Shelter floor area" : "Floor area", "floor_area_m2"],
  ].map(([label, field]) => ({ label, number: `shelters.${shelterId.toLowerCase().replaceAll("-", "")}.${field}` })) : [];
  const receipt = typeof p.receipt === "string" ? p.receipt : null;
  return {
    kicker: title,
    title: String(p.title || p.name || `${title} ${p.id ?? ""}`).trim(),
    note: typeof p.text === "string" ? p.text : undefined,
    shelterId,
    rows: [
      ...shelterNumbers.filter(({ number }) => numbers.verified(number)),
      ...propertyNumbers.flatMap((number) => {
        const entry = numbers.verified(number);
        return entry ? [{ label: entry.text, number }] : [];
      }),
      { label: "Toolkit siting check", value: "Passed", receipt },
    ],
    source: "Valencia systems layer and logged PangeAI read_sites results.",
  };
}

function geometryFor(sites: Site[], meta: CityMeta, surfaceY: (x: number, z: number) => number) {
  const positions: number[] = [];
  const owners: Site[] = [];
  function triangle(site: Site, a: Position, b: Position, c: Position) {
    for (const [x, z] of [a, b, c]) positions.push(x, surfaceY(x, z) + 1.2, z);
    owners.push(site);
  }
  function quad(site: Site, a: Position, b: Position, c: Position, d: Position) {
    triangle(site, a, b, c);
    triangle(site, a, c, d);
  }
  for (const site of sites) {
    const shape = site.feature.geometry;
    if (shape.type === "Polygon" || shape.type === "MultiPolygon") {
      const { geometry } = flatFill(meta, [shape as Geom], 0);
      const attr = geometry.getAttribute("position");
      for (let i = 0; i < attr.count; i += 3) {
        triangle(site, [attr.getX(i), attr.getZ(i)], [attr.getX(i + 1), attr.getZ(i + 1)], [attr.getX(i + 2), attr.getZ(i + 2)]);
      }
      geometry.dispose();
    }
    const radius = WIDTH[site.category] / 2;
    for (const path of site.coords) {
      const points = path.map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
      if (shape.type === "Point" && points[0]) {
        const [x, z] = points[0];
        quad(site, [x - radius, z], [x, z - radius], [x + radius, z], [x, z + radius]);
      }
      for (let i = 1; i < points.length; i++) {
        const [x0, z0] = points[i - 1];
        const [x1, z1] = points[i];
        const length = Math.hypot(x1 - x0, z1 - z0);
        if (!length) continue;
        const dx = (z1 - z0) * radius / length;
        const dz = (x0 - x1) * radius / length;
        quad(site, [x0 - dx, z0 - dz], [x1 - dx, z1 - dz], [x1 + dx, z1 + dz], [x0 + dx, z0 + dz]);
      }
    }
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  if (positions.length) geometry.computeBoundingSphere();
  return { geometry, owners };
}

function systemOn(category: System) {
  const { mode, on, plan } = twin.get();
  if (mode !== "plan" || plan < 0.5) return false;
  if (category === "power") return !!on.substations;
  if (category === "shade" || category === "shelters") return !!on.heat;
  return !!on.growth_strike;
}

function colorFor(category: System, time: TimeOfDay): string {
  if (category === "power") return time === "night" ? "#aab6c8" : "#3e4e68";
  const { hue } = e1Set(time);
  return category === "transit" ? hue.network : hue.plan;
}

function Scene({ project, meta, numbers, time }: LayerContext) {
  const { surfaceY } = useWorld();
  const hasSites = !!numbers.verified("shelters.sites.count");
  const [loaded, setLoaded] = useState<{ project: string; features: Feature[] }>();
  const features = hasSites && loaded?.project === project ? loaded.features : NO_FEATURES;
  const [loadedRoutes, setLoadedRoutes] = useState<{ project: string; features: Feature[] }>();
  const routes = loadedRoutes?.project === project ? loadedRoutes.features : NO_FEATURES;
  const meshes = useRef<Partial<Record<System, THREE.Mesh | null>>>({});
  const routesMesh = useRef<THREE.LineSegments>(null);
  const [shelterId, setShelterId] = useState<string>();
  const sites = useMemo(() => sitesOf(features), [features]);
  const routeLines = useMemo(() => {
    const positions: number[] = [];
    if (typeof shelterId === "string") {
      for (const { geometry, properties } of routes) {
        if (properties.shelter !== shelterId || geometry.type !== "LineString") continue;
        const points = (geometry.coordinates as Position[]).map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
        for (let i = 1; i < points.length; i++) {
          for (const [x, z] of [points[i - 1], points[i]]) positions.push(x, surfaceY(x, z) + 1.5, z);
        }
      }
    }
    return new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  }, [meta, routes, shelterId, surfaceY]);
  useEffect(() => () => routeLines.dispose(), [routeLines]);

  useEffect(() => {
    if (!hasSites) return;
    const controller = new AbortController();
    getLayer(project, "systems.shelter_routes", controller.signal).then(
      (layer) => {
        if (!controller.signal.aborted) setLoadedRoutes({ project, features: layer.features });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) console.warn("Shelter walks unavailable", error);
      },
    );
    return () => controller.abort();
  }, [hasSites, project]);

  const layers = useMemo(() => {
    return CATEGORIES.map((category) => ({
      category,
      ...geometryFor(sites.filter((site) => site.category === category), meta, surfaceY),
    }));
  }, [sites, meta, surfaceY]);

  useEffect(() => {
    if (!hasSites) return;
    const controller = new AbortController();
    getLayer(project, "systems.sites", controller.signal).then(
      (layer) => {
        if (!controller.signal.aborted) setLoaded({ project, features: layer.features });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) console.warn("City systems layer unavailable", error);
      },
    );
    return () => controller.abort();
  }, [project, hasSites]);

  useEffect(() => () => layers.forEach(({ geometry }) => geometry.dispose()), [layers]);
  useEffect(() => {
    if (!features.length) return;
    const pickers = (shared.pickers ??= {}) as Record<string, Picker>;
    const ray = new THREE.Raycaster();
    const pick: Picker = ({ longitude, latitude }) => {
      const [x, z] = lonLatToWorld(meta, longitude, latitude);
      ray.ray.origin.set(x, surfaceY(x, z) + 1000, z);
      ray.ray.direction.set(0, -1, 0);
      for (const { category, owners } of [...layers].reverse()) {
        const mesh = meshes.current[category];
        if (!mesh || !systemOn(category)) continue;
        const hit = ray.intersectObject(mesh)[0];
        if (hit?.faceIndex != null) {
          const card = siteCard(owners[hit.faceIndex], numbers);
          setShelterId(card.shelterId);
          return card;
        }
      }
    };
    pickers.systems = pick;
    const removeLegend = legends.set("checked-systems", () => CATEGORIES.some(systemOn)
      ? legend("Checked city systems", ["The plan draws solar sites with Substations, shade and shelters with Extreme heat, and checked crossing candidates with Network after the worst case. Select a shelter to see example walks."])
      : "", ["checked-systems"], "plan");
    return () => {
      if (pickers.systems === pick) delete pickers.systems;
      removeLegend();
    };
  }, [features, layers, meta, numbers, surfaceY]);

  useFrame(() => {
    if (routesMesh.current) {
      const selected = twin.get().selection as SystemCard | null;
      routesMesh.current.visible = systemOn("shelters") && selected?.shelterId === shelterId;
    }
    for (const category of CATEGORIES) {
      const mesh = meshes.current[category];
      if (mesh) mesh.visible = systemOn(category);
    }
  });

  return (
    <>
      {routeLines.getAttribute("position").count > 0 && (
        <lineSegments ref={routesMesh} geometry={routeLines} renderOrder={9} raycast={() => null} visible={false}>
          <lineBasicMaterial color={e1Set(time).hue.network} depthTest={false} depthWrite={false} />
        </lineSegments>
      )}
      {layers.filter(({ owners }) => owners.length > 0).map(({ category, geometry, owners }) => (
        <mesh
          key={category}
          ref={(mesh) => { meshes.current[category] = mesh; }}
          geometry={geometry}
          renderOrder={category === "shelters" ? 8 : 7}
          visible={false}
          onClick={(event: ThreeEvent<MouseEvent>) => {
            if (event.faceIndex == null || !systemOn(category)) return;
            event.stopPropagation();
            const card = siteCard(owners[event.faceIndex], numbers);
            setShelterId(card.shelterId);
            twin.select(card);
          }}
        >
          <meshBasicMaterial color={colorFor(category, time)} transparent opacity={0.8} depthTest={false} depthWrite={false} side={THREE.DoubleSide} />
        </mesh>
      ))}
    </>
  );
}

const layer: LayerDef = { id: "city-systems", order: 40, Scene };
export default layer;
