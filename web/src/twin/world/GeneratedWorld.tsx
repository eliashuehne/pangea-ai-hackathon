import type * as THREE from "three";
import type { CityTrees, Grid } from "../api";
import type { MeshArrays } from "../geometry.worker";
import type { TimeOfDay } from "../scene/Atmosphere";
import { Buildings, Roads } from "../scene/CityMeshes";
import { Ground, type Photo } from "../scene/Ground";
import { Trees } from "../scene/Trees";
import { Sea } from "../scene/Water";

export interface GeneratedWorldProps {
  grids?: Partial<Record<string, Grid>>;
  buildings?: MeshArrays[];
  roads?: MeshArrays[];
  trees?: CityTrees;
  photos: Photo[];
  photoGround: boolean;
  time: TimeOfDay;
  target: React.RefObject<THREE.Vector3>;
}

/** The city built from the PangeAI exports: ground (land cover or aerial photo), sea, roads, buildings, trees. */
export function GeneratedWorld({ grids, buildings, roads, trees, photos, photoGround, time, target }: GeneratedWorldProps) {
  return (
    <>
      {grids?.cover ? <Ground cover={grids.cover} photos={photos} mode={photoGround ? "photo" : "map"} /> : null}
      {grids?.water ? <Sea water={grids.water} /> : null}
      {roads && !photoGround ? <Roads meshes={roads} /> : null}
      {roads && photoGround && time !== "day" ? <Roads meshes={roads} glowOnly /> : null}
      {buildings ? <Buildings tiles={buildings} /> : null}
      {trees ? <Trees data={trees} target={target} /> : null}
    </>
  );
}
