/* global GeoTIFF */
// Loading and caching. All paths are relative to the repo root (one level above twin/).

import { SOURCES } from './sources.js';

const ROOT = new URL('../', document.baseURI);

export function createIO() {
  const cache = new Map();
  const once = (key, fn) => {
    if (!cache.has(key)) cache.set(key, fn());
    return cache.get(key);
  };

  const url = (path) => new URL(path, ROOT).href;

  async function get(path) {
    const res = await fetch(url(path));
    if (!res.ok) throw new Error(`${res.status} ${path}`);
    return res;
  }

  /** Parsed JSON or GeoJSON, cached. */
  const json = (path) => once('json:' + path, async () => (await get(path)).json());
  /** Text, cached. */
  const text = (path) => once('text:' + path, async () => (await get(path)).text());
  /** JSON that may not exist yet. Resolves to `fallback` instead of throwing. */
  const optionalJson = (path, fallback = null) => json(path).catch(() => fallback);
  /** A GeoTIFF from export_grid as a Grid object (see readGrid), cached. */
  const grid = (path) => once('grid:' + path, async () => readGrid(await (await get(path)).arrayBuffer(), path));

  async function loadCalllog() {
    const byId = new Map();
    const raw = await text(SOURCES.calllog.path);
    for (const line of raw.split('\n')) {
      if (!line.trim()) continue;
      try {
        const rec = JSON.parse(line);
        if (rec.call_id) byId.set(rec.call_id, rec);
      } catch {
        /* a half-written last line while another session appends */
      }
    }
    return byId;
  }

  const calllog = {
    /** The logged toolkit call for a call_id (tool, args, data_version, ts_utc, response) or null. */
    get: (callId) => once('calllog', loadCalllog).then((m) => m.get(callId) || null).catch(() => null)
  };

  return { url, json, text, optionalJson, grid, calllog };
}

/**
 * Grid object:
 *   width, height, west, north, dx, dy   geometry in degrees (EPSG:4326), dy positive
 *   names, units                        band names and units in file order
 *   band(name)                          Float32Array, row-major from the north-west corner, NaN = outside the city
 *   index(lon, lat)                     cell index or -1
 *   center(i)                           [lon, lat] of the cell centre
 *   rect(i, inset = 0)                  closed ring [[lon, lat], ...] of the cell, for polygon layers
 *   cells(name, test)                   indices of cells whose value passes test (default: > 0)
 *   metres                              {x, y}: cell size in metres at the grid centre
 */
async function readGrid(buffer, path) {
  const tiff = await GeoTIFF.fromArrayBuffer(buffer);
  const img = await tiff.getImage();
  const width = img.getWidth();
  const height = img.getHeight();
  const [west, north] = img.getOrigin();
  const res = img.getResolution();
  const dx = Math.abs(res[0]);
  const dy = Math.abs(res[1]);
  const rasters = await img.readRasters();
  const names = [];
  const units = [];
  for (let i = 0; i < rasters.length; i++) {
    const md = (await img.getGDALMetadata(i)) || {};
    names.push(md.DESCRIPTION || `band_${i}`);
    units.push(md.unit || '');
  }
  const bands = Object.fromEntries(names.map((n, i) => [n, rasters[i]]));
  const midLat = north - (height * dy) / 2;

  return {
    path, width, height, west, north, dx, dy, names, units,
    metres: { x: dx * 111320 * Math.cos((midLat * Math.PI) / 180), y: dy * 110574 },
    band(name) {
      const b = bands[name];
      if (!b) throw new Error(`no band "${name}" in ${path}. Bands: ${names.join(', ')}`);
      return b;
    },
    has: (name) => name in bands,
    index(lon, lat) {
      const x = Math.floor((lon - west) / dx);
      const y = Math.floor((north - lat) / dy);
      return x < 0 || y < 0 || x >= width || y >= height ? -1 : y * width + x;
    },
    center(i) {
      const x = i % width;
      const y = (i - x) / width;
      return [west + (x + 0.5) * dx, north - (y + 0.5) * dy];
    },
    rect(i, inset = 0) {
      const x = i % width;
      const y = (i - x) / width;
      const w = west + (x + inset) * dx;
      const e = west + (x + 1 - inset) * dx;
      const n = north - (y + inset) * dy;
      const s = north - (y + 1 - inset) * dy;
      return [[w, s], [e, s], [e, n], [w, n], [w, s]];
    },
    cells(name, test = (v) => v > 0) {
      const b = this.band(name);
      const out = [];
      for (let i = 0; i < b.length; i++) if (test(b[i])) out.push(i);
      return out;
    }
  };
}
