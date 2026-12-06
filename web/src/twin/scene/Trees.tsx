import { useFrame } from "@react-three/fiber";
import { MODEL, MODEL_TREES } from "../look";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { CityTrees } from "../api";
import { TREE_LIMITS, type AssetDetail, type ShadowQuality, type TreeDetail } from "../viewPreferences";

const TILE = 800;

function crownGeometry(detail: AssetDetail): THREE.BufferGeometry {
  // A lumpy low-poly crown: two overlapping icospheres with jittered vertices.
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
    const trunkGeo = new THREE.CylinderGeometry(0.12, 0.2, 1, assetDetail === "high" ? 6 : 5).translate(0, 0.5, 0);
    const crownGeo = crownGeometry(assetDetail);
    const trunkMat = new THREE.MeshStandardMaterial({ color: MODEL ? "#b08a66" : "#5b4636", roughness: 0.95 });
    const crownMat = new THREE.MeshStandardMaterial({ roughness: 0.82, metalness: 0, flatShading: true });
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
    const greens = (MODEL ? MODEL_TREES : ["#3f5d2a", "#4b6b30", "#56763a", "#5f7f3d", "#3a5531", "#6b8445"]).map((c) => new THREE.Color(c));
    const color = new THREE.Color();
    const out: Tile[] = [];
    for (const [key, list] of buckets) {
      const [i, j] = key.split(":").map(Number);
      const trunks = new THREE.InstancedMesh(trunkGeo, trunkMat, list.length);
      const crowns = new THREE.InstancedMesh(crownGeo, crownMat, list.length);
      for (let k = 0; k < list.length; k++) {
        const [x, y, h] = list[k];
        const z = -y;
        const r = Math.abs(Math.sin(x * 0.37 + y * 0.71));
        const crownR = Math.max(1.6, h * (0.28 + 0.1 * r));
        const trunkH = h - crownR * 1.1;
        q.identity();
        posVec.set(x, 0, z);
        scaleVec.set(1 + h / 20, Math.max(trunkH, 1.2), 1 + h / 20);
        m.compose(posVec, q, scaleVec);
        trunks.setMatrixAt(k, m);
        q.setFromAxisAngle(yAxis, r * 6.28);
        posVec.set(x, h - crownR * 0.9, z);
        scaleVec.set(crownR, crownR * (0.85 + 0.2 * r), crownR);
        m.compose(posVec, q, scaleVec);
        crowns.setMatrixAt(k, m);
        color.copy(greens[Math.floor(r * greens.length) % greens.length]).multiplyScalar(MODEL ? 0.95 + 0.1 * r : 0.85 + 0.3 * r);
        crowns.setColorAt(k, color);
      }
      for (const mesh of [trunks, crowns]) {
        mesh.computeBoundingSphere();
      }
      out.push({ center: new THREE.Vector3((i + 0.5) * TILE, 0, (j + 0.5) * TILE), trunks, crowns });
    }
    return { tiles: out, resources: [trunkGeo, crownGeo, trunkMat, crownMat] as const };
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
