import * as THREE from "three";

/**
 * Cheap per-agent effects drawn as one instanced draw call each:
 * - contact shadows: a soft dark footprint under every car and person near the camera,
 * - lamp flares: camera-facing glow sprites at head and tail lamps (night, brakes),
 * - light pools: headlight beams and red tail glow painted on the road.
 * Each buffer is filled per frame by Agents through the push* helpers.
 */

const QUAD = new THREE.PlaneGeometry(1, 1);

function instancedQuad(cap: number, attrs: Record<string, number>): THREE.InstancedBufferGeometry {
  const g = new THREE.InstancedBufferGeometry();
  g.index = QUAD.index;
  g.setAttribute("position", QUAD.getAttribute("position"));
  g.setAttribute("uv", QUAD.getAttribute("uv"));
  for (const [name, size] of Object.entries(attrs)) {
    const a = new THREE.InstancedBufferAttribute(new Float32Array(cap * size), size);
    a.setUsage(THREE.DynamicDrawUsage);
    g.setAttribute(name, a);
  }
  g.instanceCount = 0;
  return g;
}

export interface FxBuffer {
  mesh: THREE.Mesh<THREE.InstancedBufferGeometry, THREE.ShaderMaterial>;
  cap: number;
  n: number;
}

function fxMesh(geometry: THREE.InstancedBufferGeometry, material: THREE.ShaderMaterial, cap: number, order: number): FxBuffer {
  const mesh = new THREE.Mesh(geometry, material);
  mesh.frustumCulled = false;
  mesh.renderOrder = order;
  return { mesh, cap, n: 0 };
}

/**
 * Ground quad: aCenter (x, y, z), aAxis (heading x, z), aSize (length, width),
 * aShape (x: shadow strength or light intensity, y: softness).
 */
const GROUND_VERT = /* glsl */ `
attribute vec3 aCenter;
attribute vec2 aAxis;
attribute vec2 aSize;
attribute vec4 aColor;
varying vec2 vUv;
varying vec4 vColor;
void main() {
  vUv = uv;
  vColor = aColor;
  vec2 local = position.xy * aSize;
  vec3 world = aCenter + vec3(aAxis.x, 0.0, aAxis.y) * local.x + vec3(-aAxis.y, 0.0, aAxis.x) * local.y;
  gl_Position = projectionMatrix * viewMatrix * vec4(world, 1.0);
}
`;

/** Soft rounded-rectangle footprint, darkest under the body. */
const SHADOW_FRAG = /* glsl */ `
varying vec2 vUv;
varying vec4 vColor;
void main() {
  vec2 p = abs(vUv * 2.0 - 1.0);
  float r = pow(pow(p.x, 4.0) + pow(p.y, 4.0), 0.25);
  float a = (1.0 - smoothstep(vColor.y, 1.0, r)) * vColor.x;
  gl_FragColor = vec4(0.0, 0.0, 0.0, a);
}
`;

/** Headlight beam: bright near the car, widening and fading ahead. uv.x runs along the beam. */
const BEAM_FRAG = /* glsl */ `
varying vec2 vUv;
varying vec4 vColor;
void main() {
  float along = vUv.x;
  float across = abs(vUv.y * 2.0 - 1.0);
  float spread = mix(0.4, 1.0, along);
  float side = 1.0 - smoothstep(spread * 0.1, spread, across);
  side *= side;
  float fall = smoothstep(0.0, 0.2, along) * pow(1.0 - along, 2.2);
  gl_FragColor = vec4(vColor.rgb * vColor.a * side * fall, 1.0);
}
`;

/** Camera-facing sprite: aCenter, aColor (rgb, intensity), aSize.x radius in metres. */
const FLARE_VERT = /* glsl */ `
attribute vec3 aCenter;
attribute vec4 aColor;
attribute vec2 aSize;
varying vec2 vUv;
varying vec4 vColor;
void main() {
  vUv = uv;
  vColor = aColor;
  vec4 mv = viewMatrix * vec4(aCenter, 1.0);
  // Pull the sprite towards the camera so it is not swallowed by the lamp housing.
  mv.xyz += normalize(-mv.xyz) * 0.35;
  mv.xy += position.xy * aSize.x;
  gl_Position = projectionMatrix * mv;
}
`;

const FLARE_FRAG = /* glsl */ `
varying vec2 vUv;
varying vec4 vColor;
void main() {
  vec2 p = vUv * 2.0 - 1.0;
  float d = dot(p, p);
  float core = exp(-d * 18.0);
  float halo = exp(-d * 3.5) * 0.35;
  gl_FragColor = vec4(vColor.rgb * vColor.a * (core * 2.5 + halo), 1.0);
}
`;

export interface AgentFx {
  shadows: FxBuffer;
  beams: FxBuffer;
  flares: FxBuffer;
  group: THREE.Group;
  dispose(): void;
}

export function createAgentFx(shadowCap: number, lightCap: number): AgentFx {
  const shadows = fxMesh(
    instancedQuad(shadowCap, { aCenter: 3, aAxis: 2, aSize: 2, aColor: 4 }),
    new THREE.ShaderMaterial({
      vertexShader: GROUND_VERT,
      fragmentShader: SHADOW_FRAG,
      transparent: true,
      side: THREE.DoubleSide,
      depthWrite: false,
      polygonOffset: true,
      polygonOffsetFactor: -2,
      polygonOffsetUnits: -2,
    }),
    shadowCap,
    1,
  );
  const beams = fxMesh(
    instancedQuad(lightCap * 2, { aCenter: 3, aAxis: 2, aSize: 2, aColor: 4 }),
    new THREE.ShaderMaterial({
      vertexShader: GROUND_VERT,
      fragmentShader: BEAM_FRAG,
      transparent: true,
      side: THREE.DoubleSide,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      polygonOffset: true,
      polygonOffsetFactor: -3,
      polygonOffsetUnits: -3,
    }),
    lightCap * 2,
    2,
  );
  const flares = fxMesh(
    instancedQuad(lightCap * 4, { aCenter: 3, aSize: 2, aColor: 4 }),
    new THREE.ShaderMaterial({
      vertexShader: FLARE_VERT,
      fragmentShader: FLARE_FRAG,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    }),
    lightCap * 4,
    3,
  );
  for (const b of [shadows, beams, flares]) b.mesh.geometry.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 1e9);
  const group = new THREE.Group();
  group.add(shadows.mesh, beams.mesh, flares.mesh);
  return {
    shadows,
    beams,
    flares,
    group,
    dispose() {
      for (const b of [shadows, beams, flares]) {
        b.mesh.geometry.dispose();
        b.mesh.material.dispose();
      }
    },
  };
}

export function beginFx(fx: AgentFx) {
  fx.shadows.n = 0;
  fx.beams.n = 0;
  fx.flares.n = 0;
}

export function endFx(fx: AgentFx) {
  for (const b of [fx.shadows, fx.beams, fx.flares]) {
    const g = b.mesh.geometry;
    g.instanceCount = b.n;
    b.mesh.visible = b.n > 0;
    for (const name of ["aCenter", "aAxis", "aSize", "aColor"]) {
      const a = g.getAttribute(name) as THREE.InstancedBufferAttribute | undefined;
      if (!a) continue;
      a.clearUpdateRanges();
      a.addUpdateRange(0, b.n * a.itemSize);
      a.needsUpdate = true;
    }
  }
}

function attr(b: FxBuffer, name: string) {
  return (b.mesh.geometry.getAttribute(name) as THREE.InstancedBufferAttribute).array as Float32Array;
}

/** Ground quad centred at (x, y, z) along heading (hx, hz). */
export function pushGround(
  b: FxBuffer,
  x: number, y: number, z: number,
  hx: number, hz: number,
  length: number, width: number,
  r: number, g: number, bl: number, a: number,
) {
  if (b.n >= b.cap) return;
  const i = b.n++;
  const c = attr(b, "aCenter");
  c[i * 3] = x; c[i * 3 + 1] = y; c[i * 3 + 2] = z;
  const ax = attr(b, "aAxis");
  ax[i * 2] = hx; ax[i * 2 + 1] = hz;
  const s = attr(b, "aSize");
  s[i * 2] = length; s[i * 2 + 1] = width;
  const col = attr(b, "aColor");
  col[i * 4] = r; col[i * 4 + 1] = g; col[i * 4 + 2] = bl; col[i * 4 + 3] = a;
}

export function pushFlare(b: FxBuffer, x: number, y: number, z: number, radius: number, r: number, g: number, bl: number, a: number) {
  if (b.n >= b.cap) return;
  const i = b.n++;
  const c = attr(b, "aCenter");
  c[i * 3] = x; c[i * 3 + 1] = y; c[i * 3 + 2] = z;
  const s = attr(b, "aSize");
  s[i * 2] = radius; s[i * 2 + 1] = 0;
  const col = attr(b, "aColor");
  col[i * 4] = r; col[i * 4 + 1] = g; col[i * 4 + 2] = bl; col[i * 4 + 3] = a;
}

/** 0 by day, a little at golden hour (dipped lights on), 1 at night. */
export function nightFactor(time: "day" | "golden" | "night" | undefined): number {
  return time === "night" ? 1 : time === "golden" ? 0.3 : 0;
}
