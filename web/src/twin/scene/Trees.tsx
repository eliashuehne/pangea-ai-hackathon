import { useFrame } from "@react-three/fiber";
import { MODEL, MODEL_TREES } from "../look";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { mergeGeometries } from "three/examples/jsm/utils/BufferGeometryUtils.js";
import type { CityTrees } from "../api";

const TILE = 800;
const DRAW_DISTANCE = 4500;

function crownGeometry(): THREE.BufferGeometry {
  // A lumpy low-poly crown: two overlapping icospheres with jittered vertices.
  const a = new THREE.IcosahedronGeometry(1, 1);
  const b = new THREE.IcosahedronGeometry(0.75, 1).translate(0.35, 0.35, -0.2);
  const g = mergeGeometries([a, b])!;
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

/** Instanced trees in tiles; tiles beyond the draw distance from the view target are hidden. */
export function Trees({ data, target }: { data: CityTrees; target: React.RefObject<THREE.Vector3> }) {
  const group = useRef<THREE.Group>(null);
  const tiles = useMemo<Tile[]>(() => {
    const trunkGeo = new THREE.CylinderGeometry(0.12, 0.2, 1, 6).translate(0, 0.5, 0);
    const crownGeo = crownGeometry();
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
    const greens = (MODEL ? MODEL_TREES : ["#3f5d2a", "#4b6b30", "#56763a", "#5f7f3d", "#3a5531", "#6b8445"]).map((c) => new THREE.Color(c));
    const color = new THREE.Color();
    const out: Tile[] = [];
    for (const [key, list] of buckets) {
      const [i, j] = key.split(":").map(Number);
      const trunks = new THREE.InstancedMesh(trunkGeo, trunkMat, list.length);
      const crowns = new THREE.InstancedMesh(crownGeo, crownMat, list.length);
      list.forEach(([x, y, h], k) => {
        const z = -y;
        const r = Math.abs(Math.sin(x * 0.37 + y * 0.71));
        const crownR = Math.max(1.6, h * (0.28 + 0.1 * r));
        const trunkH = h - crownR * 1.1;
        m.compose(new THREE.Vector3(x, 0, z), q, new THREE.Vector3(1 + h / 20, Math.max(trunkH, 1.2), 1 + h / 20));
        trunks.setMatrixAt(k, m);
        q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), r * 6.28);
        m.compose(new THREE.Vector3(x, h - crownR * 0.9, z), q, new THREE.Vector3(crownR, crownR * (0.85 + 0.2 * r), crownR));
        crowns.setMatrixAt(k, m);
        q.identity();
        color.copy(greens[Math.floor(r * greens.length) % greens.length]).multiplyScalar(MODEL ? 0.95 + 0.1 * r : 0.85 + 0.3 * r);
        crowns.setColorAt(k, color);
      });
      for (const mesh of [trunks, crowns]) {
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        mesh.computeBoundingSphere();
      }
      out.push({ center: new THREE.Vector3((i + 0.5) * TILE, 0, (j + 0.5) * TILE), trunks, crowns });
    }
    return out;
  }, [data]);

  useFrame(({ camera }) => {
    const t = target.current;
    if (!t) return;
    const reach = Math.max(DRAW_DISTANCE, camera.position.distanceTo(t) * 1.6);
    for (const tile of tiles) {
      const visible = tile.center.distanceTo(t) < reach;
      tile.trunks.visible = visible;
      tile.crowns.visible = visible;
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
