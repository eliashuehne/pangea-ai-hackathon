// The city in the plan and under the worst cases.
//
// - Buildings on land the plan frees sink into the ground as the plan share rises (the deck.gl twin: "zoned"
//   buildings).
// - Buildings in districts that take in residents get lighter with the plan ("receiving").
// - While a worst case plays, the buildings on the land it reaches take its colour.
//
// The layer draws nothing itself. It paints two masks over the city from the plan layers of the API and hands
// them, the plan share and the playback of the worst cases to the building material (materials.ts, shared).
// The masks come from plan.freed_land (with its list of hazards per piece of land) and plan.districts
// (residents_moved_in above 0), so the buildings follow the same plan data as the proposal overlay.

import { useFrame } from "@react-three/fiber";
import { useEffect } from "react";
import * as THREE from "three";
import { getLayer, type CityMeta, type FeatureCollection } from "../../api";
import { twin, useTwin } from "../../core/store";
import { lonLatToLocal } from "../../frame";
import { shared } from "../../materials";
import type { LayerContext, LayerDef } from "../types";

/** Metres of ground per mask pixel. The plan works on a 100 m grid; 20 m keeps the edges of its cells sharp. */
const MASK_M = 20;

type Ring = [number, number][];

function polygons(fc: FeatureCollection, keep: (props: Record<string, unknown>) => string | null): { rings: Ring[]; fill: string }[] {
  const out: { rings: Ring[]; fill: string }[] = [];
  for (const f of fc.features) {
    const fill = keep(f.properties);
    if (!fill) continue;
    const g = f.geometry;
    const polys = g.type === "Polygon" ? [g.coordinates as Ring[]] : g.type === "MultiPolygon" ? (g.coordinates as Ring[][]) : [];
    for (const rings of polys) out.push({ rings, fill });
  }
  return out;
}

/** Paints polygons into a texture over the city extent. Colours add up, so one pixel can carry several flags. */
function mask(meta: CityMeta, shapes: { rings: Ring[]; fill: string }[]): THREE.CanvasTexture {
  const [x0, y0, x1, y1] = meta.extent;
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round((x1 - x0) / MASK_M));
  canvas.height = Math.max(1, Math.round((y1 - y0) / MASK_M));
  const c = canvas.getContext("2d")!;
  c.fillStyle = "#000";
  c.fillRect(0, 0, canvas.width, canvas.height);
  c.globalCompositeOperation = "lighter";
  const px = (lon: number, lat: number): [number, number] => {
    const [x, y] = lonLatToLocal(meta, lon, lat);
    return [((x - x0) / (x1 - x0)) * canvas.width, ((y1 - y) / (y1 - y0)) * canvas.height];
  };
  for (const s of shapes) {
    c.fillStyle = s.fill;
    c.beginPath();
    for (const ring of s.rings) {
      ring.forEach(([lon, lat], i) => {
        const [u, v] = px(lon, lat);
        if (i === 0) c.moveTo(u, v);
        else c.lineTo(u, v);
      });
      c.closePath();
    }
    c.fill("evenodd");
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.flipY = false; // row 0 of the canvas is north, and the shader counts v from the north
  tex.magFilter = tex.minFilter = THREE.NearestFilter;
  tex.generateMipmaps = false;
  tex.colorSpace = THREE.NoColorSpace;
  tex.needsUpdate = true;
  return tex;
}

// One channel per hazard, in the order the material reads them: river flood, coastal flood, wildfire.
const CHANNEL: Record<string, [number, number, number]> = { flood_river: [255, 0, 0], flood_coast: [0, 255, 0], wildfire: [0, 0, 255] };

function freedFill(props: Record<string, unknown>): string | null {
  const hazards = Array.isArray(props.hazards) ? (props.hazards as string[]) : [];
  const rgb = [0, 0, 0];
  for (const h of hazards) {
    const ch = CHANNEL[h];
    if (ch) for (let i = 0; i < 3; i++) rgb[i] = Math.max(rgb[i], ch[i]);
  }
  // Land freed for a reason the scene has no playback for (liquefaction, landslide) still sinks with the plan: a weak
  // grey in every channel, which the material reads as freed but not as reached by a playing worst case.
  if (rgb[0] + rgb[1] + rgb[2] === 0) return "rgb(90,90,90)";
  return `rgb(${rgb[0]},${rgb[1]},${rgb[2]})`;
}

// ?zonebuildings=full|blend|off: how the buildings on freed land show a playing worst case. full (default): the
// building takes the hazard's colour; blend: the building keeps its colours and its roof takes a light share; off:
// only the zone on the ground shows it. For the film; the default follows docs/twin-design.md, section 3.
if (typeof window !== "undefined") {
  const mode = new URLSearchParams(window.location.search).get("zonebuildings");
  const strength = mode === "off" ? 0 : mode === "blend" ? 0.37 : 1;
  shared.uZoneTint.value.set(strength, mode === "blend" ? 1 : 0);
}

function Scene({ project, meta }: LayerContext) {
  const proposal = useTwin((s) => s.proposal);
  useEffect(() => {
    const ctl = new AbortController();
    let zone: THREE.Texture | null = null;
    let receive: THREE.Texture | null = null;
    const [x0, y0, x1, y1] = meta.extent;
    shared.uCityRect.value.set(x0, y0, x1, y1);
    getLayer(project, "plan.freed_land", ctl.signal, proposal).then(
      (fc) => {
        zone = mask(meta, polygons(fc, freedFill));
        shared.uZone.value = zone;
      },
      () => undefined, // without the plan layer the buildings stay as they are
    );
    getLayer(project, "plan.districts", ctl.signal, proposal).then(
      (fc) => {
        receive = mask(meta, polygons(fc, (p) => (Number(p.residents_moved_in) > 0 ? "rgb(255,0,0)" : null)));
        shared.uReceive.value = receive;
      },
      () => undefined,
    );
    return () => {
      ctl.abort();
      zone?.dispose();
      receive?.dispose();
    };
  }, [project, meta, proposal]);

  // The hazard colours are those of the switches, so the buildings match the water and the zone on the ground.
  useEffect(() => {
    const colors = shared.uHazardColor.value;
    ["river", "coast", "fire"].forEach((id, i) => {
      const c = twin.controls().find((x) => x.id === id)?.color;
      if (c) colors[i].set(c);
    });
  }, []);

  useFrame(() => {
    const s = twin.get();
    shared.uPlan.value = s.plan;
    shared.uHazard.value.set(s.progress.river ?? 0, s.progress.coast ?? 0, s.progress.fire ?? 0);
  });
  return null;
}

const layer: LayerDef = { id: "city", order: 10, Scene };

export default layer;
