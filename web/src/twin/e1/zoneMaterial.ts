// One material for every zone of E1 on the ground: a flat tint inside the smoothed mask, an edge where the
// mask crosses OUTLINE_LEVEL (width from the screen-space derivative of the mask), and the form of the
// subject: three depth classes with depth lines (river), a hatch (coast), a stipple (wildfire), dashes
// (landslide), a cross-hatch (liquefaction), or tint and edge alone (heat, freed land). Hatch and stipple are drawn in screen pixels, so they keep their size at
// every distance. Nothing pulses. At golden hour heat and wildfire get a dark casing (code.ts).
//
// The layer that draws a zone keeps its data and its playback: it passes the mask (fields.ts), drives
// `uFade` (0..1) from the store and, for the coast, `uFront` (0..1) against a reveal texture.
import * as THREE from "three";
import { DEPTH_BREAKS_M, GOLDEN_CASING, OUTLINE_LEVEL, PATTERN_SPACING_PX, e1Set, type TimeOfDay } from "./code";

export type ZoneKind = "river" | "coast" | "fire" | "landslide" | "liquefaction" | "heat" | "freed";

export interface ZoneInputs {
  /** Smoothed mask (zoneMask or polygonMask in fields.ts). */
  mask: THREE.Texture;
  /** World extent of the mask: [x0, zNorth, x1, zSouth], as worldExtent() in scene/textures.ts. */
  extent: [number, number, number, number];
  /** River only: the depth grid's own byte texture and its metres per byte (grid.encoding.scale). */
  depth?: THREE.Texture;
  depthScale?: number;
  /** Coast only: order of the reveal from the sea, 0..1 per cell; cells up to `uFront` show. */
  reveal?: THREE.Texture;
}

const vertexShader = /* glsl */ `
  varying vec3 vWorld;
  void main() {
    vec4 w = modelMatrix * vec4(position, 1.0);
    vWorld = w.xyz;
    gl_Position = projectionMatrix * viewMatrix * w;
  }`;

const fragmentShader = /* glsl */ `
  uniform sampler2D uMask; uniform vec4 uExtent; uniform float uFade; uniform float uDpr; uniform float uLevel;
  uniform vec3 uFill; uniform float uFillA;
  uniform vec3 uEdge; uniform float uEdgeA; uniform float uEdgePx;
  uniform int uPattern; uniform vec3 uPat; uniform float uPatA; uniform float uPatPx; uniform float uSpacing; uniform float uDashPx;
  uniform vec3 uCasing; uniform float uCasingA; uniform float uCasingLinePx; uniform float uCasingDotPx;
  uniform int uSteps; uniform sampler2D uDepth; uniform float uDepthScale; uniform vec2 uBreaks;
  uniform vec3 uStep0; uniform vec3 uStep1; uniform vec3 uStep2;
  uniform vec3 uDepthLine; uniform float uDepthLineA; uniform float uDepthLinePx;
  uniform int uUseReveal; uniform sampler2D uReveal; uniform float uFront;
  varying vec3 vWorld;

  vec4 over(vec4 top, vec4 below) {
    float a = top.a + below.a * (1.0 - top.a);
    vec3 c = (top.rgb * top.a + below.rgb * below.a * (1.0 - top.a)) / max(a, 1e-4);
    return vec4(c, a);
  }
  // an anti-aliased line of a field at a level, px device pixels wide
  float contour(float field, float level, float px) {
    float d = abs(field - level) / max(fwidth(field), 1e-6);
    return 1.0 - smoothstep(px * 0.5 - 0.5, px * 0.5 + 0.5, d);
  }

  void main() {
    vec2 uv = vec2((vWorld.x - uExtent.x) / (uExtent.z - uExtent.x), (vWorld.z - uExtent.y) / (uExtent.w - uExtent.y));
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) discard;
    float m = texture2D(uMask, uv).r;
    float inside = clamp((m - uLevel) / max(fwidth(m), 1e-6) + 0.5, 0.0, 1.0);
    float px = uDpr;

    vec3 fill = uFill;
    float depth = 0.0;
    if (uSteps == 1) {
      depth = texture2D(uDepth, uv).r * 255.0 * uDepthScale;
      fill = depth < uBreaks.x ? uStep0 : (depth < uBreaks.y ? uStep1 : uStep2);
    }
    vec4 col = vec4(fill, uFillA * inside);
    if (uSteps == 1) {
      float dl = max(contour(depth, uBreaks.x, uDepthLinePx * px), contour(depth, uBreaks.y, uDepthLinePx * px)) * inside;
      col = over(vec4(uDepthLine, uDepthLineA * dl), col);
    }

    if (uPattern > 0) {
      vec2 p = gl_FragCoord.xy;
      float s = uSpacing * px;
      float r = uPatPx * px;
      float pat;
      float cas;
      if (uPattern == 1) {
        // hatch at 45 degrees: distance to the nearest line, across the lines
        float d = abs(fract((p.x + p.y) * 0.70710678 / s + 0.5) - 0.5) * s;
        pat = 1.0 - smoothstep(r * 0.5 - 0.5, r * 0.5 + 0.5, d);
        cas = 0.0;
      } else if (uPattern == 3) {
        // dashes along rows (landslide): short horizontal strokes, rows shifted by half a period
        float row = floor(p.y / s);
        float dy = abs(p.y - (row + 0.5) * s);
        float x = mod(p.x + mod(row, 2.0) * 0.5 * s, s);
        float dx = max(abs(x - 0.5 * s) - 0.5 * uDashPx * px, 0.0);
        pat = (1.0 - smoothstep(r * 0.5 - 0.5, r * 0.5 + 0.5, dy)) * (1.0 - smoothstep(0.0, 1.0, dx));
        cas = 0.0;
      } else if (uPattern == 4) {
        // cross-hatch at 45 and 135 degrees (liquefaction)
        float d1 = abs(fract((p.x + p.y) * 0.70710678 / s + 0.5) - 0.5) * s;
        float d2 = abs(fract((p.x - p.y) * 0.70710678 / s + 0.5) - 0.5) * s;
        pat = 1.0 - smoothstep(r * 0.5 - 0.5, r * 0.5 + 0.5, min(d1, d2));
        cas = 0.0;
      } else {
        // stipple on a staggered lattice: distance to the nearest dot of this row
        float rowH = s * 0.8660254;
        float row = floor(p.y / rowH);
        float off = mod(row, 2.0) * 0.5 * s;
        vec2 c = vec2((floor((p.x - off) / s) + 0.5) * s + off, (row + 0.5) * rowH);
        float d = length(p - c);
        pat = 1.0 - smoothstep(r - 0.5, r + 0.5, d);
        float rc = r + uCasingDotPx * px;
        cas = uCasingDotPx > 0.0 ? 1.0 - smoothstep(rc - 0.5, rc + 0.5, d) : 0.0;
      }
      col = over(vec4(uCasing, uCasingA * cas * inside), col);
      col = over(vec4(uPat, uPatA * pat * inside), col);
    }

    if (uCasingLinePx > 0.0) col = over(vec4(uCasing, uCasingA * contour(m, uLevel, (uEdgePx + 2.0 * uCasingLinePx) * px)), col);
    col = over(vec4(uEdge, uEdgeA * contour(m, uLevel, uEdgePx * px)), col);

    float shown = uFade;
    if (uUseReveal == 1) shown *= 1.0 - smoothstep(uFront - 0.01, uFront + 0.01, texture2D(uReveal, uv).r);
    col.a *= shown;
    if (col.a < 0.003) discard;
    gl_FragColor = col;
  }`;

const color = (hex: string) => new THREE.Color(hex);

/** A material for one zone. Set its colours for the time of day with setZoneTime (called here for `time`). */
export function createZoneMaterial(kind: ZoneKind, inputs: ZoneInputs, time: TimeOfDay = "day"): THREE.ShaderMaterial {
  const [x0, zN, x1, zS] = inputs.extent;
  const material = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    polygonOffset: true,
    polygonOffsetFactor: -4,
    polygonOffsetUnits: -4,
    uniforms: {
      uMask: { value: inputs.mask },
      uExtent: { value: new THREE.Vector4(x0, zN, x1, zS) },
      uFade: { value: 0 },
      uDpr: { value: 1 },
      uLevel: { value: OUTLINE_LEVEL },
      uFill: { value: color("#000000") },
      uFillA: { value: 0 },
      uEdge: { value: color("#000000") },
      uEdgeA: { value: 1 },
      uEdgePx: { value: 3 },
      uPattern: { value: 0 },
      uPat: { value: color("#000000") },
      uPatA: { value: 0 },
      uPatPx: { value: 0 },
      uSpacing: { value: PATTERN_SPACING_PX },
      uDashPx: { value: 7 },
      uCasing: { value: color(GOLDEN_CASING.color) },
      uCasingA: { value: GOLDEN_CASING.alpha },
      uCasingLinePx: { value: 0 },
      uCasingDotPx: { value: 0 },
      uSteps: { value: kind === "river" && inputs.depth ? 1 : 0 },
      uDepth: { value: inputs.depth ?? null },
      uDepthScale: { value: inputs.depthScale ?? 1 },
      uBreaks: { value: new THREE.Vector2(DEPTH_BREAKS_M[0], DEPTH_BREAKS_M[1]) },
      uStep0: { value: color("#000000") },
      uStep1: { value: color("#000000") },
      uStep2: { value: color("#000000") },
      uDepthLine: { value: color("#ffffff") },
      uDepthLineA: { value: 0 },
      uDepthLinePx: { value: 1.4 },
      uUseReveal: { value: kind === "coast" && inputs.reveal ? 1 : 0 },
      uReveal: { value: inputs.reveal ?? null },
      uFront: { value: 1 },
    },
    vertexShader,
    fragmentShader,
  });
  material.userData.e1 = kind;
  setZoneTime(material, kind, time);
  return material;
}

/** Colours and forms of a zone for a time of day: the dark set at night, the casing at golden hour. */
export function setZoneTime(material: THREE.ShaderMaterial, kind: ZoneKind, time: TimeOfDay): void {
  const s = e1Set(time);
  const u = material.uniforms;
  const set = (name: string, hex: string) => (u[name].value as THREE.Color).set(hex);
  const golden = time === "golden" && (kind === "heat" || kind === "fire");
  u.uCasingLinePx.value = golden ? GOLDEN_CASING.linePx : 0;
  u.uCasingDotPx.value = golden && kind === "fire" ? GOLDEN_CASING.dotPx : 0;
  u.uPattern.value = 0;
  u.uEdgeA.value = 1;
  u.uSpacing.value = PATTERN_SPACING_PX;
  if (kind === "river") {
    set("uFill", s.hue.river);
    u.uFillA.value = s.river.fill;
    set("uStep0", s.river.steps[0]);
    set("uStep1", s.river.steps[1]);
    set("uStep2", s.river.steps[2]);
    set("uDepthLine", s.river.depthLine.color);
    u.uDepthLineA.value = s.river.depthLine.alpha;
    u.uDepthLinePx.value = s.river.depthLine.px;
    set("uEdge", s.river.edge);
    u.uEdgePx.value = s.river.edgePx;
  } else if (kind === "coast") {
    set("uFill", s.hue.coast);
    u.uFillA.value = s.coast.fill;
    set("uEdge", s.coast.line);
    u.uEdgePx.value = s.coast.edgePx;
    u.uPattern.value = 1;
    set("uPat", s.coast.line);
    u.uPatA.value = s.coast.hatch.alpha;
    u.uPatPx.value = s.coast.hatch.px;
  } else if (kind === "fire") {
    set("uFill", s.hue.fire);
    u.uFillA.value = s.fire.fill;
    set("uEdge", s.hue.fire);
    u.uEdgePx.value = s.fire.edgePx;
    u.uPattern.value = 2;
    set("uPat", s.hue.fire);
    u.uPatA.value = s.fire.dot.alpha;
    u.uPatPx.value = s.fire.dot.radiusPx;
  } else if (kind === "landslide") {
    set("uFill", s.hue.landslide);
    u.uFillA.value = s.landslide.fill;
    set("uEdge", s.hue.landslide);
    u.uEdgePx.value = s.landslide.edgePx;
    u.uPattern.value = 3;
    set("uPat", s.hue.landslide);
    u.uPatA.value = s.landslide.dash.alpha;
    u.uPatPx.value = s.landslide.dash.px;
    u.uDashPx.value = s.landslide.dash.lengthPx;
  } else if (kind === "liquefaction") {
    set("uFill", s.hue.liquefaction);
    u.uFillA.value = s.liquefaction.fill;
    set("uEdge", s.hue.liquefaction);
    u.uEdgePx.value = s.liquefaction.edgePx;
    u.uPattern.value = 4;
    set("uPat", s.hue.liquefaction);
    u.uPatA.value = s.liquefaction.cross.alpha;
    u.uPatPx.value = s.liquefaction.cross.px;
    u.uSpacing.value = PATTERN_SPACING_PX * 1.25;
  } else if (kind === "heat") {
    set("uFill", s.hue.heat);
    u.uFillA.value = s.heat.fill;
    set("uEdge", s.hue.heat);
    u.uEdgePx.value = s.heat.edgePx;
  } else {
    set("uFill", s.plan.freed);
    u.uFillA.value = s.plan.freedFill;
    set("uEdge", s.hue.plan);
    u.uEdgeA.value = s.plan.edge.alpha;
    u.uEdgePx.value = s.plan.edge.px;
  }
}
