import { TilesPlugin, TilesRenderer, TilesRendererContext } from "3d-tiles-renderer/r3f";
import { CesiumIonAuthPlugin, GLTFExtensionsPlugin, ReorientationPlugin, TileCompressionPlugin, TilesFadePlugin } from "3d-tiles-renderer/plugins";
import { useContext, useEffect, useMemo } from "react";
import * as THREE from "three";
import { DRACOLoader } from "three/addons/loaders/DRACOLoader.js";
import type { CityMeta } from "../api";
import { lonLatToWorld } from "../frame";
import type { TimeOfDay } from "./Atmosphere";

// Google Photorealistic 3D Tiles, streamed through Cesium ion (asset 2275207) with the token in
// web/.env (VITE_CESIUM_ION_TOKEN). The tiles are streamed per session and never stored: the Map Tiles
// API policies forbid caching or exporting them. Without a token the twin shows the generated city.
export const GOOGLE_TILES_ASSET = 2275207;
export const ionToken: string | undefined = import.meta.env.VITE_CESIUM_ION_TOKEN || undefined;

// The tiles carry heights above the WGS84 ellipsoid; the scene puts mean sea level at y = 0.
// Geoid height at Valencia. Checked by ray-casting the tiles: the sand of Malvarrosa beach lands at 0.4 m.
const GEOID_M = 49.6;

export interface Credit {
  type: "string" | "html" | "image";
  value: string;
}

const draco = new DRACOLoader().setDecoderPath("https://www.gstatic.com/draco/versioned/decoders/1.5.7/");

/**
 * Photorealistic city mesh. It is re-oriented at the centre of the city extent (so the curvature of
 * the globe stays smallest where the camera flies) and moved to that point in the twin's frame.
 */
export function GoogleTiles({ meta, visible, time = "day", onCredits }: { meta: CityMeta; visible: boolean; time?: TimeOfDay; onCredits: (c: Credit[]) => void }) {
  useEffect(() => {
    TILE_GRADE.value.copy(GRADES[time]);
  }, [time]);
  const anchor = useMemo(() => {
    const o = meta.frame.origin;
    const [x0, y0, x1, y1] = meta.extent;
    const lon = o.lon + (x0 + x1) / 2 / o.m_per_deg_lon;
    const lat = o.lat + (y0 + y1) / 2 / o.m_per_deg_lat;
    const [x, z] = lonLatToWorld(meta, lon, lat);
    return { lon, lat, x, z };
  }, [meta]);

  const ion = useMemo(() => ({ apiToken: ionToken, assetId: GOOGLE_TILES_ASSET, autoRefreshToken: true }), []);
  const orient = useMemo(
    () => ({ lat: anchor.lat * THREE.MathUtils.DEG2RAD, lon: anchor.lon * THREE.MathUtils.DEG2RAD, height: GEOID_M, recenter: true }),
    [anchor],
  );
  const gltf = useMemo(() => ({ dracoLoader: draco }), []);

  if (!ionToken) return null;
  return (
    // The plugin puts X west and Z north; the twin has X east and Z south, so turn half a circle about Y.
    <group position={[anchor.x, 0, anchor.z]} rotation-y={Math.PI} visible={visible}>
      <TilesRenderer key={`${ionToken}-${anchor.lon}-${anchor.lat}`} enabled={visible}>
        <TilesPlugin plugin={CesiumIonAuthPlugin} args={[ion]} />
        <TilesPlugin plugin={GLTFExtensionsPlugin} args={[gltf]} />
        <TilesPlugin plugin={TileCompressionPlugin} />
        <TilesPlugin plugin={TilesFadePlugin} />
        <TilesPlugin plugin={ReorientationPlugin} args={[orient]} />
        <CreditsReporter onCredits={onCredits} />
        <TimeGrade />
      </TilesRenderer>
    </group>
  );
}

// The tiles are unlit with daylight baked in, so the time of day is a colour grade in their shader.
const GRADES: Record<TimeOfDay, THREE.Vector3> = {
  day: new THREE.Vector3(1, 1, 1),
  golden: new THREE.Vector3(1.06, 0.84, 0.64),
  night: new THREE.Vector3(0.07, 0.09, 0.15),
};
const TILE_GRADE = { value: new THREE.Vector3(1, 1, 1) };

function gradeMaterial(material: THREE.Material) {
  if (material.userData.graded) return;
  material.userData.graded = true;
  const previous = material.onBeforeCompile;
  material.onBeforeCompile = (shader, renderer) => {
    previous?.call(material, shader, renderer);
    shader.uniforms.uTileGrade = TILE_GRADE;
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", "#include <common>\nuniform vec3 uTileGrade;")
      .replace("#include <dithering_fragment>", "#include <dithering_fragment>\ngl_FragColor.rgb *= uTileGrade;");
  };
  material.needsUpdate = true;
}

/** Applies the time-of-day grade to every tile model as it loads. */
function TimeGrade() {
  const tiles = useContext(TilesRendererContext);
  useEffect(() => {
    if (!tiles) return;
    const onLoad = ({ scene }: { scene: THREE.Object3D }) =>
      scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        if (!mesh.isMesh) return;
        (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).forEach(gradeMaterial);
      });
    tiles.addEventListener("load-model", onLoad as never);
    return () => tiles.removeEventListener("load-model", onLoad as never);
  }, [tiles]);
  return null;
}

/** Reports the data credits of the tiles in view; the twin shows them next to the canvas. */
function CreditsReporter({ onCredits }: { onCredits: (c: Credit[]) => void }) {
  const tiles = useContext(TilesRendererContext);
  useEffect(() => {
    if (!tiles) return;
    let queued = false;
    const update = () => {
      if (queued) return;
      queued = true;
      queueMicrotask(() => {
        queued = false;
        onCredits(tiles.getAttributions() as Credit[]);
      });
    };
    const events = ["tile-visibility-change", "load-tileset"] as const;
    events.forEach((e) => tiles.addEventListener(e, update));
    return () => events.forEach((e) => tiles.removeEventListener(e, update));
  }, [tiles, onCredits]);
  return null;
}

/** Google's logo and data credits, required wherever the tiles are shown (also in the film). */
export function GoogleCredits({ credits }: { credits: Credit[] }) {
  if (!credits.length) return null;
  return (
    <div className="twin-credits">
      {credits.map((c, i) =>
        c.type === "image" ? (
          <img key={i} src={c.value} alt="" />
        ) : c.type === "html" ? (
          <span key={i} dangerouslySetInnerHTML={{ __html: c.value }} />
        ) : (
          <span key={i}>{c.value}</span>
        ),
      )}
    </div>
  );
}
