// Landslide and liquefaction zones, for cities whose grids carry them (Karachi, São Paulo; #162). Drawn from
// the API grids `landslide` and `liquefaction` (100 m zone shares); a city without these grids draws nothing.
//
// Look E1 "area and edge" (docs/twin-design.md, section 3): colours and forms come from web/src/twin/e1/code.ts
// for the time of day. Both are zones without depth: landslide a tint, rows of short dashes and an edge;
// liquefaction a tint, a cross hatch and an edge. The patterns sit in screen space like the coast hatch and
// the wildfire stipple of scene/Hazards.tsx. Played from the store: the zone fades in over its duration.

import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { Grid } from "../../api";
import type { Numbers } from "../../core/numbers";
import { smooth, twin } from "../../core/store";
import { e1Set, type TimeOfDay } from "../../e1/code";
import { worldExtent } from "../../scene/textures";
import { legends } from "../../surface/legends";
import { useWorld } from "../../world/context";
import type { LayerContext, LayerDef } from "../types";

// ---- display assumptions
const SPACING_PX = 11; // distance of the dash rows and hatch lines on screen, as the coast hatch
const LIFT_M = { liquefaction: 0.38, landslide: 0.52 }; // height above the ground, between the other flat areas

type Kind = "landslide" | "liquefaction";

const VERTEX = /* glsl */ `
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }`;

const FRAGMENT = /* glsl */ `
  uniform sampler2D uMask; uniform vec4 uExtent; uniform vec3 uHue;
  uniform float uFill; uniform float uPatternAlpha; uniform float uLinePx; uniform float uDashPx;
  uniform float uEdgePx; uniform float uSpacing; uniform float uPx; uniform float uFade; uniform int uForm;
  varying vec3 vWorld;
  // 1 within half a line width of a line every uSpacing pixels along u.
  float stripe(float u, float width) {
    float d = abs(mod(u, uSpacing) - 0.5 * uSpacing);
    return 1.0 - smoothstep(0.5 * width - 0.6, 0.5 * width + 0.6, d);
  }
  void main() {
    vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
    float m = texture2D(uMask, uv).r;
    float w = max(fwidth(m), 1e-5);
    float inside = smoothstep(0.4 - w, 0.4 + w, m);
    float halfEdge = 0.5 * uEdgePx * uPx;
    float edge = 1.0 - smoothstep(halfEdge - 0.6, halfEdge + 0.6, abs(m - 0.4) / w);
    if (inside <= 0.0 && edge <= 0.0) discard;
    vec2 p = gl_FragCoord.xy;
    float width = uLinePx * uPx;
    float pattern;
    if (uForm == 0) {
      // rows of short dashes, every second row shifted by half a period
      float row = floor(p.y / uSpacing);
      float along = mod(p.x + 0.5 * uSpacing * mod(row, 2.0), uSpacing);
      float dash = 1.0 - smoothstep(uDashPx * uPx - 0.6, uDashPx * uPx + 0.6, along);
      pattern = stripe(p.y, width) * dash;
    } else {
      // cross hatch at 45 degrees both ways
      pattern = max(stripe(p.x + p.y, width), stripe(p.x - p.y, width));
    }
    float fill = max(uFill, uPatternAlpha * pattern) * inside;
    gl_FragColor = vec4(uHue, max(fill, edge) * uFade);
    #include <colorspace_fragment>
  }`;

/** 255 on cells with a share in the zone, else 0. Sampled with linear filtering, the level 0.4 is the outline. */
function maskTexture(g: Grid): THREE.DataTexture {
  const bytes = new Uint8Array(g.values.length);
  for (let i = 0; i < bytes.length; i++) bytes[i] = g.values[i] > 0 ? 255 : 0;
  const tex = new THREE.DataTexture(bytes, g.width, g.height, THREE.RedFormat, THREE.UnsignedByteType);
  tex.magFilter = tex.minFilter = THREE.LinearFilter;
  tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
  tex.unpackAlignment = 1;
  tex.needsUpdate = true;
  return tex;
}

function lookOf(kind: Kind, time: TimeOfDay) {
  const set = e1Set(time);
  if (kind === "landslide") {
    const s = set.landslide;
    return { hue: set.hue.landslide, fill: s.fill, alpha: s.dash.alpha, linePx: s.dash.px, dashPx: s.dash.lengthPx, edgePx: s.edgePx, form: 0 };
  }
  const s = set.liquefaction;
  return { hue: set.hue.liquefaction, fill: s.fill, alpha: s.cross.alpha, linePx: s.cross.px, dashPx: 0, edgePx: s.edgePx, form: 1 };
}

function Zone({ kind, grid, time }: { kind: Kind; grid: Grid; time: TimeOfDay }) {
  const mesh = useRef<THREE.Mesh>(null);
  const { terrain } = useWorld();
  const extent = useMemo(() => worldExtent(grid), [grid]);
  const material = useMemo(() => {
    const look = lookOf(kind, time);
    return new THREE.ShaderMaterial({
      transparent: true,
      depthWrite: false,
      // On a base world with terrain a flat area would sit under the ground, so it draws on top.
      depthTest: !terrain,
      uniforms: {
        uMask: { value: maskTexture(grid) },
        uExtent: { value: new THREE.Vector4(...extent) },
        uHue: { value: new THREE.Color(look.hue) },
        uFill: { value: look.fill },
        uPatternAlpha: { value: look.alpha },
        uLinePx: { value: look.linePx },
        uDashPx: { value: look.dashPx },
        uEdgePx: { value: look.edgePx },
        uSpacing: { value: SPACING_PX * (typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1) },
        uPx: { value: typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1 },
        uFade: { value: 0 },
        uForm: { value: look.form },
      },
      vertexShader: VERTEX,
      fragmentShader: FRAGMENT,
    });
  }, [kind, grid, extent, terrain, time]);
  useFrame(() => {
    const p = twin.get().progress[kind] ?? 0;
    if (mesh.current) mesh.current.visible = p > 0;
    material.uniforms.uFade.value = smooth(p);
  });
  const [x0, zN, x1, zS] = extent;
  return (
    <mesh ref={mesh} rotation-x={-Math.PI / 2} position={[(x0 + x1) / 2, LIFT_M[kind], (zN + zS) / 2]} material={material} visible={false} renderOrder={3}>
      <planeGeometry args={[x1 - x0, zS - zN]} />
    </mesh>
  );
}

function receiptNote(numbers: Numbers, ...ids: string[]): string {
  const calls = [...new Set(ids.map((id) => numbers.receipt(id))
    .filter((id): id is string => id !== null && /^[a-f\d]{16}$/i.test(id)))];
  return calls.length ? ` <small>call_id ${calls.join(", ")}</small>` : "";
}

const groundAcceleration = new Intl.NumberFormat("en-US", { maximumFractionDigits: 4 });

function groundHazardLegend(numbers: Numbers, grids: LayerContext["grids"]): string {
  const rows: string[] = [];
  const maxId = "plan.liquefaction_gap.max_quake_pga_g";
  const thresholdId = "limits.liquefaction.zone_min_pga_g";
  const max = numbers.verified(maxId)?.value;
  const threshold = numbers.verified(thresholdId)?.value;
  if (typeof max === "number" && typeof threshold === "number" && max < threshold) {
    rows.push(`<p>Peak earthquake shaking reaches ${groundAcceleration.format(max)} g, below the toolkit’s ${groundAcceleration.format(threshold)} g threshold for a liquefaction zone.${receiptNote(numbers, maxId, thresholdId)}</p>`);
  }

  for (const [kind, label] of [["landslide", "Landslide"], ["liquefaction", "Liquefaction"]] as const) {
    const today = `today.${kind}.residents_in_zone`;
    const plan = `plan.${kind}.residents_in_zone`;
    if (grids?.[kind] || numbers.verified(today)?.value !== 0 || numbers.verified(plan)?.value !== 0) continue;
    const footprint = [`today.${kind}.built_m2_in_zone`, `plan.${kind}.built_m2_in_zone`];
    const hasZeroFootprint = footprint.every((id) => numbers.verified(id)?.value === 0);
    const count = hasZeroFootprint ? "zero residents and zero square metres of building footprint" : "zero residents";
    const receipts = receiptNote(numbers, today, plan, ...(hasZeroFootprint ? footprint : []));
    rows.push(`<p><b>${label}</b> · The toolkit counts ${count} in this zone today and in the plan.${receipts}</p>`);
  }

  const gapId = "plan.liquefaction_gap.count";
  const gaps = numbers.verified(gapId)?.value;
  if (typeof gaps === "number" && gaps > 0) {
    rows.push(`<p>The liquefaction map has gaps in ${gaps.toLocaleString("en-US")} housing districts.${receiptNote(numbers, gapId, maxId)}</p>`);
  }
  return rows.length ? `<p><b>Earthquake and ground hazards</b></p>${rows.join("")}` : "";
}

function Scene({ grids, generated, time, numbers }: LayerContext) {
  useEffect(() => legends.set("ground-hazard-evidence", () => groundHazardLegend(numbers, grids), []), [numbers, grids]);
  // On the photoreal tiles these zones are not drawn yet; the scene then shows the generated city (Twin.tsx).
  if (!generated) return null;
  return (
    <>
      {grids?.landslide ? <Zone kind="landslide" grid={grids.landslide} time={time} /> : null}
      {grids?.liquefaction ? <Zone kind="liquefaction" grid={grids.liquefaction} time={time} /> : null}
    </>
  );
}

const DAY = e1Set("day");

const layer: LayerDef = {
  id: "ground-hazards",
  order: 21,
  controls: [
    { id: "landslide", grid: "landslide", label: "Landslide zone", note: "susceptibility moderate or higher", color: DAY.hue.landslide, duration_s: 4, counter: { today: "today.landslide.residents_in_zone", plan: "plan.landslide.residents_in_zone" } },
    { id: "liquefaction", grid: "liquefaction", label: "Liquefaction zone", note: "ground that can liquefy in the 475-year earthquake", color: DAY.hue.liquefaction, duration_s: 4, counter: { today: "today.liquefaction.residents_in_zone", plan: "plan.liquefaction.residents_in_zone" } },
  ],
  Scene,
};

export default layer;
