import { useEffect, useMemo, useState } from "react";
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
 * Plan layers from the API: housing districts as a batched line-segments outline
 * and tinted ground, freed land as new green. Built lazily on first display.
 */
export function Proposal({ meta, districts, freed, visible }: { meta: CityMeta; districts?: FeatureCollection; freed?: FeatureCollection; visible: boolean }) {
  const world = useWorld();
  const [activated, setActivated] = useState(visible);
  useEffect(() => {
    if (visible && !activated) setActivated(true);
  }, [visible, activated]);

  const { districtGeo, freedGeo, outlineGeo } = useMemo(() => {
    if (!activated) {
      return { districtGeo: null, freedGeo: null, outlineGeo: null };
    }
    const buildShapes = (fc: FeatureCollection | undefined) =>
      fc
        ? rings(fc).map(({ ring }) => {
            const pts = ring.map(([lon, lat]) => lonLatToWorld(meta, lon, lat));
            // ShapeGeometry lies in XY; rotating by -90 degrees about X maps y to -z, so use -z here.
            return {
              shape: new THREE.Shape(pts.map(([x, z]) => new THREE.Vector2(x, -z))),
              pts,
            };
          })
        : [];

    const dList = buildShapes(districts);
    const fList = buildShapes(freed);

    const dGeo = new THREE.ShapeGeometry(dList.map((s) => s.shape));
    const frGeo = new THREE.ShapeGeometry(fList.map((s) => s.shape));

    // Merge all district outlines into one LineSegments draw call.
    const segCoords: number[] = [];
    for (const { pts } of dList) {
      for (let i = 0; i < pts.length - 1; i++) {
        const [x0, z0] = pts[i];
        const [x1, z1] = pts[i + 1];
        segCoords.push(x0, world.surfaceY(x0, z0) + 0.6, z0, x1, world.surfaceY(x1, z1) + 0.6, z1);
      }
    }
    const oGeo = new THREE.BufferGeometry();
    oGeo.setAttribute("position", new THREE.Float32BufferAttribute(segCoords, 3));

    return { districtGeo: dGeo, freedGeo: frGeo, outlineGeo: oGeo };
  }, [activated, meta, districts, freed, world]);

  useEffect(() => {
    return () => {
      districtGeo?.dispose();
      freedGeo?.dispose();
      outlineGeo?.dispose();
    };
  }, [districtGeo, freedGeo, outlineGeo]);

  if (!activated || !districtGeo || !freedGeo || !outlineGeo) return null;

  return (
    <group visible={visible}>
      <mesh geometry={freedGeo} rotation-x={-Math.PI / 2} position-y={0.45} renderOrder={4}>
        <meshStandardMaterial color={MODEL ? MODEL_PLAN.freed : "#5f9e4a"} transparent opacity={world.terrain ? 0.55 : 0.75} roughness={0.9} depthWrite={false} depthTest={!world.terrain} polygonOffset polygonOffsetFactor={-4} />
      </mesh>
      <mesh geometry={districtGeo} rotation-x={-Math.PI / 2} position-y={0.5} renderOrder={4}>
        <meshStandardMaterial color={MODEL ? MODEL_PLAN.district : "#38d0c0"} emissive={MODEL ? "#000000" : "#1aa89a"} emissiveIntensity={MODEL ? 0 : 0.35} transparent opacity={MODEL ? 0.3 : 0.28} depthWrite={false} depthTest={!world.terrain} polygonOffset polygonOffsetFactor={-4} />
      </mesh>
      <lineSegments geometry={outlineGeo} renderOrder={5}>
        <lineBasicMaterial color={MODEL ? MODEL_PLAN.outline : "#7fffee"} transparent opacity={0.9} />
      </lineSegments>
    </group>
  );
}
