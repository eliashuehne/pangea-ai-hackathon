import type { CityMeta } from "../api";
import type { TimeOfDay } from "../scene/Atmosphere";
import { GoogleTiles, type Credit } from "../scene/GoogleTiles";

/**
 * Google Photorealistic 3D Tiles as the base world. The tiles are unlit and carry
 * baked daylight, so the time of day is applied as a colour grade in their shader
 * (see GoogleTiles); they stream from Google at runtime and are never stored.
 */
export function PhotorealWorld({ meta, time, onCredits }: { meta: CityMeta; time: TimeOfDay; onCredits: (c: Credit[]) => void }) {
  return <GoogleTiles meta={meta} visible time={time} onCredits={onCredits} />;
}
