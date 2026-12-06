// Freed land as flattening shapes for the photoreal tiles (Twin.tsx, RealCity). Moved out of the earlier
// scene/Proposal.tsx, which the plan layer (layers/plan/) replaced.

import * as THREE from "three";
import type { CityMeta, FeatureCollection, Grid } from "../api";
import { curvatureDrop, lonLatToWorld } from "../frame";
import { gridSampler } from "./textures";

type Ring = [number, number][];


/**
 * Freed land as flattening shapes for the photoreal tiles: one flat mesh per polygon (holes kept),
 * each vertex at the ground height of the elevation grid, lowered by the curvature of the globe.
 * The moved-out buildings inside are pressed onto this surface and disappear. `shift` is the
 * height the tiles are moved by (GoogleTiles), so the shapes stay on their ground.
 */
export function freedLandShapes(meta: CityMeta, freed: FeatureCollection, elevation: Grid, anchor: { x: number; z: number }, shift = 0): THREE.Mesh[] {
  const ground = gridSampler(elevation, 0);
  const out: THREE.Mesh[] = [];
  for (const f of freed.features) {
    const g = f.geometry;
    const polys = g.type === "Polygon" ? [g.coordinates as Ring[]] : g.type === "MultiPolygon" ? (g.coordinates as Ring[][]) : [];
    for (const poly of polys) {
      const toV2 = (ring: Ring) => ring.map(([lon, lat]) => {
        const [x, z] = lonLatToWorld(meta, lon, lat);
        return new THREE.Vector2(x, z);
      });
      const shape = new THREE.Shape(toV2(poly[0]));
      shape.holes = poly.slice(1).map((r) => new THREE.Path(toV2(r)));
      const geo = new THREE.ShapeGeometry(shape);
      const pos = geo.attributes.position as THREE.BufferAttribute;
      for (let i = 0; i < pos.count; i++) {
        const x = pos.getX(i), z = pos.getY(i);
        pos.setXYZ(i, x, ground(x, z) - curvatureDrop(x - anchor.x, z - anchor.z) - 0.3 + shift, z);
      }
      geo.deleteAttribute("normal");
      geo.deleteAttribute("uv");
      geo.computeBoundingSphere();
      out.push(new THREE.Mesh(geo));
    }
  }
  return out;
}
