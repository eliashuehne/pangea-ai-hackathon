import { useFrame } from "@react-three/fiber";
import { MODEL, MODEL_TREES } from "../look";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { CityTrees } from "../api";
import { shared, shrinkAtCityEdge } from "../materials";
import { TREE_LIMITS, type AssetDetail, type ShadowQuality, type TreeDetail } from "../viewPreferences";

const TILE = 800;

function modelCrownGeometry(detail: AssetDetail): THREE.BufferGeometry {
  const sub = detail === "high" ? 1 : 0;
  const a = new THREE.IcosahedronGeometry(1, sub);
  const b = new THREE.IcosahedronGeometry(0.75, sub).translate(0.35, 0.35, -0.2);
  const g = mergeGeometries([a, b])!;
  a.dispose();
  b.dispose();
  const pos = g.attributes.position as THREE.BufferAttribute;
  for (let i = 0; i < pos.count; i++) {
    const s = 1 + (Math.sin(pos.getX(i) * 9.1 + pos.getY(i) * 5.3 + pos.getZ(i) * 7.7) * 0.5) * 0.18;
    pos.setXYZ(i, pos.getX(i) * s, pos.getY(i) * s, pos.getZ(i) * s);
  }
  g.computeVertexNormals();
  return g;
}

/** Procedural Mediterranean foliage cluster texture with crisp alpha cutouts and inner leaf depth. */
function createLeafClusterTexture(): THREE.CanvasTexture {
  const size = 256;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext("2d")!;
  ctx.clearRect(0, 0, size, size);

  let seed = 1337;
  const rand = () => {
    seed = (seed * 1664525 + 1013904223) >>> 0;
    return seed / 4294967296;
  };

  // Draw layered leaf sprigs kept safely inside the quad margins so edges never clip
  const count = 130;
  for (let i = 0; i < count; i++) {
    const ang = rand() * Math.PI * 2;
    const rad = Math.pow(rand(), 0.65) * (size * 0.31);
    const cx = size * 0.5 + Math.cos(ang) * rad;
    const cy = size * 0.5 + Math.sin(ang) * rad;
    const leafLen = 12 + rand() * 14;
    const leafWid = 6 + rand() * 7;
    const rot = ang + (rand() - 0.5) * 1.4;

    const shade = 0.52 + 0.48 * (1 - rad / (size * 0.42)) * 0.5 + rand() * 0.38;
    const r = Math.min(255, Math.round(210 * shade));
    const g = Math.min(255, Math.round(232 * shade));
    const b = Math.min(255, Math.round(188 * shade));

    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(rot);
    ctx.fillStyle = `rgb(${r},${g},${b})`;
    ctx.beginPath();
    ctx.ellipse(0, 0, leafLen, leafWid, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.magFilter = THREE.LinearFilter;
  tex.generateMipmaps = true;
  tex.anisotropy = 4;
  tex.needsUpdate = true;
  return tex;
}

/** Procedural bark texture for close-up tree trunks. */
function createBarkTexture(): THREE.CanvasTexture {
  const w = 64, h = 128;
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d")!;
  ctx.fillStyle = "#5c4a3a";
  ctx.fillRect(0, 0, w, h);
  let seed = 42;
  const rand = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
  for (let i = 0; i < 160; i++) {
    const x = rand() * w;
    const y = rand() * h;
    const lw = 1 + rand() * 2.5;
    const lh = 12 + rand() * 28;
    ctx.fillStyle = rand() > 0.5 ? "rgba(35,26,18,0.45)" : "rgba(130,108,84,0.3)";
    ctx.fillRect(x, y, lw, lh);
  }
  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.needsUpdate = true;
  return tex;
}

/**
 * Multi-card foliage crown with outward-bent spherical vertex normals and inner canopy AO.
 * Reads softly from both aerial and street-level angles without a faceted icosphere silhouette.
 */
function foliageCrownGeometry(detail: AssetDetail): THREE.BufferGeometry {
  const cards: THREE.BufferGeometry[] = [];
  const addCard = (rx: number, ry: number, rz: number, sx: number, sy: number, tx: number, ty: number, tz: number) => {
    const p = new THREE.PlaneGeometry(sx, sy, 1, 1);
    p.rotateX(rx);
    p.rotateY(ry);
    p.rotateZ(rz);
    p.translate(tx, ty, tz);
    cards.push(p);
  };

  // Two horizontal layered planes for dense top-down coverage
  addCard(-Math.PI / 2, 0, 0.2, 2.0, 2.0, 0, 0.2, 0);
  addCard(-Math.PI / 2, 0, 1.3, 1.7, 1.7, 0.08, -0.18, -0.05);

  // Vertical & tilted radial cards for natural 3D volume at street level
  const ring = detail === "high" ? 7 : 5;
  for (let i = 0; i < ring; i++) {
    const yaw = (i / ring) * Math.PI + (i % 2) * 0.22;
    const tilt = (i % 2 === 0 ? 0.35 : -0.35);
    const s = 1.75 + (i % 3) * 0.14;
    addCard(tilt, yaw, (i * 0.7) % 1.0, s, s * 0.92, Math.sin(yaw) * 0.08, (i % 2) * 0.12 - 0.04, Math.cos(yaw) * 0.08);
  }
  if (detail === "high") {
    addCard(0.55, 0.4, 0.2, 1.45, 1.45, 0.25, 0.35, 0.15);
    addCard(-0.55, 2.1, -0.3, 1.45, 1.45, -0.22, 0.32, -0.18);
  }

  const g = mergeGeometries(cards)!;
  for (const c of cards) c.dispose();

  // Bend vertex normals outward from slightly below canopy center for smooth volumetric sun/sky shading,
  // and encode subtle inner canopy AO into vertex colors.
  const pos = g.attributes.position as THREE.BufferAttribute;
  const nor = g.attributes.normal as THREE.BufferAttribute;
  const col = new Float32Array(pos.count * 3);
  const v = new THREE.Vector3();
  const center = new THREE.Vector3(0, -0.25, 0);
  for (let i = 0; i < pos.count; i++) {
    v.set(pos.getX(i), pos.getY(i), pos.getZ(i));
    const dist = v.length();
    v.sub(center).normalize();
    nor.setXYZ(i, v.x, v.y, v.z);
    const ao = Math.min(1, 0.62 + 0.38 * Math.min(1, dist / 1.15));
    col[i * 3] = ao;
    col[i * 3 + 1] = ao;
    col[i * 3 + 2] = ao;
  }
  nor.needsUpdate = true;
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  return g;
}

interface Tile {
  center: THREE.Vector3;
  trunks: THREE.InstancedMesh;
  crowns: THREE.InstancedMesh;
}

/**
 * Instanced trees in tiles with frustum culling, separate trunk/crown draw
 * distances, and shadow-distance cutoff so distant trees stay cheap.
 */
export function Trees({
  data,
  target,
  treeDetail = "medium",
  assetDetail = "efficient",
  shadows = "high",
}: {
  data: CityTrees;
  target: React.RefObject<THREE.Vector3>;
  treeDetail?: TreeDetail;
  assetDetail?: AssetDetail;
  shadows?: ShadowQuality;
}) {
  const group = useRef<THREE.Group>(null);
  const { tiles, resources } = useMemo(() => {
    const trunkGeo = new THREE.CylinderGeometry(0.11, 0.22, 1, assetDetail === "high" ? 7 : 5).translate(0, 0.5, 0);
    const crownGeo = MODEL ? modelCrownGeometry(assetDetail) : foliageCrownGeometry(assetDetail);
    const disposables: { dispose: () => void }[] = [trunkGeo, crownGeo];

    const opaqueDepthMat = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking });
    let trunkMat: THREE.MeshStandardMaterial;
    let crownMat: THREE.MeshStandardMaterial;
    let crownDepthMat = opaqueDepthMat;

    if (MODEL) {
      trunkMat = new THREE.MeshStandardMaterial({ color: "#b08a66", roughness: 0.95 });
      crownMat = new THREE.MeshStandardMaterial({ roughness: 0.82, metalness: 0, flatShading: true });
    } else {
      const leafTex = createLeafClusterTexture();
      const barkTex = createBarkTexture();
      disposables.push(leafTex, barkTex);
      trunkMat = new THREE.MeshStandardMaterial({ map: barkTex, roughness: 0.95 });
      crownMat = new THREE.MeshStandardMaterial({
        map: leafTex,
        alphaTest: 0.36,
        side: THREE.DoubleSide,
        vertexColors: true,
        roughness: 0.78,
        metalness: 0,
      });
      crownMat.onBeforeCompile = (shader) => {
        shader.uniforms.uTime = shared.uTime;
        shader.vertexShader = shader.vertexShader
          .replace("#include <common>", "#include <common>\nuniform float uTime;")
          .replace(
            "#include <begin_vertex>",
            `#include <begin_vertex>
            #ifdef USE_INSTANCING
              float wPhase = instanceMatrix[3][0] * 0.25 + instanceMatrix[3][2] * 0.31;
              float sway = sin(uTime * 1.35 + wPhase) * 0.045 * max(0.0, position.y + 0.5);
              transformed.x += sway;
              transformed.z += sway * 0.6;
            #endif`,
          );
      };
      crownMat.customProgramCacheKey = () => "tree-foliage-v2";

      crownDepthMat = new THREE.MeshDepthMaterial({
        depthPacking: THREE.RGBADepthPacking,
        map: leafTex,
        alphaTest: 0.36,
        side: THREE.DoubleSide,
      });
      disposables.push(crownDepthMat);
    }
    shrinkAtCityEdge(trunkMat, "trunk");
    shrinkAtCityEdge(crownMat, "crown");
    shrinkAtCityEdge(opaqueDepthMat, "opaque-depth");
    if (crownDepthMat !== opaqueDepthMat) shrinkAtCityEdge(crownDepthMat, "crown-depth");
    disposables.push(trunkMat, crownMat, opaqueDepthMat);

    const buckets = new Map<string, number[][]>();
    for (const t of data.trees) {
      const key = `${Math.floor(t[0] / TILE)}:${Math.floor(-t[1] / TILE)}`;
      let list = buckets.get(key);
      if (!list) buckets.set(key, (list = []));
      list.push(t);
    }
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const yAxis = new THREE.Vector3(0, 1, 0);
    const posVec = new THREE.Vector3();
    const scaleVec = new THREE.Vector3();
    const greens = (MODEL ? MODEL_TREES : ["#476830", "#557636", "#60813e", "#698a44", "#3d5c2b", "#718f4b", "#5c7a3b"]).map((c) => new THREE.Color(c));
    const color = new THREE.Color();
    const out: Tile[] = [];
    for (const [key, list] of buckets) {
      const [i, j] = key.split(":").map(Number);
      const trunks = new THREE.InstancedMesh(trunkGeo, trunkMat, list.length);
      const crowns = new THREE.InstancedMesh(crownGeo, crownMat, list.length);
      trunks.customDepthMaterial = opaqueDepthMat;
      crowns.customDepthMaterial = crownDepthMat;
      for (let k = 0; k < list.length; k++) {
        const [x, y, h] = list[k];
        const z = -y;
        const r = Math.abs(Math.sin(x * 0.37 + y * 0.71));
        const crownR = Math.max(1.7, h * (0.3 + 0.11 * r));
        const trunkH = h - crownR * 1.05;
        q.identity();
        posVec.set(x, 0, z);
        scaleVec.set(1 + h / 20, Math.max(trunkH, 1.2), 1 + h / 20);
        m.compose(posVec, q, scaleVec);
        trunks.setMatrixAt(k, m);
        q.setFromAxisAngle(yAxis, r * 6.28);
        posVec.set(x, h - crownR * 0.85, z);
        scaleVec.set(crownR, crownR * (0.85 + 0.22 * r), crownR);
        m.compose(posVec, q, scaleVec);
        crowns.setMatrixAt(k, m);
        color.copy(greens[Math.floor(r * greens.length) % greens.length]).multiplyScalar(MODEL ? 0.95 + 0.1 * r : 0.85 + 0.32 * r);
        crowns.setColorAt(k, color);
      }
      for (const mesh of [trunks, crowns]) {
        mesh.computeBoundingSphere();
      }
      out.push({ center: new THREE.Vector3((i + 0.5) * TILE, 0, (j + 0.5) * TILE), trunks, crowns });
    }
    return { tiles: out, resources: disposables };
  }, [data, assetDetail]);

  useEffect(() => {
    return () => {
      for (const r of resources) r.dispose();
    };
  }, [resources]);

  const scratch = useMemo(() => ({ projScreen: new THREE.Matrix4(), frustum: new THREE.Frustum() }), []);

  useFrame(({ camera }) => {
    const t = target.current;
    if (!t) return;
    camera.updateMatrixWorld();
    scratch.projScreen.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    scratch.frustum.setFromProjectionMatrix(scratch.projScreen);

    const limits = TREE_LIMITS[treeDetail];
    const camDist = camera.position.distanceTo(t);
    const crownReach =
      treeDetail === "low"
        ? limits.crownDistance
        : Math.min(limits.crownDistance * 1.5, Math.max(limits.crownDistance, camDist * 1.35));
    const shadowsEnabled = shadows !== "off";
    const castCanopyShadow = shadowsEnabled && limits.shadowDistance > 0;
    const castTrunkShadow = shadows === "ultra";

    for (const tile of tiles) {
      const dist = tile.center.distanceTo(t);
      const inRange = dist < crownReach;
      const inFrustum = inRange && (dist < TILE * 1.5 || !tile.crowns.boundingSphere || scratch.frustum.intersectsSphere(tile.crowns.boundingSphere));
      tile.crowns.visible = inFrustum;
      tile.trunks.visible = inFrustum && dist < limits.trunkDistance;
      tile.crowns.receiveShadow = shadowsEnabled;
      tile.trunks.receiveShadow = shadowsEnabled;
      tile.crowns.castShadow = castCanopyShadow && dist < limits.shadowDistance;
      tile.trunks.castShadow = castTrunkShadow && dist < 700;
    }
  });

  return (
    <group ref={group}>
      {tiles.map((t, i) => (
        <group key={i}>
          <primitive object={t.trunks} />
          <primitive object={t.crowns} />
        </group>
      ))}
    </group>
  );
}
