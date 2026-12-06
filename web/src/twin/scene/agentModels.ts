import * as THREE from "three";
import { GLTFLoader, type GLTF } from "three/examples/jsm/loaders/GLTFLoader.js";
import { KTX2Loader } from "three/examples/jsm/loaders/KTX2Loader.js";
import { MeshoptDecoder } from "three/examples/jsm/libs/meshopt_decoder.module.js";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";

/**
 * Loads the pinned tevy.dev CC0 agent models from web/public/agents/ (see
 * backend/twin_api/fetch_agent_models.py and manifest.json) and prepares them for
 * GPU instancing: cars become a list of body primitives plus wheel parts
 * (spin applied per instance), people become skinned geometry whose bone
 * matrices are baked into a float texture the vertex shader samples.
 */

export interface CarModel {
  slug: string;
  weight: number;
  /** Minimum road width in metres this model may spawn on (city bus). */
  minWidth: number;
  /** Recolourable paint: instances take a per-instance colour. */
  hasPaint: boolean;
  /** Force every instance of this model to white (Valencia taxis). */
  forceWhite: boolean;
  /** Lamp and footprint layout in model space (+X forward), for lights and contact shadows. */
  lamps: CarLamps;
  near: CarLod;
  /** lod2 with wheels kept separate, used for the near tier at "efficient". */
  nearEff: CarLod;
  mid: CarLod;
}

export interface CarPart {
  geometry: THREE.BufferGeometry;
  material: THREE.Material;
  /** True when the material is the clearcoat car paint. */
  paint: boolean;
  /** Head or tail lamp material: its emissive intensity follows the time of day. */
  light?: "front" | "rear";
  /** Authored emissive intensity of a lamp material. */
  baseEmissive?: number;
}

/** Car layout in model space: +X forward, +Z to the car's left. */
export interface CarLamps {
  length: number;
  width: number;
  /** Rear end of the body (negative x). */
  rearX: number;
  frontX: number;
  /** Head lamps: x, y and half the spacing between left and right. */
  front: [number, number, number];
  rear: [number, number, number];
}

export interface WheelPart {
  geometry: THREE.BufferGeometry;
  material: THREE.Material;
  /** Rest position of the wheel node (pivot) in model space, +Z forward. */
  position: THREE.Vector3;
  rest: THREE.Quaternion;
  scale: THREE.Vector3;
  front: boolean;
  radius: number;
}

export interface CarLod {
  parts: CarPart[];
  wheels: WheelPart[];
}

export interface PersonModel {
  slug: string;
  weight: number;
  near: PersonLod;
  mid: PersonLod;
}

export interface PersonPart {
  geometry: THREE.BufferGeometry;
  material: THREE.Material;
  depthMaterial: THREE.Material;
  /** Shared uniforms of the patched materials; uTime drives the walk clip. */
  uniforms: { uTime: { value: number } }[];
}

export interface PersonLod {
  parts: PersonPart[];
  clipDuration: number;
  frames: number;
}

export interface AgentAssets {
  cars: CarModel[];
  people: PersonModel[];
}

const CAR_SPECS: { slug: string; weight: number; minWidth?: number; forceWhite?: boolean; nearLod?: number }[] = [
  { slug: "hatchback", weight: 25 },
  { slug: "estate-car", weight: 15 },
  { slug: "suv", weight: 18 },
  // lod1 is 60k triangles, over the 25k budget for the near tier; near uses lod2.
  { slug: "family-sedan", weight: 15, nearLod: 2 },
  { slug: "city-taxi", weight: 8, forceWhite: true },
  { slug: "delivery-van", weight: 9 },
  { slug: "police-car", weight: 2 },
  { slug: "pickup-truck", weight: 3 },
  { slug: "city-bus", weight: 5, minWidth: 9 },
];

const PERSON_SPECS: { slug: string; weight: number }[] = [
  { slug: "casual-walker", weight: 35 },
  { slug: "dog-walker", weight: 20 },
  { slug: "hiker", weight: 20 },
  { slug: "cyclist", weight: 15 },
  { slug: "road-worker", weight: 10 },
];

const FRONT_LAMP = /^(light_front|projector)/i;
const REAR_LAMP = /^(light_rear|lamp_red|lens_red)/i;

function lampRole(material: THREE.Material): "front" | "rear" | undefined {
  const name = material.name ?? "";
  if (FRONT_LAMP.test(name)) return "front";
  if (REAR_LAMP.test(name)) return "rear";
  return undefined;
}

/** Footprint of the whole car and the centres of its head and tail lamps. */
function carLamps(lod: CarLod): CarLamps {
  const all = new THREE.Box3();
  const box = new THREE.Box3();
  const lamp = { front: new THREE.Box3(), rear: new THREE.Box3() };
  for (const p of lod.parts) {
    p.geometry.computeBoundingBox();
    box.copy(p.geometry.boundingBox!);
    all.union(box);
    if (p.light) lamp[p.light].union(box);
  }
  for (const w of lod.wheels) {
    all.expandByPoint(w.position);
  }
  const len = all.max.x - all.min.x;
  const wid = all.max.z - all.min.z;
  const h = all.max.y - all.min.y;
  const pick = (b: THREE.Box3, end: number, sign: 1 | -1): [number, number, number] => {
    // A lamp box that spans the car's width gives the spacing; otherwise use 70 % of the width.
    if (b.isEmpty()) return [end - sign * 0.1, all.min.y + h * 0.45, wid * 0.36];
    const half = Math.max(Math.abs(b.min.z), Math.abs(b.max.z));
    return [sign > 0 ? b.max.x : b.min.x, (b.min.y + b.max.y) / 2, Math.max(0.25, half - 0.12)];
  };
  return {
    length: len,
    width: wid,
    rearX: all.min.x,
    frontX: all.max.x,
    front: pick(lamp.front, all.max.x, 1),
    rear: pick(lamp.rear, all.min.x, -1),
  };
}

const WHEEL_RE = /^wheel_(FL|FR|RL|RR)$/i;
const CLIP_FPS = 30;

function isPaint(material: THREE.Material): boolean {
  return /^paint(_.*)?$/i.test(material.name);
}

/** Clone a material so each InstancedMesh owns its shader program and uniforms. */
function cloneMaterial(material: THREE.Material): THREE.Material {
  const m = material.clone();
  const phys = m as THREE.MeshPhysicalMaterial;
  // Transmission makes the renderer draw the scene a second time for a
  // transmission pass, which roughly doubles draw calls; plain alpha glass
  // looks close enough at agent scale.
  if (typeof phys.transmission === "number" && phys.transmission > 0) {
    phys.transmission = 0;
    phys.transparent = true;
    phys.opacity = Math.min(phys.opacity ?? 1, 0.5);
    phys.depthWrite = false;
  }
  return m;
}

interface WheelNode {
  node: THREE.Object3D;
  front: boolean;
  position: THREE.Vector3;
  rest: THREE.Quaternion;
  scale: THREE.Vector3;
}

// Models face +Z; the agent matrices map +X onto the heading, so every baked
// transform is pre-rotated by 90 deg about Y.
const FWD = new THREE.Matrix4().makeRotationY(Math.PI / 2);

// One shared material for every merged non-paint part: the material colour of
// each source primitive is baked into vertex colours instead.
const TRIM_MATERIAL = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.55, metalness: 0.35 });

/** Keep only position/normal and bake the material colour into vertex colours so many primitives merge into one. */
function colorize(geo: THREE.BufferGeometry, color: THREE.Color): THREE.BufferGeometry {
  const out = new THREE.BufferGeometry();
  out.setAttribute("position", geo.getAttribute("position"));
  if (geo.getAttribute("normal")) out.setAttribute("normal", geo.getAttribute("normal"));
  if (geo.index) out.setIndex(geo.index);
  const n = out.getAttribute("position").count;
  const colors = new Float32Array(n * 3);
  const existing = geo.getAttribute("color") as THREE.BufferAttribute | undefined;
  for (let i = 0; i < n; i++) {
    colors[i * 3] = color.r * (existing ? existing.getX(i) : 1);
    colors[i * 3 + 1] = color.g * (existing ? existing.getY(i) : 1);
    colors[i * 3 + 2] = color.b * (existing ? existing.getZ(i) : 1);
  }
  out.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  return out;
}

/**
 * Strip to position/normal/uv (+index) so primitives merge regardless of
 * extra attributes. Attributes are decoded through getX/getY/getZ into
 * Float32Arrays: the GLBs use KHR_mesh_quantization, so raw Int16/normalized
 * attributes would be destroyed by applyMatrix4 and by attribute merging.
 */
function slim(geo: THREE.BufferGeometry, keepUv = false): THREE.BufferGeometry {
  const out = new THREE.BufferGeometry();
  const pos = geo.getAttribute("position") as THREE.BufferAttribute;
  const n = pos.count;
  const positions = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    positions[i * 3] = pos.getX(i);
    positions[i * 3 + 1] = pos.getY(i);
    positions[i * 3 + 2] = pos.getZ(i);
  }
  out.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  const nor = geo.getAttribute("normal") as THREE.BufferAttribute | undefined;
  if (nor) {
    const normals = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      normals[i * 3] = nor.getX(i);
      normals[i * 3 + 1] = nor.getY(i);
      normals[i * 3 + 2] = nor.getZ(i);
    }
    out.setAttribute("normal", new THREE.BufferAttribute(normals, 3));
  }
  const uv = geo.getAttribute("uv") as THREE.BufferAttribute | undefined;
  if (keepUv && uv) {
    const uvs = new Float32Array(n * 2);
    for (let i = 0; i < n; i++) {
      uvs[i * 2] = uv.getX(i);
      uvs[i * 2 + 1] = uv.getY(i);
    }
    out.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
  }
  if (geo.index) out.setIndex(geo.index.clone());
  return out;
}

function materialColor(material: THREE.Material): THREE.Color {
  return (material as THREE.MeshStandardMaterial).color ?? new THREE.Color(1, 1, 1);
}

// Materials that keep their own instanced mesh in the near tier: anything
// textured, transparent or emissive, plus the exterior detail pieces whose
// look vertex colours cannot reproduce. Flat trim and interior plastics merge.
const OWN_MATERIAL = /chrom|mirror|light|lamp|reflec|plate|badge|grill|logo|sign|livery|bar_|projector|lens|backlight|caliper|brake/i;
function needsOwnMaterial(material: THREE.Material): boolean {
  if (isPaint(material)) return true;
  const m = material as THREE.MeshStandardMaterial;
  if (m.map || m.normalMap || m.emissiveMap || m.roughnessMap || m.metalnessMap || m.alphaMap) return true;
  if (m.transparent || (m as unknown as { transmission?: number }).transmission) return true;
  if (m.emissive && (m.emissive.r + m.emissive.g + m.emissive.b) > 0.01) return true;
  return OWN_MATERIAL.test(m.name ?? "");
}

/**
 * "material" mode merges primitives by material so the model's own materials
 * and textures survive (near tier). "vertex" merges everything into one
 * paint mesh plus one vertex-coloured mesh (mid tier).
 */
function extractCarLod(gltf: GLTF, includeWheelsSeparately: boolean, mode: "material" | "vertex"): CarLod {
  const root = gltf.scene;
  root.updateMatrixWorld(true);
  const tmpM = new THREE.Matrix4();
  const wheelNodes: WheelNode[] = [];
  root.traverse((o) => {
    const m = WHEEL_RE.exec(o.name);
    if (!m) return;
    const pos = new THREE.Vector3();
    const rest = new THREE.Quaternion();
    const scl = new THREE.Vector3();
    tmpM.copy(FWD).multiply(o.matrixWorld).decompose(pos, rest, scl);
    wheelNodes.push({ node: o, front: m[1][0].toUpperCase() === "F", position: pos, rest, scale: scl });
  });
  const wheelNodeSet = new Set(wheelNodes.map((w) => w.node));

  const paintGeos: THREE.BufferGeometry[] = [];
  const trimGeos: THREE.BufferGeometry[] = [];
  const matGroups = new Map<string, { material: THREE.Material; paint: boolean; light?: "front" | "rear"; geos: THREE.BufferGeometry[] }>();
  let paintMaterial: THREE.Material | null = null;
  // Per wheel node: merged node-local geometry, so the pivot transform spins it.
  const wheelGeos = new Map<THREE.Object3D, THREE.BufferGeometry[]>();
  const inv = new THREE.Matrix4();

  root.traverse((o) => {
    const mesh = o as THREE.Mesh;
    if (!mesh.isMesh) return;
    let p: THREE.Object3D | null = mesh;
    let wheel: WheelNode | null = null;
    while (p) {
      if (wheelNodeSet.has(p)) {
        wheel = wheelNodes.find((w) => w.node === p)!;
        break;
      }
      p = p.parent;
    }
    const mat = mesh.material as THREE.Material;
    if (wheel && includeWheelsSeparately) {
      inv.copy(wheel.node.matrixWorld).invert().multiply(mesh.matrixWorld);
      const geo = colorize(slim(mesh.geometry), materialColor(mat)).applyMatrix4(inv);
      let list = wheelGeos.get(wheel.node);
      if (!list) wheelGeos.set(wheel.node, (list = []));
      list.push(geo);
      return;
    }
    // Decode to Float32 BEFORE applyMatrix4: quantized Int16 attributes would
    // be corrupted by the matrix write. uv kept for the material-mode merge.
    const geo = slim(mesh.geometry, true).applyMatrix4(tmpM.copy(FWD).multiply(mesh.matrixWorld));
    if (mode === "material" && needsOwnMaterial(mat)) {
      // One merged geometry per unique material that carries detail vertex
      // colours cannot reproduce: textures, transparency, emissive lights,
      // chrome, plates and the like. Flat dark trim and interior plastics
      // fall through to the vertex-coloured merge to bound draw calls.
      let group = matGroups.get(mat.uuid);
      if (!group) {
        const material = cloneMaterial(mat);
        if (isPaint(mat)) (material as THREE.MeshStandardMaterial).color?.set(0xffffff);
        group = { material, paint: isPaint(mat), light: lampRole(mat), geos: [] };
        matGroups.set(mat.uuid, group);
      }
      group.geos.push(geo);
      return;
    }
    if (isPaint(mat)) {
      if (!paintMaterial) {
        paintMaterial = cloneMaterial(mat);
        // The palette supplies the hue through instanceColor, so the paint
        // base colour must be white (the authored colour is one paint option).
        (paintMaterial as THREE.MeshStandardMaterial).color?.set(0xffffff);
      }
      paintGeos.push(slim(geo));
    } else {
      trimGeos.push(colorize(slim(geo), materialColor(mat)));
    }
  });

  const parts: CarPart[] = [];
  const wheels: WheelPart[] = [];
  if (paintGeos.length && paintMaterial) {
    const merged = mergeGeometries(paintGeos, false)!;
    parts.push({ geometry: merged, material: paintMaterial, paint: true });
  }
  if (mode === "material") {
    for (const group of matGroups.values()) {
      // If one primitive lacks uv, drop it from the whole group so the merge
      // stays valid (a material with a map loses it only if parts never had uv).
      const allUv = group.geos.every((g) => g.getAttribute("uv"));
      if (!allUv) for (const g of group.geos) g.deleteAttribute("uv");
      const merged = group.geos.length > 1 ? mergeGeometries(group.geos, false)! : group.geos[0];
      const baseEmissive = (group.material as THREE.MeshStandardMaterial).emissiveIntensity ?? 1;
      parts.push({ geometry: merged, material: group.material, paint: group.paint, light: group.light, baseEmissive });
    }
  }
  if (trimGeos.length) {
    const merged = mergeGeometries(trimGeos, false)!;
    parts.push({ geometry: merged, material: TRIM_MATERIAL, paint: false });
  }
  if (includeWheelsSeparately) {
    // Wheels sharing the same primitive set get deduplicated in Agents (keyed
    // by geometry), so keep one merged geometry per wheel node.
    for (const w of wheelNodes) {
      const geos = wheelGeos.get(w.node);
      if (!geos?.length) continue;
      const geo = geos.length > 1 ? mergeGeometries(geos, false)! : geos[0];
      geo.computeBoundingBox();
      const size = new THREE.Vector3();
      geo.boundingBox!.getSize(size);
      const radius = Math.max(size.x, size.y, size.z) / 2 || 0.35;
      wheels.push({ geometry: geo, material: TRIM_MATERIAL, position: w.position, rest: w.rest, scale: w.scale, front: w.front, radius: radius * Math.max(w.scale.x, w.scale.y, w.scale.z) });
    }
  }
  return { parts, wheels };
}

/** Bake an animation clip's bone matrices into a float DataTexture (frames x bones x 4 RGBA texels). */
function bakeBoneTexture(gltf: GLTF, clipName: string) {
  let found: THREE.SkinnedMesh | null = null;
  gltf.scene.traverse((o) => {
    if ((o as THREE.SkinnedMesh).isSkinnedMesh && !found) found = o as THREE.SkinnedMesh;
  });
  const skinned = found as THREE.SkinnedMesh | null;
  const clip = gltf.animations.find((c) => c.name === clipName) ?? gltf.animations[0];
  if (!skinned || !clip) return null;
  const mixer = new THREE.AnimationMixer(gltf.scene);
  const action = mixer.clipAction(clip);
  action.play();
  const skeleton = skinned.skeleton;
  const bones = skeleton.bones.length;
  const frames = Math.max(2, Math.round(clip.duration * CLIP_FPS));
  const data = new Float32Array(frames * bones * 16);
  for (let f = 0; f < frames; f++) {
    mixer.setTime((f / CLIP_FPS) % clip.duration);
    gltf.scene.updateMatrixWorld(true);
    skeleton.update();
    data.set(skeleton.boneMatrices!, f * bones * 16);
  }
  const tex = new THREE.DataTexture(data, bones * 4, frames, THREE.RGBAFormat, THREE.FloatType);
  tex.magFilter = THREE.NearestFilter;
  tex.minFilter = THREE.NearestFilter;
  tex.needsUpdate = true;
  return { tex, bones, frames, duration: clip.duration, skinned };
}

const SKIN_PARS = /* glsl */ `
attribute vec4 skinIndex;
attribute vec4 skinWeight;
attribute vec2 aAnim;
uniform sampler2D uBoneTex;
uniform vec2 uBoneTexSize;
uniform float uTime;
uniform vec3 uClip;
uniform mat4 uBindMatrix;
uniform mat4 uBindMatrixInverse;
vec4 agentBoneTexel(float bone, float frame, float k) {
  return texture2D(uBoneTex, vec2((bone * 4.0 + k + 0.5) / uBoneTexSize.x, (frame + 0.5) / uBoneTexSize.y));
}
mat4 agentBoneMatrix(float bone, float frame) {
  return mat4(
    agentBoneTexel(bone, frame, 0.0),
    agentBoneTexel(bone, frame, 1.0),
    agentBoneTexel(bone, frame, 2.0),
    agentBoneTexel(bone, frame, 3.0)
  );
}
`;

const SKIN_VERT = /* glsl */ `
{
  float frame = floor(mod((uTime + aAnim.x) * aAnim.y, uClip.x) * uClip.y);
  mat4 skin =
    skinWeight.x * agentBoneMatrix(skinIndex.x, frame) +
    skinWeight.y * agentBoneMatrix(skinIndex.y, frame) +
    skinWeight.z * agentBoneMatrix(skinIndex.z, frame) +
    skinWeight.w * agentBoneMatrix(skinIndex.w, frame);
  vec4 sv = uBindMatrix * vec4(transformed, 1.0);
  transformed = (uBindMatrixInverse * skin * sv).xyz;
}
`;

function patchSkinning(material: THREE.Material, baked: { tex: THREE.DataTexture; frames: number; duration: number; skinned: THREE.SkinnedMesh }) {
  const uniforms = {
    uBoneTex: { value: baked.tex },
    uBoneTexSize: { value: new THREE.Vector2(baked.tex.image.width, baked.tex.image.height) },
    uTime: { value: 0 },
    uClip: { value: new THREE.Vector3(baked.duration, CLIP_FPS, baked.frames) },
    uBindMatrix: { value: baked.skinned.bindMatrix.clone() },
    uBindMatrixInverse: { value: baked.skinned.bindMatrixInverse.clone() },
  };
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace("#include <skinning_pars_vertex>", SKIN_PARS)
      .replace("#include <skinning_vertex>", SKIN_VERT);
  };
  // Distinct program per patched material.
  material.customProgramCacheKey = () => `agent-skin-${baked.frames}`;
  return uniforms;
}

function extractPersonLod(gltf: GLTF): PersonLod | null {
  const baked = bakeBoneTexture(gltf, "walk");
  if (!baked) return null;
  const parts: PersonPart[] = [];
  gltf.scene.traverse((o) => {
    const mesh = o as THREE.SkinnedMesh;
    if (!mesh.isSkinnedMesh) return;
    const material = cloneMaterial(Array.isArray(mesh.material) ? mesh.material[0] : mesh.material);
    const uniforms = patchSkinning(material, baked);
    const depthMaterial = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
    const depthUniforms = patchSkinning(depthMaterial, baked);
    const geo = mesh.geometry.clone();
    geo.setAttribute("aAnim", new THREE.InstancedBufferAttribute(new Float32Array(0), 2));
    parts.push({ geometry: geo, material, depthMaterial, uniforms: [uniforms, depthUniforms] });
  });
  return { parts, clipDuration: baked.duration, frames: baked.frames };
}

const loaders = new WeakMap<THREE.WebGLRenderer, GLTFLoader>();

function loaderFor(renderer: THREE.WebGLRenderer): GLTFLoader {
  let l = loaders.get(renderer);
  if (!l) {
    const ktx2 = new KTX2Loader().setTranscoderPath("/basis/").detectSupport(renderer);
    l = new GLTFLoader().setKTX2Loader(ktx2).setMeshoptDecoder(MeshoptDecoder);
    loaders.set(renderer, l);
  }
  return l;
}

async function loadGlb(loader: GLTFLoader, slug: string, lod: number): Promise<GLTF> {
  return loader.loadAsync(`/agents/${slug}/v1/lod${lod}.glb`);
}

/** Load every pinned model once. Resolves to null when the manifest or files fail. */
export async function loadAgentAssets(renderer: THREE.WebGLRenderer): Promise<AgentAssets | null> {
  const loader = loaderFor(renderer);
  const cars: CarModel[] = [];
  const people: PersonModel[] = [];
  for (const spec of CAR_SPECS) {
    const nearLod = spec.nearLod ?? 1;
    const [nearGltf, midGltf] = await Promise.all([
      loadGlb(loader, spec.slug, nearLod),
      nearLod === 2 ? Promise.resolve(null) : loadGlb(loader, spec.slug, 2),
    ]);
    const lod2 = nearLod === 2 ? nearGltf : midGltf!;
    const mid = extractCarLod(lod2, false, "vertex");
    const near = extractCarLod(nearGltf, true, "material");
    const nearEff = nearLod === 2 ? near : extractCarLod(lod2, true, "material");
    cars.push({
      slug: spec.slug,
      weight: spec.weight,
      minWidth: spec.minWidth ?? 0,
      hasPaint: near.parts.some((p) => p.paint),
      lamps: carLamps(near),
      forceWhite: spec.forceWhite ?? false,
      near,
      nearEff,
      mid,
    });
  }
  for (const spec of PERSON_SPECS) {
    const [nearGltf, midGltf] = await Promise.all([loadGlb(loader, spec.slug, 1), loadGlb(loader, spec.slug, 2)]);
    const near = extractPersonLod(nearGltf);
    const mid = extractPersonLod(midGltf);
    if (near && mid) people.push({ slug: spec.slug, weight: spec.weight, near, mid });
  }
  return { cars, people };
}
