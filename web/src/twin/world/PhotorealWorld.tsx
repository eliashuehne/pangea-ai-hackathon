import type { ReactNode } from "react";
import type * as THREE from "three";
import type { CityMeta } from "../api";
import type { TimeOfDay } from "../scene/Atmosphere";
import { GoogleTiles, type Credit } from "../scene/GoogleTiles";

/**
 * Google Photorealistic 3D Tiles as the base world. The tiles are unlit and carry
 * baked daylight, so the time of day is applied as a colour grade in their shader
 * (see GoogleTiles); they stream from Google at runtime and are never stored.
 * `visible` false keeps the tiles mounted but stops streaming, so switching back is instant.
 * `flatten` and `children` carry the worst cases and the plan on the tiles (scene/RealCity).
 */
export function PhotorealWorld({
  meta,
  time,
  onCredits,
  visible = true,
  flatten,
  shift,
  children,
}: {
  meta: CityMeta;
  time: TimeOfDay;
  onCredits: (c: Credit[]) => void;
  visible?: boolean;
  flatten?: THREE.Mesh[] | null;
  shift?: number;
  children?: ReactNode;
}) {
  return (
    <GoogleTiles meta={meta} visible={visible} time={time} onCredits={onCredits} flatten={flatten} shift={shift}>
      {children}
    </GoogleTiles>
  );
}
