// The data layers of the city, pulled apart: an exploded view of the twin. Every grid of GET /city/grids that
// the city has (elevation, land cover, surface water, river flood, coastal flood, wildfire zone) becomes a
// translucent sheet over the city model. With the switch "stack" the sheets rise from the ground and spread
// into a stack, each with its name and the call id of the PangeAI call it came from, and fall back onto the
// city when the switch goes off. The flight plays it in its scene "layers" (tour/projects/<project>/tour.json).
//
// The sheets show the grids as they are, coloured by value; they compute nothing.

import { Html, Line } from "@react-three/drei";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../../api";
import { twin } from "../../core/store";
import { worldExtent } from "../../scene/textures";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions
const GAP_SHARE = 0.085; // distance between two sheets, as a share of the long side of the data area
const SHEET_FILL = 0.06; // white tint of a whole sheet, so a sheet with few cells still reads as a sheet
const STAGGER = 0.35; // share of the rise by which the top sheet starts later than the lowest one
const LEADER_PX = 96; // length of the line from a label to the corner of its sheet

/** The sheets from the ground up. The first entry is the city model itself and draws no sheet. */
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
  { key: "base", label: "City model" },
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
];

const decode = (g: Grid, byte: number) => byte * (g.encoding.scale ?? 1) + (g.encoding.offset ?? 0);

/** The grid as a picture: row 0 (north) at the top of the canvas, which the texture puts at the north edge. */
function sheetTexture(g: Grid, def: SheetDef): THREE.CanvasTexture {
  const canvas = document.createElement("canvas");
  canvas.width = g.width;
  canvas.height = g.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return new THREE.CanvasTexture(canvas);
  const img = ctx.createImageData(g.width, g.height);
  let lo = Infinity, hi = -Infinity;
  if (def.key === "elevation") {
    for (let i = 0; i < g.values.length; i++) {
      if (g.values[i] === 0) continue;
      const v = decode(g, g.values[i]);
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
  }
  const range: [number, number] = [lo, hi];
  const white = Math.round(255 * SHEET_FILL);
  for (let i = 0; i < g.values.length; i++) {
    const byte = g.values[i];
    const rgba = byte === 0 && def.key !== "cover" ? null : def.paint?.(decode(g, byte), g, range) ?? null;
    const o = i * 4;
    if (rgba) {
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
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 8;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.magFilter = THREE.NearestFilter;
  return tex;
}

const ease = (t: number) => (t <= 0 ? 0 : t >= 1 ? 1 : t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

interface Built {
  def: SheetDef;
  grid?: Grid;
  extent: [number, number, number, number];
  receipt?: string;
}

function Sheet({ item, index, count, gap, dark }: { item: Built; index: number; count: number; gap: number; dark: boolean }) {
  const group = useRef<THREE.Group>(null);
  const fill = useRef<THREE.MeshBasicMaterial>(null);
  const label = useRef<HTMLDivElement>(null);
  const anchor = useRef<THREE.Group>(null);
  const { camera, size } = useThree();
  const texture = useMemo(() => (item.grid ? sheetTexture(item.grid, item.def) : null), [item]);
  useEffect(() => () => texture?.dispose(), [texture]);
  const [x0, zN, x1, zS] = item.extent;
  const w = x1 - x0, h = zS - zN, cx = (x0 + x1) / 2, cz = (zN + zS) / 2;
  const outline = useMemo(
    () => [[x0, 0, zN], [x1, 0, zN], [x1, 0, zS], [x0, 0, zS], [x0, 0, zN]] as [number, number, number][],
    [x0, x1, zN, zS],
  );
  const corners = useMemo(() => [
    new THREE.Vector3(x0, 0, zN), new THREE.Vector3(x1, 0, zN), new THREE.Vector3(x1, 0, zS), new THREE.Vector3(x0, 0, zS),
    new THREE.Vector3(x0, 0, cz), new THREE.Vector3(x1, 0, cz), new THREE.Vector3(cx, 0, zN), new THREE.Vector3(cx, 0, zS),
  ], [x0, x1, zN, zS, cx, cz]);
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
    g.position.y = index * gap * e;
    const appear = THREE.MathUtils.smoothstep(p, 0, 0.18);
    if (fill.current) fill.current.opacity = appear;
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
      {texture ? (
        <mesh rotation-x={-Math.PI / 2} position={[cx, 0, cz]} renderOrder={20 + index}>
          <planeGeometry args={[w, h]} />
          <meshBasicMaterial ref={fill} map={texture} transparent depthWrite={false} side={THREE.DoubleSide} toneMapped={false} opacity={0} />
        </mesh>
      ) : null}
      <Line ref={lineRef as never} points={outline} color={dark ? "#3a4660" : "#ffffff"} lineWidth={1.4} transparent opacity={0} depthWrite={false} renderOrder={40 + index} />
      <group ref={anchor}>
        <Html zIndexRange={[20, 0]} style={{ pointerEvents: "none" }}>
          <div ref={label} className={`layer-stack-label${dark ? " layer-stack-dark" : ""}`} style={{ opacity: 0, maxWidth: size.width * 0.4 }}>
            <div className="layer-stack-text">
              <span className="layer-stack-name">{item.def.label}</span>
              {item.receipt ? <span className="layer-stack-call">call_id {item.receipt}</span> : null}
            </div>
            <span className="layer-stack-line" style={{ width: LEADER_PX }} />
            <span className="layer-stack-dot" />
          </div>
        </Html>
      </group>
    </group>
  );
}

function Scene({ grids, time }: LayerContext) {
  const items = useMemo<Built[]>(() => {
    if (!grids) return [];
    const present = SHEETS.filter((d) => d.key === "base" || grids[d.key]);
    // The base frame takes the extent of the largest grid, so it frames every sheet.
    const largest = Object.values(grids).filter((g): g is Grid => !!g).sort((a, b) => b.width * b.height - a.width * a.height)[0];
    if (!largest) return [];
    return present.map((def) => {
      const grid = def.key === "base" ? undefined : grids[def.key];
      return { def, grid, extent: worldExtent(grid ?? largest), receipt: grid?.receipt_ids[0] };
    });
  }, [grids]);
  if (items.length < 2) return null;
  const [x0, zN, x1, zS] = items[0].extent;
  const gap = GAP_SHARE * Math.max(x1 - x0, zS - zN);
  return (
    <group>
      {items.map((item, i) => (
        <Sheet key={item.def.key} item={item} index={i} count={items.length} gap={gap} dark={time === "day"} />
      ))}
    </group>
  );
}

const CSS = `
.layer-stack-label { position: absolute; right: 0; top: 0; transform: translate(0, -50%); display: flex; align-items: center;
  gap: 0; white-space: nowrap; transition: none; font-family: var(--font-sans, -apple-system, system-ui, sans-serif); }
.layer-stack-text { display: flex; flex-direction: column; align-items: flex-end; margin-right: 10px; line-height: 1.15; }
.layer-stack-name { color: #fff; font-size: 13px; font-weight: 500; letter-spacing: 0.01em; text-shadow: 0 1px 6px rgba(0,0,0,0.55); }
.layer-stack-call { color: rgba(255,255,255,0.62); font: 10px ui-monospace, SFMono-Regular, Menlo, monospace; text-shadow: 0 1px 4px rgba(0,0,0,0.6); }
.layer-stack-line { display: block; height: 1px; background: rgba(255,255,255,0.7); }
.layer-stack-dot { display: block; width: 5px; height: 5px; border-radius: 50%; background: #fff; margin-left: -1px; box-shadow: 0 0 6px rgba(255,255,255,0.8); }
.layer-stack-dark .layer-stack-name { color: #1b2333; text-shadow: 0 0 6px rgba(255,255,255,0.9); }
.layer-stack-dark .layer-stack-call { color: rgba(27,35,51,0.66); text-shadow: 0 0 4px rgba(255,255,255,0.9); }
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
      note: "every grid of the city as its own sheet over the city model",
      color: "#e6e9ef",
      group: "layer",
      duration_s: 4,
      fade_s: 3,
    },
  ],
  Scene,
};

export default layer;
