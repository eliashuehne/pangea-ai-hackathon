import * as THREE from 'three';

// Aerial photo tiles for close views on the aerial ground (building block for any three.js scene).
//
// The saved photos stay below as the ground that works without a network. With a network, tiles of
// the same service lie on top around the point the camera looks at and sharpen the close view.
// A tile that fails to load is skipped, so the scene never depends on the network.
//
// Usage:
//   const tiles = createPhotoTiles({ origin, source, seaLon });
//   scene.add(tiles.group);
//   each frame: tiles.update({ target, distance, fovDeg, viewportHeight, on, dt });
//   tiles.pending is the number of tiles still loading (0: the view is complete).

const EARTH_M = 40075016.686; // circumference at the equator, Web Mercator
const TILE_PX = 256;

const lonOf = (x, z) => (x / 2 ** z) * 360 - 180;
const latOf = (y, z) => (Math.atan(Math.sinh(Math.PI - (2 * Math.PI * y) / 2 ** z)) * 180) / Math.PI;
const xOf = (lon, z) => Math.floor(((lon + 180) / 360) * 2 ** z);
const yOf = (lat, z) => Math.floor(((1 - Math.asinh(Math.tan((lat * Math.PI) / 180)) / Math.PI) / 2) * 2 ** z);

/**
 * origin  {lon, lat, m_per_deg_lon, m_per_deg_lat}: the local frame of the scene (X east, Z south, metres)
 * source  {url with {z} {x} {y}, minZoom, maxZoom, maxRadius_m, radiusFactor, maxTiles, maxLoading, cache, fade_s}
 * seaLon  east of this longitude the dark flat "no photo" colour of a tile becomes transparent
 */
export function createPhotoTiles({ origin, source, seaLon }) {
  const group = new THREE.Group();
  const loader = new THREE.TextureLoader();
  loader.setCrossOrigin('anonymous');
  const tiles = new Map(); // "z/x/y" -> tile
  const queue = [];
  let loading = 0;
  let lastKey = '';
  let stamp = 0;
  let needed = new Set();
  let zoomShown = -1;

  const toScene = (lon, lat) => [(lon - origin.lon) * origin.m_per_deg_lon, -(lat - origin.lat) * origin.m_per_deg_lat];

  function makeTile(z, x, y) {
    const w = lonOf(x, z), e = lonOf(x + 1, z), n = latOf(y, z), s = latOf(y + 1, z);
    const [x0, zN] = toScene(w, n);
    const [x1, zS] = toScene(e, s);
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(new Float32Array([x0, 0, zS, x1, 0, zS, x1, 0, zN, x0, 0, zN]), 3));
    g.setAttribute('normal', new THREE.BufferAttribute(new Float32Array([0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0]), 3));
    g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array([0, 0, 1, 0, 1, 1, 0, 1]), 2));
    g.setIndex([0, 1, 2, 0, 2, 3]);
    const m = new THREE.MeshStandardMaterial({ roughness: 1, metalness: 0, transparent: true, depthWrite: false, opacity: 0 });
    if (e > seaLon) {
      // The aerial survey ends a little offshore; there the tiles show one dark flat colour.
      m.onBeforeCompile = (sh) => {
        sh.fragmentShader = sh.fragmentShader.replace(
          '#include <map_fragment>',
          '#include <map_fragment>\n\tif ( max( max( diffuseColor.r, diffuseColor.g ), diffuseColor.b ) < 0.065 && diffuseColor.g - diffuseColor.r < 0.008 ) diffuseColor.a = 0.0;'
        );
      };
    }
    const mesh = new THREE.Mesh(g, m);
    mesh.renderOrder = source.renderOrder + z * 0.01; // sharper tiles above coarser ones
    mesh.receiveShadow = true;
    mesh.visible = false;
    group.add(mesh);
    const tile = { z, x, y, key: `${z}/${x}/${y}`, mesh, state: 'queued', used: stamp };
    queue.push(tile);
    return tile;
  }

  function pump() {
    while (loading < source.maxLoading && queue.length) {
      const tile = queue.shift();
      if (tile.state !== 'queued') continue;
      if (!needed.has(tile.key)) { tile.state = 'idle'; continue; } // the view moved on before this tile's turn
      tile.state = 'loading';
      loading++;
      const url = source.url.replace('{z}', tile.z).replace('{x}', tile.x).replace('{y}', tile.y);
      loader.load(
        url,
        (tex) => {
          tex.colorSpace = THREE.SRGBColorSpace;
          tex.anisotropy = 4;
          tile.mesh.material.map = tex;
          tile.mesh.material.needsUpdate = true;
          tile.state = 'ready';
          loading--;
        },
        undefined,
        () => {
          tile.state = 'failed';
          loading--;
        }
      );
    }
  }

  function drop(tile) {
    group.remove(tile.mesh);
    if (tile.mesh.material.map) tile.mesh.material.map.dispose();
    tile.mesh.material.dispose();
    tile.mesh.geometry.dispose();
    tiles.delete(tile.key);
  }

  const api = {
    group,
    /** Tiles of the current view that are still loading or waiting. */
    get pending() {
      let n = 0;
      for (const key of needed) {
        const t = tiles.get(key);
        if (t && (t.state === 'queued' || t.state === 'loading')) n++;
      }
      return n;
    },
    update({ target, distance, fovDeg, viewportHeight, on, dt }) {
      stamp++;
      const lat = origin.lat - target.z / origin.m_per_deg_lat;
      const lon = origin.lon + target.x / origin.m_per_deg_lon;
      // Metres per screen pixel at the point the camera looks at, and the tile level with the same resolution.
      const mpp = (distance * 2 * Math.tan((fovDeg * Math.PI) / 360)) / viewportHeight;
      const level = Math.round(Math.log2((EARTH_M * Math.cos((lat * Math.PI) / 180)) / (TILE_PX * mpp)));
      const z = Math.min(source.maxZoom, level);
      const active = on && level >= source.minZoom;
      if (active) {
        // A square around the target, as many tiles as the limit allows.
        let radius = Math.min(source.maxRadius_m, source.radiusFactor * distance);
        let x0, x1, y0, y1;
        for (let i = 0; i < 6; i++) {
          const dLon = radius / origin.m_per_deg_lon, dLat = radius / origin.m_per_deg_lat;
          x0 = xOf(lon - dLon, z); x1 = xOf(lon + dLon, z); y0 = yOf(lat + dLat, z); y1 = yOf(lat - dLat, z);
          if ((x1 - x0 + 1) * (y1 - y0 + 1) <= source.maxTiles) break;
          radius *= 0.8;
        }
        const key = `${z}:${x0}:${y0}:${x1}:${y1}`;
        if (key !== lastKey) {
          lastKey = key;
          needed = new Set();
          // Nearest tiles first.
          const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
          const list = [];
          for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) list.push([x, y, (x - cx) ** 2 + (y - cy) ** 2]);
          list.sort((a, b) => a[2] - b[2]);
          for (const [x, y] of list) {
            const k = `${z}/${x}/${y}`;
            needed.add(k);
            const t = tiles.get(k);
            if (!t) tiles.set(k, makeTile(z, x, y));
            else if (t.state === 'idle') { t.state = 'queued'; queue.push(t); }
          }
        }
      } else if (lastKey) {
        lastKey = '';
        needed = new Set();
      }
      pump();
      // Show the needed tiles as they arrive. Tiles of the level shown before stay until the new level is complete.
      const complete = api.pending === 0;
      if (active && complete) zoomShown = z;
      for (const t of tiles.values()) {
        const want = active && t.state === 'ready' && (needed.has(t.key) || (!complete && t.z === zoomShown));
        if (needed.has(t.key)) t.used = stamp;
        const m = t.mesh.material;
        if (want) {
          t.mesh.visible = true;
          if (m.opacity < 1) m.opacity = Math.min(1, m.opacity + dt / source.fade_s);
        } else if (t.mesh.visible) {
          m.opacity = Math.max(0, m.opacity - dt / source.fade_s);
          if (m.opacity === 0) t.mesh.visible = false;
        }
      }
      // Forget the tiles used longest ago.
      if (tiles.size > source.cache) {
        const old = [...tiles.values()].filter((t) => !needed.has(t.key) && t.state !== 'loading').sort((a, b) => a.used - b.used);
        for (const t of old.slice(0, tiles.size - source.cache)) drop(t);
      }
    }
  };
  return api;
}
