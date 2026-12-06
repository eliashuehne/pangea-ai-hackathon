import type * as THREE from "three";
import type { CityTrees, Grid } from "../api";
import type { MeshArrays } from "../geometry.worker";
import type { TimeOfDay } from "../scene/Atmosphere";
import { Buildings, Roads } from "../scene/CityMeshes";
import { Ground, usePackedPhotos, type Photo } from "../scene/Ground";
import type { Surround } from "../scene/surroundings";
import { Trees } from "../scene/Trees";
import { Sea } from "../scene/Water";
import type { AssetDetail, ShadowQuality, TreeDetail } from "../viewPreferences";

export interface GeneratedWorldProps {
  grids?: Partial<Record<string, Grid>>;
  buildings?: MeshArrays[];
  roads?: MeshArrays[];
  trees?: CityTrees;
  photos: Photo[];
  photoGround: boolean;
  /** Model look: the region outside the land cover grid (scene/surroundings.ts). */
  surround?: Surround[];
  time: TimeOfDay;
  target: React.RefObject<THREE.Vector3>;
  shadows?: ShadowQuality;
  treeDetail?: TreeDetail;
  assetDetail?: AssetDetail;
}

/** The city built from the PangeAI exports: ground (land cover or aerial photo), sea, roads, buildings, trees. */
export function GeneratedWorld({
  grids,
  buildings,
  roads,
  trees,
  photos,
  photoGround,
  surround,
  time,
  target,
  shadows = "high",
  treeDetail = "medium",
  assetDetail = "efficient",
}: GeneratedWorldProps) {
  const shadowsOn = shadows !== "off";
  const packedPhotos = usePackedPhotos(photoGround ? photos : [], 6);
  return (
    <>
      {grids?.cover ? <Ground cover={grids.cover} photos={packedPhotos} mode={photoGround ? "photo" : "map"} shadows={shadowsOn} surround={surround} /> : null}
      {grids?.water ? <Sea water={grids.water} shadows={shadowsOn} surround={surround} /> : null}
      {roads && !photoGround ? <Roads meshes={roads} shadows={shadowsOn} /> : null}
      {roads && photoGround && time !== "day" ? <Roads meshes={roads} glowOnly /> : null}
      {buildings ? <Buildings tiles={buildings} photos={packedPhotos} shadows={shadowsOn} /> : null}
      {trees ? (
        <Trees data={trees} target={target} treeDetail={treeDetail} assetDetail={assetDetail} shadows={shadows} />
      ) : null}
    </>
  );
}
