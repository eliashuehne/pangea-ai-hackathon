import type { ReactNode } from "react";
import type { CityMeta } from "../api";
import type { TimeOfDay } from "../scene/Atmosphere";
import { GoogleTiles, type Credit } from "../scene/GoogleTiles";

/**
 * Google Photorealistic 3D Tiles as the base world. The tiles are unlit and carry
 * baked daylight, so the time of day is applied as a colour grade in their shader
 * (see GoogleTiles); they stream from Google at runtime and are never stored.
 */
export function PhotorealWorld({ meta, time, onCredits, shift, onReady, children }: {
  meta: CityMeta;
  time: TimeOfDay;
  onCredits: (c: Credit[]) => void;
  /** Raises or lowers the tiles, in metres. */
  shift?: number;
  /** Whether the tiles in view are loaded. */
  onReady?: (ready: boolean) => void;
  /** Mounted inside the tiles renderer, for layers that draw on the tiles themselves. */
  children?: ReactNode;
}) {
  return (
    <GoogleTiles meta={meta} visible time={time} onCredits={onCredits} shift={shift} onReady={onReady}>
      {children}
    </GoogleTiles>
  );
}
