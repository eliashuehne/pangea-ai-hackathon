import { useEffect, useMemo, useState } from "react";
import * as THREE from "three";
import { type CityMeta, type CityOrtho, type Grid, getOrtho, orthoUrl } from "../api";
import { lonLatToWorld } from "../frame";
import { MODEL, MODEL_COVER, MODEL_SEA, MODEL_SURROUND } from "../look";
import { worldExtent } from "./textures";

/**
 * The surroundings of the model city: what lies outside the land cover grid of the project.
 *
 * A project can bring aerial photos (the ortho part of the city). Those that reach well beyond the
 * land cover grid are prepared once: land is painted in the colours of the land cover (towns in the
 * cream of built-up land, fields and hills in its greens, see MODEL_SURROUND.paint), a little paler
 * than the data, and the open sea takes the water colour of the look. It is a picture of the region,
 * not a data layer. The ground samples the colour outside the grid (scene/Ground.tsx); the sea
 * surface uses the open-sea flag to continue beyond the grid (scene/Water.tsx).
 *
 * A project without such photos has no surroundings here. Its ground continues the colours of the
 * grid's rim (scene/Ground.tsx) and its sea ends at the edge of the grid.
 *
 * Open sea is a display rule on the photo's colours, not a data layer: every pixel that looks like
 * water or holds no data, and is connected to water of the project's own land cover grid. The
 * thresholds in SEA_RULE fit the image service the photos of Valencia come from (PNOA, IGN Spain):
 * its wide images show the sea dark and nearly grey near the coast and hold no data farther out
 * (white, or flat grey).
 */
export interface Surround {
  /** RGB: the prepared colour (sRGB). Alpha: 255 on open sea, 0 on land. Row 0 is north. */
  texture: THREE.DataTexture;
  /** World extent x0, zNorth, x1, zSouth. */
  extent: [number, number, number, number];
}

export interface Surroundings {
  /** Prepared images, widest first. Empty when the project has none, and in the other look. */
  list: Surround[];
  /** True while the model look still waits for them (a recorder should not start yet). */
  pending: boolean;
  /** Credit line of the photos, set while they show. */
  attribution?: string;
}

/** A photo counts as surroundings when it is at least this many times as wide and as high as the land cover grid. */
const WIDE_FACTOR = 2;

const SEA_RULE = { lumaMax: 125, spreadMax: 22, redOverGreen: 6, emptySpread: 10 };

/** The empty list, one object, so that it can stand in a dependency list. */
export const NO_SURROUND: Surround[] = [];

interface Wide {
  file: string;
  extent: Surround["extent"];
}

/** The photos of the ortho part that reach well beyond the grid, widest first. */
function wideImages(ortho: CityOrtho, meta: CityMeta, grid: Grid): Wide[] {
  const [gx0, gzN, gx1, gzS] = worldExtent(grid);
  return ortho.images
    .map((im) => {
      const [w, s, e, n] = im.bounds_lonlat;
      const [x0, zN] = lonLatToWorld(meta, w, n);
      const [x1, zS] = lonLatToWorld(meta, e, s);
      return { file: im.file, extent: [x0, zN, x1, zS] as Surround["extent"] };
    })
    .filter(({ extent: [x0, zN, x1, zS] }) => x1 - x0 >= WIDE_FACTOR * (gx1 - gx0) && zS - zN >= WIDE_FACTOR * (gzS - gzN))
    .sort((a, b) => b.extent[2] - b.extent[0] - (a.extent[2] - a.extent[0]));
}

function seaKind(r: number, g: number, b: number): 0 | 1 | 2 {
  const hi = Math.max(r, g, b);
  const lo = Math.min(r, g, b);
  const luma = 0.3 * r + 0.59 * g + 0.11 * b;
  if (luma < SEA_RULE.lumaMax) return hi - lo <= SEA_RULE.spreadMax && r <= g + SEA_RULE.redOverGreen ? 1 : 0; // water near the coast
  return hi - lo <= SEA_RULE.emptySpread ? 2 : 0; // no data (white or flat grey) and the blurred rim around it
}

/**
 * Marks open sea: pixels that look like water or hold no data, connected to a pixel that lies on
 * water of the project's water grid (share of at least half).
 */
function openSea(d: Uint8ClampedArray, width: number, height: number, extent: Surround["extent"], water: Grid): Uint8Array {
  const kind = new Uint8Array(width * height);
  for (let i = 0, k = 0; k < width * height; i += 4, k++) kind[k] = seaKind(d[i], d[i + 1], d[i + 2]);
  const open = new Uint8Array(width * height);
  const stack: number[] = [];
  const [x0, zN, x1, zS] = extent;
  const [gx0, gzN, gx1, gzS] = worldExtent(water);
  const px = (x1 - x0) / width;
  const pz = (zS - zN) / height;
  const c0 = Math.max(0, Math.floor((gx0 - x0) / px));
  const c1 = Math.min(width - 1, Math.ceil((gx1 - x0) / px));
  const r0 = Math.max(0, Math.floor((gzN - zN) / pz));
  const r1 = Math.min(height - 1, Math.ceil((gzS - zN) / pz));
  for (let r = r0; r <= r1; r++) {
    for (let c = c0; c <= c1; c++) {
      const k = r * width + c;
      if (!kind[k]) continue;
      const gc = Math.floor(((x0 + (c + 0.5) * px - gx0) / (gx1 - gx0)) * water.width);
      const gr = Math.floor(((zN + (r + 0.5) * pz - gzN) / (gzS - gzN)) * water.height);
      if (gc < 0 || gr < 0 || gc >= water.width || gr >= water.height) continue;
      if (water.values[gr * water.width + gc] >= 128) {
        open[k] = 1;
        stack.push(k);
      }
    }
  }
  while (stack.length) {
    const k = stack.pop() as number;
    const x = k % width;
    if (x > 0 && !open[k - 1] && kind[k - 1]) { open[k - 1] = 1; stack.push(k - 1); }
    if (x < width - 1 && !open[k + 1] && kind[k + 1]) { open[k + 1] = 1; stack.push(k + 1); }
    if (k >= width && !open[k - width] && kind[k - width]) { open[k - width] = 1; stack.push(k - width); }
    if (k < width * (height - 1) && !open[k + width] && kind[k + width]) { open[k + width] = 1; stack.push(k + width); }
  }
  return open;
}

/** The prepared texture of one wide photo. */
function prepare(image: HTMLImageElement, extent: Surround["extent"], water: Grid): THREE.DataTexture {
  const width = image.naturalWidth;
  const height = image.naturalHeight;
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) throw new Error("no 2d canvas");
  ctx.drawImage(image, 0, 0);
  const d = ctx.getImageData(0, 0, width, height).data;
  const open = openSea(d, width, height, extent, water);
  const bytes = (hex: THREE.ColorRepresentation) => new THREE.Color(hex).convertLinearToSRGB().toArray().map((v) => v * 255);
  const wash = bytes(MODEL_SURROUND.wash);
  const sea = bytes(MODEL_SEA);
  const built = bytes(MODEL_COVER["built-up"]);
  const crop = bytes(MODEL_COVER.cropland);
  const shrub = bytes(MODEL_COVER.shrubland);
  const tree = bytes(MODEL_COVER["tree cover"]);
  const a = MODEL_SURROUND.amount;
  const P = MODEL_SURROUND.paint;
  const smooth = (t: number) => {
    const c = Math.min(1, Math.max(0, t));
    return c * c * (3 - 2 * c);
  };
  const out = new Uint8Array(width * height * 4);
  for (let k = 0, i = 0; k < width * height; k++, i += 4) {
    if (open[k]) {
      out[i] = sea[0];
      out[i + 1] = sea[1];
      out[i + 2] = sea[2];
      out[i + 3] = 255;
      continue;
    }
    const r = d[i];
    const g = d[i + 1];
    const b = d[i + 2];
    const luma = 0.3 * r + 0.59 * g + 0.11 * b;
    // How green the photo is here: 0 on towns and bare land, 1 on dense green.
    const veg = smooth((g - (r + b) / 2 - P.veg[0]) / (P.veg[1] - P.veg[0]));
    const dark = 0.6 * veg * smooth((P.dark[0] - luma) / (P.dark[0] - P.dark[1]));
    // The photo's own light and dark keeps hills, fields and towns apart.
    const shade = 1 + P.relief * Math.min(1, Math.max(-1, (luma - P.mid) / 60));
    for (let c = 0; c < 3; c++) {
      const land = veg < 0.5 ? built[c] + (crop[c] - built[c]) * (veg / 0.5) : crop[c] + (shrub[c] - crop[c]) * ((veg - 0.5) / 0.5);
      const painted = (land + (tree[c] - land) * dark) * shade;
      out[i + c] = Math.min(255, painted + (wash[c] - painted) * a);
    }
    out[i + 3] = 0;
  }
  const texture = new THREE.DataTexture(out, width, height, THREE.RGBAFormat);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.magFilter = THREE.LinearFilter;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.generateMipmaps = true;
  texture.anisotropy = 8;
  texture.wrapS = texture.wrapT = THREE.ClampToEdgeWrapping;
  texture.needsUpdate = true;
  return texture;
}

/**
 * Loads and prepares the surroundings of the model look. `water` is the project's water grid; it
 * gives the extent of the land cover grid and the cells the open sea starts from. The list stays
 * empty in the other look, while loading, and when the project has no wide photos.
 */
export function useSurroundings(project: string, meta: CityMeta | undefined, water: Grid | undefined): Surroundings {
  // undefined: not answered yet. null: the project has no aerial photos.
  const [ortho, setOrtho] = useState<CityOrtho | null | undefined>(undefined);
  // null: not prepared yet.
  const [list, setList] = useState<Surround[] | null>(null);

  useEffect(() => {
    if (!MODEL) return;
    setOrtho(undefined);
    setList(null);
    const ctl = new AbortController();
    getOrtho(project, ctl.signal).then(
      (answer) => setOrtho(answer),
      () => {
        if (!ctl.signal.aborted) setOrtho(null);
      },
    );
    return () => ctl.abort();
  }, [project]);

  useEffect(() => {
    if (!MODEL || !meta || !water || !ortho || list) return;
    const wide = wideImages(ortho, meta, water);
    if (!wide.length) {
      setList(NO_SURROUND);
      return;
    }
    let live = true;
    const loader = new THREE.ImageLoader();
    Promise.all(
      wide.map(async ({ file, extent }) => ({ texture: prepare(await loader.loadAsync(orthoUrl(project, file)), extent, water), extent })),
    ).then(
      (done) => live && setList(done),
      () => live && setList(NO_SURROUND), // a photo did not load: the scene goes on without surroundings
    );
    return () => {
      live = false;
    };
  }, [project, meta, water, ortho, list]);

  const pending = MODEL && (ortho === undefined || (!!ortho && !!meta && !!water && list === null));
  const attribution = ortho && list?.length ? ortho.attribution : undefined;
  return useMemo(() => ({ list: list ?? NO_SURROUND, pending, attribution }), [list, pending, attribution]);
}
