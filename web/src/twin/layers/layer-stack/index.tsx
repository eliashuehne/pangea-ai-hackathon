// The data layers of the city, pulled apart: an exploded view of the twin over the city core. Every grid of
// GET /city/grids that the city has (elevation, land cover, surface water, river flood, coastal flood, wildfire
// zone) becomes a translucent sheet, cut to a window around the old town and the port. With the switch "stack"
// the sheets rise from the ground and spread into a stack, from the elevation at the bottom to the buildings in
// 3D on top, each with its name, and fall back onto the city when the switch goes off. The flight plays it in
// its scene "layers" (tour/projects/<project>/tour.json).
//
// The sheets show the grids as they are, coloured by value; they compute nothing. The call ids of the grids
// are in the data page, not on the labels.

import { Html, Line } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../../api";
import type { MeshArrays } from "../../geometry.worker";
import { twin } from "../../core/store";
import { worldExtent } from "../../scene/textures";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions
const WINDOW_M: [number, number] = [6000, 4500]; // east-west and north-south side of the window, metres
const WINDOW_SHIFT: [number, number] = [-0.022, 0.137]; // centre of the window, as a shift from the centre of the data area (share of its sides, east and north)
const GAP_SHARE = 0.055; // distance between two sheets, as a share of the long side of the window
const SHEET_FILL = 0.1; // white tint of a whole sheet, so a sheet with few cells still reads as a sheet
const MIN_SHARE = 0.004; // a sheet with a smaller share of coloured cells inside the window is left out
const STAGGER = 0.35; // share of the rise by which the top sheet starts later than the lowest one
const LEADER_PX = 72; // length of the line from a label to the corner of its sheet

/** The sheets from the ground up. The last entry is the buildings in 3D and takes no grid. */
interface SheetDef {
  key: string;
  label: string;
  /** RGBA for one cell value (the decoded value of the grid), or null for a cell without colour. */
  paint?: (v: number, g: Grid, range: [number, number]) => [number, number, number, number] | null;
}

const COVER: Record<string, [number, number, number]> = {
  "tree cover": [46, 125, 50],
  shrubland: [122, 154, 58],
  grassland: [168, 198, 108],
  cropland: [216, 201, 106],
  "built-up": [190, 184, 176],
  bare: [200, 180, 154],
  water: [58, 123, 213],
  wetland: [74, 163, 160],
};

const SHEETS: SheetDef[] = [
  {
    key: "elevation",
    label: "Elevation",
    paint: (v, _g, [lo, hi]) => {
      const t = Math.pow(THREE.MathUtils.clamp((v - lo) / Math.max(1e-6, hi - lo), 0, 1), 0.6);
      return [Math.round(70 + 170 * t), Math.round(80 + 150 * t), Math.round(96 + 120 * t), 0.75];
    },
  },
  {
    key: "cover",
    label: "Land cover",
    paint: (v, g) => {
      const name = g.encoding.classes?.[Math.round(v)];
      const c = name ? COVER[name] : undefined;
      return c ? [c[0], c[1], c[2], 0.7] : null;
    },
  },
  {
    key: "water",
    label: "Surface water",
    paint: (v) => (v > 0.05 ? [64, 140, 255, 0.25 + 0.6 * Math.min(1, v)] : null),
  },
  {
    key: "flood_river",
    label: "River flood depth",
    paint: (v) => (v > 0 ? [40, 110, 255, 0.35 + 0.6 * Math.min(1, v / 2)] : null),
  },
  {
    key: "flood_coast",
    label: "Coastal flood zone",
    paint: (v) => (v > 0 ? [30, 200, 210, 0.35 + 0.6 * Math.min(1, v / 1.5)] : null),
  },
  {
    key: "wildfire",
    label: "Wildfire zone",
    paint: (v) => (v > 0.05 ? [255, 120, 40, 0.35 + 0.6 * Math.min(1, v)] : null),
  },
  { key: "buildings", label: "Buildings in 3D" },
];

const decode = (g: Grid, byte: number) => byte * (g.encoding.scale ?? 1) + (g.encoding.offset ?? 0);

type Extent = [number, number, number, number];

/**
 * The cells of the grid inside the window as a picture: the northern row at the top of the canvas, which the
 * texture puts at the north edge. Returns the extent of these cells and the share of them that has a colour.
 */
function sheetTexture(g: Grid, def: SheetDef, win: Extent): { texture: THREE.CanvasTexture; extent: Extent; share: number } | null {
  const [x0, zN, x1, zS] = worldExtent(g);
  const cw = (x1 - x0) / g.width, ch = (zS - zN) / g.height;
  const c0 = Math.max(0, Math.floor((win[0] - x0) / cw)), c1 = Math.min(g.width, Math.ceil((win[2] - x0) / cw));
  const r0 = Math.max(0, Math.floor((win[1] - zN) / ch)), r1 = Math.min(g.height, Math.ceil((win[3] - zN) / ch));
  const W = c1 - c0, H = r1 - r0;
  if (W < 2 || H < 2) return null;
  const canvas = document.createElement("canvas");
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  const img = ctx.createImageData(W, H);
  let lo = Infinity, hi = -Infinity;
  if (def.key === "elevation") {
    for (let r = r0; r < r1; r++) for (let c = c0; c < c1; c++) {
      const byte = g.values[r * g.width + c];
      if (byte === 0) continue;
      const v = decode(g, byte);
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
  }
  const range: [number, number] = [lo, hi];
  const white = Math.round(255 * SHEET_FILL);
  let painted = 0;
  for (let r = r0; r < r1; r++) for (let c = c0; c < c1; c++) {
    const byte = g.values[r * g.width + c];
    const rgba = byte === 0 && def.key !== "cover" ? null : def.paint?.(decode(g, byte), g, range) ?? null;
    const o = ((r - r0) * W + (c - c0)) * 4;
    if (rgba) {
      painted++;
      img.data[o] = rgba[0];
      img.data[o + 1] = rgba[1];
      img.data[o + 2] = rgba[2];
      img.data[o + 3] = Math.round(255 * Math.max(SHEET_FILL, rgba[3]));
    } else {
      img.data[o] = img.data[o + 1] = img.data[o + 2] = 255;
      img.data[o + 3] = white;
    }
  }
  ctx.putImageData(img, 0, 0);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 8;
  texture.generateMipmaps = false;
  texture.minFilter = THREE.LinearFilter;
  texture.magFilter = THREE.LinearFilter;
  return { texture, extent: [x0 + c0 * cw, zN + r0 * ch, x0 + c1 * cw, zN + r1 * ch], share: painted / (W * H) };
}

/** The building tiles as plain geometry (position, normal, colour), for the copy that stands on the top sheet. */
function tileGeometry(m: MeshArrays): THREE.BufferGeometry {
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(m.position, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(m.normal, 3));
  g.setAttribute("color", new THREE.BufferAttribute(m.color, 3));
  g.setIndex(new THREE.BufferAttribute(m.index, 1));
  g.boundingSphere = new THREE.Sphere(new THREE.Vector3(m.center[0], 20, m.center[1]), m.radius);
  return g;
}

const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

interface Built {
  def: SheetDef;
  /** The picture of the grid, cut to the window; none for the buildings. */
  texture?: THREE.CanvasTexture;
  /** Extent of the picture. */
  extent: Extent;
  /** The building tiles that reach into the window. */
  tiles?: THREE.BufferGeometry[];
}

function Sheet({ item, win, index, count, gap, dark }: { item: Built; win: Extent; index: number; count: number; gap: number; dark: boolean }) {
  const group = useRef<THREE.Group>(null);
  const fill = useRef<THREE.MeshBasicMaterial>(null);
  const city = useRef<THREE.Group>(null);
  const label = useRef<HTMLDivElement>(null);
  const anchor = useRef<THREE.Group>(null);
  const { camera, size, gl } = useThree();
  const [x0, zN, x1, zS] = win;
  const [ex0, ezN, ex1, ezS] = item.extent;
  const outline = useMemo(
    () => [[x0, 0, zN], [x1, 0, zN], [x1, 0, zS], [x0, 0, zS], [x0, 0, zN]] as [number, number, number][],
    [x0, x1, zN, zS],
  );
  const corners = useMemo(() => [
    new THREE.Vector3(x0, 0, zN), new THREE.Vector3(x1, 0, zN), new THREE.Vector3(x1, 0, zS), new THREE.Vector3(x0, 0, zS),
  ], [x0, x1, zN, zS]);
  // The buildings are cut at the edges of the window.
  const planes = useMemo(() => [
    new THREE.Plane(new THREE.Vector3(1, 0, 0), -x0), new THREE.Plane(new THREE.Vector3(-1, 0, 0), x1),
    new THREE.Plane(new THREE.Vector3(0, 0, 1), -zN), new THREE.Plane(new THREE.Vector3(0, 0, -1), zS),
  ], [x0, x1, zN, zS]);
  useEffect(() => {
    if (item.tiles) gl.localClippingEnabled = true;
  }, [gl, item.tiles]);
  const lineRef = useRef<THREE.Object3D>(null);
  const probe = useMemo(() => new THREE.Vector3(), []);

  useFrame(() => {
    const p = twin.get().progress.stack ?? 0;
    const g = group.current;
    if (!g) return;
    g.visible = p > 0.001;
    if (!g.visible) {
      if (label.current) label.current.style.opacity = "0";
      return;
    }
    // Lower sheets start first; every sheet ends its rise at p = 1.
    const lead = count > 1 ? (STAGGER * index) / (count - 1) : 0;
    const e = ease((p - lead) / (1 - lead));
    g.position.y = (index + 1) * gap * e;
    const appear = THREE.MathUtils.smoothstep(p, 0, 0.18);
    if (fill.current) fill.current.opacity = (item.tiles ? 0.55 : 1) * appear;
    // The buildings grow out of their sheet while it rises.
    if (city.current) city.current.scale.y = Math.max(0.001, THREE.MathUtils.smoothstep(p, 0.08, 0.6));
    const lineMat = (lineRef.current as unknown as { material?: { opacity: number } } | null)?.material;
    if (lineMat) lineMat.opacity = 0.85 * appear;
    // The label sits at the corner of the sheet that is furthest left on the screen.
    let best = corners[0], bestX = Infinity;
    for (const c of corners) {
      probe.set(c.x, g.position.y, c.z).project(camera);
      if (probe.z < 1 && probe.x < bestX) { bestX = probe.x; best = c; }
    }
    anchor.current?.position.set(best.x, 0, best.z);
    if (label.current) label.current.style.opacity = String(THREE.MathUtils.smoothstep(p, 0.55, 0.9));
  });

  return (
    <group ref={group} visible={false}>
      <mesh rotation-x={-Math.PI / 2} position={[(ex0 + ex1) / 2, 0, (ezN + ezS) / 2]} renderOrder={20 + index}>
        <planeGeometry args={[ex1 - ex0, ezS - ezN]} />
        <meshBasicMaterial ref={fill} map={item.texture ?? null} color={item.texture ? "#ffffff" : dark ? "#e9edf3" : "#2a3142"} transparent depthWrite={false} side={THREE.DoubleSide} toneMapped={false} opacity={0} />
      </mesh>
      {item.tiles ? (
        <group ref={city}>
          {item.tiles.map((geometry, i) => (
            <mesh key={i} geometry={geometry} renderOrder={21 + index}>
              <meshLambertMaterial vertexColors clippingPlanes={planes} />
            </mesh>
          ))}
        </group>
      ) : null}
      <Line ref={lineRef as never} points={outline} color={dark ? "#3a4660" : "#ffffff"} lineWidth={1.4} transparent opacity={0} depthWrite={false} renderOrder={40 + index} />
      <group ref={anchor}>
        <Html zIndexRange={[20, 0]} style={{ pointerEvents: "none" }}>
          <div ref={label} className={`layer-stack-label${dark ? " layer-stack-dark" : ""}`} style={{ opacity: 0, maxWidth: size.width * 0.4 }}>
            <span className="layer-stack-name">{item.def.label}</span>
            <span className="layer-stack-line" style={{ width: LEADER_PX }} />
            <span className="layer-stack-dot" />
          </div>
        </Html>
      </group>
    </group>
  );
}

function Scene({ grids, buildings, time }: LayerContext) {
  // The window: a rectangle around the old town and the port, inside the largest grid.
  const win = useMemo<Extent | null>(() => {
    const largest = Object.values(grids ?? {}).filter((g): g is Grid => !!g).sort((a, b) => b.width * b.height - a.width * a.height)[0];
    if (!largest) return null;
    const [x0, zN, x1, zS] = worldExtent(largest);
    const w = Math.min(WINDOW_M[0], x1 - x0), h = Math.min(WINDOW_M[1], zS - zN);
    const cx = THREE.MathUtils.clamp((x0 + x1) / 2 + WINDOW_SHIFT[0] * (x1 - x0), x0 + w / 2, x1 - w / 2);
    const cz = THREE.MathUtils.clamp((zN + zS) / 2 - WINDOW_SHIFT[1] * (zS - zN), zN + h / 2, zS - h / 2);
    return [cx - w / 2, cz - h / 2, cx + w / 2, cz + h / 2];
  }, [grids]);
  const items = useMemo<Built[]>(() => {
    if (!grids || !win) return [];
    const out: Built[] = [];
    for (const def of SHEETS) {
      if (def.key === "buildings") {
        const tiles = (buildings ?? [])
          .filter((t) => t.center[0] + t.radius > win[0] && t.center[0] - t.radius < win[2] && t.center[1] + t.radius > win[1] && t.center[1] - t.radius < win[3])
          .map(tileGeometry);
        if (tiles.length) out.push({ def, extent: win, tiles });
        continue;
      }
      const grid = grids[def.key];
      const cut = grid ? sheetTexture(grid, def, win) : null;
      if (!cut) continue;
      if (cut.share < MIN_SHARE) cut.texture.dispose();
      else out.push({ def, texture: cut.texture, extent: cut.extent });
    }
    return out;
  }, [grids, buildings, win]);
  useEffect(() => () => items.forEach((i) => { i.texture?.dispose(); i.tiles?.forEach((g) => g.dispose()); }), [items]);
  if (!win || items.length < 2) return null;
  const gap = GAP_SHARE * Math.max(win[2] - win[0], win[3] - win[1]);
  return (
    <group>
      {items.map((item, i) => (
        <Sheet key={item.def.key} item={item} win={win} index={i} count={items.length} gap={gap} dark={time === "day"} />
      ))}
    </group>
  );
}

const CSS = `
.layer-stack-label { position: absolute; right: 0; top: 0; transform: translate(0, -50%); display: flex; align-items: center;
  gap: 0; white-space: nowrap; transition: none; font-family: var(--font-sans, -apple-system, system-ui, sans-serif); }
.layer-stack-name { margin-right: 10px; color: #fff; font-size: 14px; font-weight: 500; letter-spacing: 0.01em; text-shadow: 0 1px 6px rgba(0,0,0,0.55); }
.layer-stack-line { display: block; height: 1px; background: rgba(255,255,255,0.7); }
.layer-stack-dot { display: block; width: 5px; height: 5px; border-radius: 50%; background: #fff; margin-left: -1px; box-shadow: 0 0 6px rgba(255,255,255,0.8); }
.layer-stack-dark .layer-stack-name { color: #1b2333; text-shadow: 0 0 6px rgba(255,255,255,0.9); }
.layer-stack-dark .layer-stack-line { background: rgba(27,35,51,0.55); }
.layer-stack-dark .layer-stack-dot { background: #1b2333; box-shadow: 0 0 0 2px rgba(255,255,255,0.8); }
`;

if (typeof document !== "undefined") {
  const style = document.getElementById("layer-stack-css") ?? document.head.appendChild(document.createElement("style"));
  style.id = "layer-stack-css";
  style.textContent = CSS;
}

const layer: LayerDef = {
  id: "layer-stack",
  order: 90,
  controls: [
    {
      id: "stack",
      label: "Data layers apart",
      note: "the grids of the city core as sheets, the buildings in 3D on top",
      color: "#e6e9ef",
      group: "layer",
      duration_s: 4,
      fade_s: 3,
    },
  ],
  Scene,
};

export default layer;
