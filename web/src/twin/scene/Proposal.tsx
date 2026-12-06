import { Line } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { CityMeta, FeatureCollection } from "../api";
import { lonLatToWorld } from "../frame";
import { MODEL, MODEL_PLAN } from "../look";
import { useWorld } from "../world/context";

type Ring = [number, number][];

function rings(fc: FeatureCollection): { ring: Ring; props: Record<string, unknown> }[] {
  const out: { ring: Ring; props: Record<string, unknown> }[] = [];
  for (const f of fc.features) {
    const g = f.geometry;
    const polys = g.type === "Polygon" ? [g.coordinates as Ring[]] : g.type === "MultiPolygon" ? (g.coordinates as Ring[][]) : [];
    for (const poly of polys) out.push({ ring: poly[0], props: f.properties });
  }
  return out;
}

/**
 * Plan layers from the API: housing districts as lit outlines and tinted ground, freed land as new green.
 * With `share` (a function that returns the plan share from 0 to 1) the layers fade in and out with it;
 * without it they switch with `visible`.
 */
export function Proposal({ meta, districts, freed, visible, share }: { meta: CityMeta; districts?: FeatureCollection; freed?: FeatureCollection; visible: boolean; share?: () => number }) {
  const world = useWorld();
  const group = useRef<THREE.Group>(null);
  const freedMat = useRef<THREE.MeshStandardMaterial>(null);
  const districtMat = useRef<THREE.MeshStandardMaterial>(null);
  const lines = useRef<THREE.Group>(null);
  const freedOpacity = world.terrain ? 0.55 : 0.75;
  const districtOpacity = MODEL ? 0.3 : 0.28;
  useFrame(() => {
    if (!share || !group.current) return;
    const t = Math.max(0, Math.min(1, share()));
    const k = t * t * (3 - 2 * t);
    group.current.visible = k > 0.001;
    if (freedMat.current) freedMat.current.opacity = freedOpacity * k;
    if (districtMat.current) districtMat.current.opacity = districtOpacity * k;
    if (lines.current) {
      for (const line of lines.current.children) {
        const m = (line as THREE.Mesh).material as THREE.Material | undefined;
        if (m) m.opacity = 0.9 * k;
      }
    }
  });
  const shapes = useMemo(() => {
    const build = (fc: FeatureCollection | undefined) =>
      fc
        ? rings(fc).map(({ ring, props }) => {
            const pts = ring.map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
            // ShapeGeometry lies in XY; rotating by -90 degrees about X maps y to -z, so use -z here.
            const shape = new THREE.Shape(pts.map(([x, z]) => new THREE.Vector2(x, -z)));
            return { shape, line: pts.map(([x, z]) => new THREE.Vector3(x, world.surfaceY(x, z) + 0.6, z)), props };
          })
        : [];
    return { districts: build(districts), freed: build(freed) };
  }, [meta, districts, freed, world]);

  const districtGeo = useMemo(() => new THREE.ShapeGeometry(shapes.districts.map((s) => s.shape)), [shapes]);
  const freedGeo = useMemo(() => new THREE.ShapeGeometry(shapes.freed.map((s) => s.shape)), [shapes]);

  return (
    <group ref={group} visible={share ? false : visible}>
      <mesh geometry={freedGeo} rotation-x={-Math.PI / 2} position-y={0.45} renderOrder={4}>
        <meshStandardMaterial ref={freedMat} color={MODEL ? MODEL_PLAN.freed : "#5f9e4a"} transparent opacity={freedOpacity} roughness={0.9} depthWrite={false} depthTest={!world.terrain} polygonOffset polygonOffsetFactor={-4} />
      </mesh>
      <mesh geometry={districtGeo} rotation-x={-Math.PI / 2} position-y={0.5} renderOrder={4}>
        <meshStandardMaterial ref={districtMat} color={MODEL ? MODEL_PLAN.district : "#38d0c0"} emissive={MODEL ? "#000000" : "#1aa89a"} emissiveIntensity={MODEL ? 0 : 0.35} transparent opacity={districtOpacity} depthWrite={false} depthTest={!world.terrain} polygonOffset polygonOffsetFactor={-4} />
      </mesh>
      <group ref={lines}>
        {shapes.districts.map((s, i) => (
          <Line key={i} points={s.line} color={MODEL ? MODEL_PLAN.outline : "#7fffee"} lineWidth={2} transparent opacity={0.9} />
        ))}
      </group>
    </group>
  );
}
