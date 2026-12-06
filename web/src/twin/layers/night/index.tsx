// Window lights that follow the river flood.
//
// At night a building switches its window lights off once the river flood, as the flood layer draws it, stands
// at its centre (water at least as deep as the depth from which scene/Hazards.tsx draws water). The flood
// rises with the playback of the switch "river", so the lights go out cell by cell as the water spreads: deep
// cells first, shallow cells last. In the plan the buildings on freed land have sunk (layers/city/), so the
// same flood finds no lit homes there.
//
// This is a picture of the flood. It does not model the power grid and no text in the twin says that power
// fails; the substations layer (layers/substations/) follows the same flood level.
//
// For recordings: ?play=<seconds> holds the river flood at 0 until the page is ready (<body data-ready="1">),
// waits PLAY_DELAY_S and then raises the surface over that many seconds on the store's clock, and it stands.
// The level follows u³ (u = share of the time): the drawn water spreads where its depth passes the drawing
// limit, which happens early in a linear rise, so the slow start spreads the water evenly over the time.
// window.twin.shared.nightFlood(u) gives the playback position for a share u, for recorders that set every frame.
// Example: ?look=model&time=night&substations=1&play=2&ui=0

import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../../api";
import { twin } from "../../core/store";
import { shared } from "../../materials";
import { shared as exposed } from "../../core/expose";
import { floodStages, progressForLevel, riverLevel } from "../../scene/Hazards";
import type { LayerContext, LayerDef } from "../types";

/** Same rule as the flood surface: a cell whose land cover is water above this share is standing water. */
const STANDING_SHARE = 0.5;
/** Seconds between the ready signal and the start of the flood with ?play. */
const PLAY_DELAY_S = 0.5;

function shareAt(g: Grid, x: number, y: number): number {
  const [x0, y0, x1, y1] = g.extent;
  const c = Math.floor(((x - x0) / (x1 - x0)) * g.width);
  const r = Math.floor(((y1 - y) / (y1 - y0)) * g.height);
  if (c < 0 || r < 0 || c >= g.width || r >= g.height) return 0;
  return g.values[r * g.width + c] * (g.encoding.scale ?? 1);
}

/** Playback position of the river flood at the share u (0 to 1) of a ?play rise: level n·u³. */
function floodAt(u: number, n: number): number {
  return u >= 1 ? 1 : progressForLevel(n * u * u * u, n);
}

/** Seconds of the ?play parameter, or null. */
function playSeconds(): number | null {
  if (typeof window === "undefined") return null;
  const v = new URLSearchParams(window.location.search).get("play");
  if (v === null) return null;
  const s = Number(v);
  return Number.isFinite(s) && s > 0 ? s : 2;
}

function Scene({ grids }: LayerContext) {
  const stages = useMemo(() => floodStages(grids), [grids]);

  // One texture of the stage depths: red, green, blue = stage 1, 2, 3 (the last stage repeats), standing water 0.
  useEffect(() => {
    if (!stages.length) return;
    const g = stages[stages.length - 1].grid;
    const { width: W, height: H } = g;
    const [x0, y0, x1, y1] = g.extent;
    const bytes = new Uint8Array(W * H * 4);
    const water = grids?.water;
    for (let r = 0; r < H; r++) {
      const y = y1 - ((r + 0.5) / H) * (y1 - y0);
      for (let c = 0; c < W; c++) {
        const i = r * W + c;
        const x = x0 + ((c + 0.5) / W) * (x1 - x0);
        if (water && shareAt(water, x, y) > STANDING_SHARE) continue;
        for (let k = 0; k < 3; k++) {
          const s = stages[Math.min(k, stages.length - 1)].grid;
          // Stages share the grid of the last one in this API; another grid is sampled at the cell centre.
          bytes[i * 4 + k] = s === g ? g.values[i] : Math.round(shareAt(s, x, y) / (g.encoding.scale ?? 1));
        }
        bytes[i * 4 + 3] = 255;
      }
    }
    const tex = new THREE.DataTexture(bytes, W, H, THREE.RGBAFormat, THREE.UnsignedByteType);
    tex.magFilter = tex.minFilter = THREE.NearestFilter;
    tex.generateMipmaps = false;
    tex.colorSpace = THREE.NoColorSpace;
    tex.needsUpdate = true;
    const scale = g.encoding.scale ?? 1;
    shared.uFlood.value = tex;
    shared.uFloodRect.value.set(x0, y0, x1, y1);
    shared.uFloodDepth.value.set(scale, 0, scale);
    return () => {
      shared.uFloodDepth.value.set(0, 0, 1e9);
      tex.dispose();
    };
  }, [stages, grids]);

  useEffect(() => {
    exposed.nightFlood = (u: number) => floodAt(Math.max(0, Math.min(1, u)), stages.length);
  }, [stages]);

  // ?play: hold the flood until the page is ready, then play it on the store's clock.
  const play = useMemo(playSeconds, []);
  const start = useRef<number | null>(null);
  const done = useRef(false);
  useEffect(() => {
    if (play !== null) twin.set({ on: { river: true }, progress: { river: 0 } });
  }, [play]);

  useFrame(() => {
    const s = twin.get();
    if (play !== null) {
      if (start.current === null && document.body.dataset.ready === "1") start.current = s.t + PLAY_DELAY_S;
      const u = start.current === null ? 0 : Math.max(0, Math.min(1, (s.t - start.current) / play));
      const p = floodAt(u, stages.length);
      // The switch was set to a manual value above, so the store's clock leaves it alone; changing it in place
      // does not re-render, like the store's own playback.
      if (!done.current) s.progress.river = p;
      if (p >= 1) done.current = true;
    }
    shared.uFloodDepth.value.y = s.on.river || (s.progress.river ?? 0) > 0 ? riverLevel(s.progress.river ?? 0, stages.length) : 0;
  });
  return null;
}

const layer: LayerDef = { id: "night", order: 25, Scene };

export default layer;
