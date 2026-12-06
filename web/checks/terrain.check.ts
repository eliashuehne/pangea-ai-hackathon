// Check of the flood on real terrain without a browser and without tiles:
//   node web/checks/terrain.check.ts
// It reads the checked-in city grids (the same bytes the API serves) and fails with exit code 1
// if a rule below does not hold.
import { readFileSync } from "node:fs";
import type { CityMeta, Grid, GridJson } from "../src/twin/api.ts";
import { decodeElevation, enu, smoothMask, tilesFrame, tilesPosition, waterLevel } from "../src/twin/scene/terrain.ts";

const root = new URL("../../data/city/valencia/", import.meta.url);
const meta = JSON.parse(readFileSync(new URL("meta.json", root), "utf8")) as CityMeta;
const file = JSON.parse(readFileSync(new URL("grids.json", root), "utf8")) as { grids: GridJson[] };
const grids: Record<string, Grid> = {};
for (const { data, ...g } of file.grids) grids[g.key] = { ...g, values: new Uint8Array(Buffer.from(data, "base64")) };

let failed = 0;
function check(name: string, ok: boolean, detail: string) {
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}: ${detail}`);
}

if (!grids.elevation) {
  console.log("FAIL the city grids hold no `elevation` grid yet. It comes with PR #99 (elevation band of the flood export).");
  process.exit(1);
}
const ground = decodeElevation(grids.elevation);
const river = grids.flood_river;
const scale = river.encoding.scale ?? 1;
const n = river.width * river.height;

// 1. Raw surface: ground plus depth on every wet cell.
const raw = waterLevel(river, ground, { smooth: 0, rim: 0 });
let wet = 0, exact = 0;
for (let i = 0; i < n; i++) {
  if (river.values[i] === 0) continue;
  wet++;
  if (Math.abs(raw.level[i] - (ground[i] + river.values[i] * scale)) < 1e-4) exact++;
}
check("level = ground + depth", wet > 0 && exact === wet, `${exact} of ${wet} wet cells`);

// 2. Drawn surface: never under the ground of a wet cell; dry cells beyond the rim stay empty.
const drawn = waterLevel(river, ground);
let under = 0, rim = 0, changed = 0, sumChange = 0, maxChange = 0;
for (let i = 0; i < n; i++) {
  if (drawn.wet[i]) {
    if (drawn.level[i] < ground[i] - 1e-4) under++;
    const d = Math.abs(drawn.level[i] - raw.level[i]);
    sumChange += d;
    maxChange = Math.max(maxChange, d);
    if (d > 0.5) changed++;
  } else if (!Number.isNaN(drawn.level[i])) rim++;
}
check("surface is never under the ground of a wet cell", under === 0, `${under} cells under ground`);
check("rim reaches past the zone edge", rim > 0 && rim < wet, `${rim} dry rim cells around ${wet} wet cells`);
console.log(`     smoothing moves the level by ${(sumChange / wet).toFixed(2)} m on average, ${maxChange.toFixed(2)} m at most; ${changed} cells by more than 0.5 m`);

// 3. Roughness between wet neighbours, before and after smoothing (standing water is level).
function roughness(level: Float32Array) {
  let sum = 0, count = 0;
  for (let r = 0; r < river.height; r++) {
    for (let c = 0; c + 1 < river.width; c++) {
      const i = r * river.width + c;
      if (drawn.wet[i] && drawn.wet[i + 1]) {
        sum += Math.abs(level[i] - level[i + 1]);
        count++;
      }
    }
  }
  return sum / count;
}
const before = roughness(raw.level), after = roughness(drawn.level);
check("smoothing levels the surface", after < before, `mean step between wet neighbours ${before.toFixed(2)} m, drawn ${after.toFixed(2)} m`);

// 4. Zone mask: one smoothing step keeps the mask inside one cell of the wet cells.
const mask = smoothMask(drawn.wet, river.width, river.height);
let inside = 0, outside = 0;
for (let i = 0; i < n; i++) {
  if (mask[i] >= 0.4 * 255) (drawn.wet[i] ? inside++ : outside++);
}
check("zone drawn at mask 0.4 matches the wet cells", inside / wet > 0.97 && outside / wet < 0.1, `${inside} wet cells inside, ${outside} dry cells inside, ${wet} wet`);

// 5. Where the tiles put a point: the twin's frame against true east, north and up.
const frame = tilesFrame(meta);
const o = meta.frame.origin;
const places: [string, number, number][] = [
  ["anchor", frame.lon, frame.lat],
  ["old town", -0.3763, 39.4699],
  ["City of Arts and Sciences", -0.3527, 39.4545],
  ["Malvarrosa beach", -0.3236, 39.4786],
  ["northern edge", -0.3525, 39.5666],
];
let worstScaled = 0, worstUnscaled = 0;
for (const [name, lon, lat] of places) {
  const x = (lon - o.lon) * o.m_per_deg_lon, y = (lat - o.lat) * o.m_per_deg_lat;
  const [px, py, pz] = tilesPosition(meta, frame, x, y, 0);
  const [e, north] = enu(lon, lat, 0, frame.lon, frame.lat, 0);
  const scaled = Math.hypot(px - x, pz + y);
  const unscaled = Math.hypot(frame.x + e - x, frame.z - north + y);
  if (name !== "northern edge") worstScaled = Math.max(worstScaled, scaled);
  worstUnscaled = Math.max(worstUnscaled, unscaled);
  console.log(`     ${name}: tiles against twin frame ${scaled.toFixed(1)} m with the scale, ${unscaled.toFixed(1)} m without; sea level at y = ${py.toFixed(2)} m`);
}
check("scaled tiles stay within 5 m of the twin frame in the built city", worstScaled < 5, `worst ${worstScaled.toFixed(1)} m (without the scale ${worstUnscaled.toFixed(1)} m)`);

// 6. Up: a point 10 m above sea level stays 10 m above the sea-level point under it.
const [, y0] = tilesPosition(meta, frame, 2000, 5000, 0);
const [, y10] = tilesPosition(meta, frame, 2000, 5000, 10);
check("heights keep their size on the tiles", Math.abs(y10 - y0 - 10) < 0.01, `10 m above sea level is ${(y10 - y0).toFixed(3)} m above it in the scene`);

console.log(failed ? `${failed} check(s) failed` : "all checks passed");
process.exit(failed ? 1 : 0);
