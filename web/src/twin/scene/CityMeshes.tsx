import { useEffect, useMemo } from "react";
import * as THREE from "three";
import type { MeshArrays } from "../geometry.worker";
import { createBuildingDepthMaterial, createBuildingMaterial, createRoadGlowMaterial, createRoadMaterial } from "../materials";
import type { Photo } from "./Ground";

function toGeometry(m: MeshArrays): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(m.position, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(m.normal, 3));
  g.setAttribute("color", new THREE.BufferAttribute(m.color, 3));
  g.setAttribute("extra", new THREE.BufferAttribute(m.extra, 4));
  if (m.anchor) g.setAttribute("anchor", new THREE.BufferAttribute(m.anchor, 2));
  g.setIndex(new THREE.BufferAttribute(m.index, 1));
  g.boundingSphere = new THREE.Sphere(new THREE.Vector3(m.center[0], 20, m.center[1]), m.radius);
  return g;
}

export function Buildings({
  tiles,
  photos = [],
  shadows = true,
}: {
  tiles: MeshArrays[];
  photos?: Photo[];
  shadows?: boolean;
}) {
  const material = useMemo(() => createBuildingMaterial(photos), [photos]);
  // The shadow pass has its own material; it lowers the same buildings, so a removed building casts no shadow.
  const depthMaterial = useMemo(createBuildingDepthMaterial, []);
  const geometries = useMemo(() => tiles.map(toGeometry), [tiles]);

  useEffect(() => () => material.dispose(), [material]);
  useEffect(() => () => depthMaterial.dispose(), [depthMaterial]);
  useEffect(() => () => geometries.forEach((g) => g.dispose()), [geometries]);

  return (
    <group>
      {geometries.map((g, i) => (
        <mesh key={i} geometry={g} material={material} customDepthMaterial={depthMaterial} castShadow={shadows} receiveShadow={shadows} />
      ))}
    </group>
  );
}

/** Road ribbons: asphalt with markings, or (glowOnly) just the night street lamps over an aerial photo. */
export function Roads({
  meshes,
  glowOnly = false,
  shadows = true,
}: {
  meshes: MeshArrays[];
  glowOnly?: boolean;
  shadows?: boolean;
}) {
  const material = useMemo(() => (glowOnly ? createRoadGlowMaterial() : createRoadMaterial()), [glowOnly]);
  const geometries = useMemo(() => meshes.map(toGeometry), [meshes]);

  useEffect(() => () => material.dispose(), [material]);
  useEffect(() => () => geometries.forEach((g) => g.dispose()), [geometries]);

  return (
    <group>
      {geometries.map((g, i) => (
        <mesh key={i} geometry={g} material={material} receiveShadow={shadows && !glowOnly} renderOrder={1} />
      ))}
    </group>
  );
}
