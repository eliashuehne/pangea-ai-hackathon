import { TilesPlugin, TilesRenderer, TilesRendererContext } from "3d-tiles-renderer/r3f";
import {
  CesiumIonAuthPlugin,
  GLTFExtensionsPlugin,
  ReorientationPlugin,
  TileCompressionPlugin,
  TileFlatteningPlugin,
  TilesFadePlugin,
} from "3d-tiles-renderer/plugins";
import { useFrame } from "@react-three/fiber";
import { useContext, useEffect, useMemo } from "react";
import * as THREE from "three";
import { DRACOLoader } from "three/addons/loaders/DRACOLoader.js";
import type { CityMeta } from "../api";
import { tilesAnchor } from "../frame";
import type { TimeOfDay } from "./Atmosphere";
import { patchTileMaterial, type Drape } from "./drape";

// Google Photorealistic 3D Tiles, streamed through Cesium ion (asset 2275207) with the token in
// web/.env (VITE_CESIUM_ION_TOKEN). The tiles are streamed per session and never stored: the Map Tiles
// API policies forbid caching or exporting them. Without a token the twin shows the generated city.
export const GOOGLE_TILES_ASSET = 2275207;
export const ionToken: string | undefined = import.meta.env.VITE_CESIUM_ION_TOKEN || undefined;

// The tiles carry heights above the WGS84 ellipsoid; the scene puts mean sea level at y = 0 at the
// anchor. Height of the tiles' sea surface above the ellipsoid at Valencia, from ray-casts of the open
// sea on 5 December 2026 after taking the curvature of the globe off (frame.ts curvatureDrop): with
// 49.6 m the sea read +1.2 m at 0.5 m of drop and +0.6 m at 8.3 m of drop, so the anchor goes 0.9 m up.
const GEOID_M = 50.5;

export interface Credit {
  type: "string" | "html" | "image";
  value: string;
}

const draco = new DRACOLoader().setDecoderPath("https://www.gstatic.com/draco/versioned/decoders/1.5.7/");

/**
 * Photorealistic city mesh. It is re-oriented at the centre of the city extent (so the curvature of
 * the globe stays smallest where the camera flies) and moved to that point in the twin's frame.
 * `drape` tints the tiles with hazard and plan layers; `flatten` presses the tiles flat inside the
 * given shapes (world coordinates, each vertex at the ground height wanted).
 */
export function GoogleTiles({
  meta,
  visible,
  onCredits,
  drape,
  flatten,
  time = "day",
}: {
  meta: CityMeta;
  visible: boolean;
  onCredits: (c: Credit[]) => void;
  drape?: Drape;
  flatten?: THREE.Mesh[] | null;
  time?: TimeOfDay;
}) {
  useEffect(() => {
    TILE_GRADE.value.copy(GRADES[time]);
  }, [time]);
  const anchor = useMemo(() => tilesAnchor(meta), [meta]);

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
        <TilesPlugin plugin={TileFlatteningPlugin} />
        <CreditsReporter onCredits={onCredits} />
        {drape ? <DrapePatcher drape={drape} /> : null}
        <Flattening shapes={flatten ?? null} />
        <TimeGrade />
      </TilesRenderer>
    </group>
  );
}

/** Adds the drape to the material of every tile as it loads. */
function DrapePatcher({ drape }: { drape: Drape }) {
  const tiles = useContext(TilesRendererContext);
  useEffect(() => {
    if (!tiles) return;
    const patch = (scene: THREE.Object3D) =>
      scene.traverse((o) => {
        const mesh = o as THREE.Mesh;
        if (!mesh.isMesh) return;
        (Array.isArray(mesh.material) ? mesh.material : [mesh.material]).forEach((m) => patchTileMaterial(m, drape));
      });
    const onLoad = ({ scene }: { scene: THREE.Object3D }) => patch(scene);
    tiles.forEachLoadedModel((scene) => patch(scene));
    tiles.addEventListener("load-model", onLoad);
    return () => tiles.removeEventListener("load-model", onLoad);
  }, [tiles, drape]);
  useFrame((state) => {
    drape.uniforms.uDrapeTime.value = state.clock.elapsedTime;
  });
  return null;
}

/**
 * Hands the flattening shapes to TileFlatteningPlugin. The plugin wants them in the tileset's own
 * frame, so each shape is moved there through the inverse of the tiles' world matrix, and its
 * direction is "down" (the twin's -Y) in that frame: it casts from below each tile vertex upwards.
 * Every tile vertex above a shape is moved onto its surface.
 */
function Flattening({ shapes }: { shapes: THREE.Mesh[] | null }) {
  const tiles = useContext(TilesRendererContext);
  useEffect(() => {
    if (!tiles) return;
    // The typings of 0.5.4 still show the old (mesh, direction, threshold) signature of addShape.
    const plugin = tiles.getPluginByName("TILE_FLATTENING_PLUGIN") as
      | (Omit<TileFlatteningPlugin, "addShape"> & {
          addShape(m: THREE.Mesh, d: THREE.Vector3, o: object): void;
          _updateTile(tile: { engineData: { scene: THREE.Object3D | null } }): void;
          twinPatched?: boolean;
        })
      | null;
    if (!plugin) return;
    // The plugin writes the moved positions but does not flag them, so a tile already on the GPU
    // would keep its old buffer: flag them after each tile update.
    if (!plugin.twinPatched) {
      plugin.twinPatched = true;
      const update = plugin._updateTile.bind(plugin);
      plugin._updateTile = (tile) => {
        update(tile);
        tile.engineData.scene?.traverse((o) => {
          const geo = (o as THREE.Mesh).geometry;
          if (geo) geo.attributes.position.needsUpdate = true;
        });
      };
    }
    const local: THREE.Mesh[] = [];
    const apply = () => {
      plugin.clearShapes();
      local.length = 0;
      if (!shapes?.length) return;
      tiles.group.updateWorldMatrix(true, false);
      const toLocal = tiles.group.matrixWorld.clone().invert();
      const down = new THREE.Vector3(0, -1, 0).transformDirection(toLocal);
      for (const s of shapes) {
        const mesh = new THREE.Mesh(s.geometry.clone().applyMatrix4(toLocal));
        plugin.addShape(mesh, down, { thresholdMode: "flatten", threshold: Infinity });
        local.push(mesh);
      }
    };
    if (tiles.root) apply();
    tiles.addEventListener("load-root-tileset", apply);
    return () => {
      tiles.removeEventListener("load-root-tileset", apply);
      plugin.clearShapes();
      local.forEach((m) => m.geometry.dispose());
    };
  }, [tiles, shapes]);
  return null;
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
