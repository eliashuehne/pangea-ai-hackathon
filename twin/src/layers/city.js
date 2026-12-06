// Package 2: the city today (ground, boundary, water, rail, streets, buildings).
// Contract: twin/README.md. Layer ids start with "city-".
//
// Everything is prepared once in load(). layers() only changes uniform props
// (opacity, elevationScale, visible), so no building is rebuilt per frame.
//
// Reactions:
//   state.progress.river | coast | fire   buildings whose centre lies in that zone take the hazard colour
//   state.plan                            buildings in a counted zone sink and fade (nobody lives there in the plan)

import { PALETTE, rgb, mix, clamp01, smooth } from '../core/style.js';
import { SOURCES } from '../core/sources.js';
import { WORLD } from '../core/world.js'; // design study: world looks (?world=w1 | w2 | w3)

// ---- display assumptions (named in the legend) ------------------------------
const FLOOR_M = 3; // storey height when only num_floors is known
const DEFAULT_M = 9; // building height when no source gives one
const TALL_M = 36; // height at which the building colour reaches its lightest shade
const TINT_LIFT_M = 0.3; // hazard tint is drawn this much above the roof so it covers the building below
const OUTLINE_LIFT_M = 0.6; // roof outline sits this much above the roof, above the hazard tint
const OUTLINE_WIDTH_M = 0.7; // roof outline width
const OUTLINE_OPACITY = 0.55;
const OUTLINE_MIN_PX = 0.6;
const NETWORK_DIM = 0.45; // share by which the roof outlines fade while the living network is shown, so the network stays the brightest layer
const RECEIVING_LIFT = 0.34; // extra ambient light on buildings in districts that take in residents, at plan = 1
// Night look: little direct light, so roofs stay dark and only catch a soft sheen.
const CITY_MATERIAL = WORLD ? WORLD.material : { ambient: 0.26, diffuse: 0.34, shininess: 18, specularColor: [26, 32, 46] };
const ROOF_LOW_M = 10; // world w3: buildings below this height take a roof-tile colour
const PHOTO_MIN_LUMA = 105; // world w2: roof colours from the photo are lifted to at least this brightness, so shadowed roofs do not turn black
const PHOTO_NEUTRAL = 0.18; // world w2: share of light grey mixed into a roof colour from the photo
const HAZARD_TINT = 0.82; // strongest share of the hazard colour on a building
const GROUND_SCALE = 4; // ground image pixels per grid cell side (smoothing only)

// street widths in metres, by group
const ROAD_GROUPS = [
  { id: 'paths', classes: ['footway', 'pedestrian', 'path', 'cycleway', 'steps', 'track'], width_m: 2, min_px: 0, color: PALETTE.road, alpha: 90 },
  { id: 'minor', classes: ['residential', 'service', 'unclassified', 'living_street', 'unknown', 'tertiary'], width_m: 5, min_px: 0.4, color: PALETTE.road, alpha: 200 },
  { id: 'major', classes: ['motorway', 'trunk', 'primary', 'secondary'], width_m: 11, min_px: 1, color: PALETTE.roadMajor, alpha: 215 }
];
const WATERWAY_WIDTH_M = { river: 26, canal: 4 };
const RAIL_WIDTH_M = 3;
const RAIL_ALPHA = 210; // opacity 0..255 of rail above ground
const RAIL_TUNNEL_ALPHA = 90; // tunnels and subway
const OUTSIDE_DIM = 0.3; // streets, rail and waterways outside the city grid are drawn this much fainter

const CELLS_PATH = 'plan/cells.csv'; // one row per 100 m cell with its role in the plan (written by the data session)
const UNIT_TEXT = { m2: 'm²', km2: 'km²' }; // how registry units are written on screen

// ---- zones, same rule as scripts/build_plan.py -------------------------------
// A cell is safe when every counted zone band is 0.
const COUNTED = ['flood_river:in_zone', 'flood_coast', 'liquefaction:in_zone', 'landslide:in_zone', 'wildfire:in_zone'];
const HAZARDS = [
  { id: 'river', band: 'flood_river:in_zone', color: PALETTE.river, label: 'River flood zone', built: 'valencia.today.flood_river.built_m2_in_zone' },
  { id: 'coast', band: 'flood_coast', color: PALETTE.coast, label: 'Coastal flood zone', built: 'valencia.today.flood_coast.built_m2_in_zone' },
  { id: 'fire', band: 'wildfire:in_zone', color: PALETTE.fire, label: 'Wildfire zone', built: 'valencia.today.wildfire.built_m2_in_zone' }
];
const ZONE_LABELS = {
  'flood_river:in_zone': 'River flood zone, 1 in 500 years',
  flood_coast: 'Coastal flood zone',
  'liquefaction:in_zone': 'Soft ground (liquefaction) zone',
  'landslide:in_zone': 'Landslide zone',
  'wildfire:in_zone': 'Wildfire zone'
};

// land cover -> ground colour. Bands are shares of the cell (0..1).
const COVER_COLORS = {
  'tree cover': PALETTE.green,
  shrubland: mixHex(PALETTE.green, PALETTE.ground, 0.35),
  grassland: mixHex(PALETTE.green, PALETTE.ground, 0.45),
  cropland: mixHex(PALETTE.green, PALETTE.ground, 0.62),
  'herbaceous wetland': mixHex(PALETTE.green, PALETTE.waterBody, 0.5),
  wetland: mixHex(PALETTE.green, PALETTE.waterBody, 0.5),
  mangroves: mixHex(PALETTE.green, PALETTE.waterBody, 0.5),
  'moss and lichen': mixHex(PALETTE.green, PALETTE.ground, 0.5),
  'bare / sparse vegetation': mixHex(PALETTE.boundary, PALETTE.ground, 0.72),
  'bare or sparse vegetation': mixHex(PALETTE.boundary, PALETTE.ground, 0.72),
  'built-up': mixHex(PALETTE.building, PALETTE.ground, 0.55),
  'permanent water bodies': PALETTE.waterBody,
  'snow and ice': PALETTE.ground
};

function mixHex(a, b, t) {
  return mix(rgb(a), rgb(b), t);
}
const asRgb = (c) => (typeof c === 'string' ? rgb(c) : c);

// ---- geometry helpers --------------------------------------------------------
/** Area centroid of a ring; falls back to the vertex mean for degenerate rings. */
function ringCentroid(ring) {
  let a = 0;
  let cx = 0;
  let cy = 0;
  let mx = 0;
  let my = 0;
  const n = ring.length;
  for (let i = 0, j = n - 1; i < n; j = i++) {
    const [x0, y0] = ring[j];
    const [x1, y1] = ring[i];
    const f = x0 * y1 - x1 * y0;
    a += f;
    cx += (x0 + x1) * f;
    cy += (y0 + y1) * f;
    mx += x1;
    my += y1;
  }
  if (Math.abs(a) < 1e-14) return [mx / n, my / n];
  return [cx / (3 * a), cy / (3 * a)];
}

/** Small stable pseudo-random value 0..1 per building, for a slight colour variation. */
function jitter(i) {
  const x = Math.sin(i * 12.9898) * 43758.5453;
  return x - Math.floor(x);
}

function boundaryFrom(rec, ref) {
  const cand = rec && rec.response && rec.response.payload && (rec.response.payload.candidates || []).find((c) => c.ref === ref);
  return cand && cand.preview ? { type: 'Feature', properties: {}, geometry: cand.preview } : null;
}

// ---- ground image ------------------------------------------------------------
function groundImage(g) {
  const covers = g.names.filter((n) => n.startsWith('land_cover:')).map((n) => ({ band: g.band(n), color: asRgb(COVER_COLORS[n.slice('land_cover:'.length)] || PALETTE.ground) }));
  const water = g.has('water_occurrence') ? g.band('water_occurrence') : null;
  const waterMax = water ? water.reduce((m, v) => (v > m ? v : m), 0) : 0;
  const waterColor = rgb(PALETTE.waterBody);
  const base = rgb(PALETTE.ground);
  const small = document.createElement('canvas');
  small.width = g.width;
  small.height = g.height;
  const sctx = small.getContext('2d');
  const img = sctx.createImageData(g.width, g.height);
  const d = img.data;
  const n = g.width * g.height;
  for (let i = 0; i < n; i++) {
    let r = 0;
    let gr = 0;
    let b = 0;
    let w = 0;
    let inside = false;
    for (const c of covers) {
      const s = c.band[i];
      if (!(s >= 0)) continue; // NaN: outside the city
      inside = true;
      r += c.color[0] * s;
      gr += c.color[1] * s;
      b += c.color[2] * s;
      w += s;
    }
    if (!inside) continue; // stays transparent
    if (w < 1) {
      r += base[0] * (1 - w);
      gr += base[1] * (1 - w);
      b += base[2] * (1 - w);
    } else {
      r /= w;
      gr /= w;
      b /= w;
    }
    if (water && waterMax > 0 && water[i] > 0) {
      const t = Math.min(1, water[i] / waterMax);
      r += (waterColor[0] - r) * t;
      gr += (waterColor[1] - gr) * t;
      b += (waterColor[2] - b) * t;
    }
    d[i * 4] = r;
    d[i * 4 + 1] = gr;
    d[i * 4 + 2] = b;
    d[i * 4 + 3] = 255;
  }
  sctx.putImageData(img, 0, 0);
  // Upscale with smoothing so 100 m cells do not read as hard squares.
  const big = document.createElement('canvas');
  big.width = g.width * GROUND_SCALE;
  big.height = g.height * GROUND_SCALE;
  const bctx = big.getContext('2d');
  bctx.imageSmoothingEnabled = true;
  bctx.imageSmoothingQuality = 'high';
  bctx.drawImage(small, 0, 0, big.width, big.height);
  return { image: big, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
}

// ---- module --------------------------------------------------------------------
export default {
  id: 'city',

  async load(ctx) {
    const t0 = performance.now();
    const [boundaryFile, districts, cellsCsv, zones, heights, land, buildings, roads, waterways, railways] = await Promise.all([
      SOURCES.boundary ? ctx.optionalJson(SOURCES.boundary.path, null) : null,
      SOURCES.districts ? ctx.optionalJson(SOURCES.districts.path, null) : null,
      ctx.text(SOURCES.cells ? SOURCES.cells.path : CELLS_PATH).catch(() => null), // optional: arrives with main
      ctx.grid(SOURCES.grid100.path),
      ctx.grid(SOURCES.gridHeight.path).catch(() => null),
      ctx.grid(SOURCES.gridLand.path).catch(() => null),
      ctx.json(SOURCES.buildings.path),
      ctx.json(SOURCES.roads.path).catch(() => null),
      ctx.json(SOURCES.waterways.path).catch(() => null),
      ctx.json(SOURCES.railways.path).catch(() => null)
    ]);
    const tFetched = performance.now();

    // Boundary: data/boundary.geojson when it exists, else the same preview outline from the call log.
    this.boundary =
      boundaryFile && (boundaryFile.features || boundaryFile.geometry)
        ? boundaryFile
        : boundaryFrom(await ctx.calllog.get(ctx.city.find_place_call_id), ctx.city.boundary_ref);
    // Properties of the boundary file (areas, call id). Empty when the outline comes from the call log.
    const bf = this.boundary && this.boundary.features ? this.boundary.features[0] : this.boundary;
    this.boundaryInfo = (bf && bf.properties) || {};
    this.zones = zones;
    this.ground = land ? groundImage(land) : null;
    const tGround = performance.now();

    // --- buildings: height, zone flags, colour, split into safe and zoned
    const counted = COUNTED.filter((n) => zones.has(n)).map((n) => ({ name: n, band: zones.band(n) }));
    const hazardBands = HAZARDS.map((h) => (zones.has(h.band) ? zones.band(h.band) : null));
    const cellHeight = heights && heights.has('building_height_100m') ? heights.band('building_height_100m') : null;
    const low = WORLD ? rgb(WORLD.buildings.low) : mix(rgb(PALETTE.ground), rgb(PALETTE.building), 0.75);
    const lit = WORLD ? rgb(WORLD.buildings.high) : mix(rgb(PALETTE.buildingLit), rgb(PALETTE.boundary), 0.45);
    // World looks: colour variation per building, roof-tile colours for low buildings (w3), roof colours from the aerial photo (w2).
    const jit = WORLD ? WORLD.buildings.jitter : 0.28;
    const tiles = WORLD && WORLD.buildings.roofs ? WORLD.buildings.roofs.map((h) => rgb(h)) : null;
    let photoAt = null;
    if (WORLD && WORLD.buildings.roofFromPhoto) {
      await ctx.ready('ground').catch(() => null);
      photoAt = ctx.shared.photo ? ctx.shared.photo.sample : null;
    }
    const fromPhoto = (c) => {
      const luma = 0.3 * c[0] + 0.59 * c[1] + 0.11 * c[2];
      const lift = luma < PHOTO_MIN_LUMA ? Math.min(2.2, PHOTO_MIN_LUMA / Math.max(1, luma)) : 1;
      return [0, 1, 2].map((i) => Math.min(255, c[i] * lift) * (1 - PHOTO_NEUTRAL) + 228 * PHOTO_NEUTRAL);
    };
    const edgeLow = WORLD && WORLD.buildings.edge ? rgb(WORLD.buildings.edge) : rgb(PALETTE.roadMajor);
    const edgeLit = WORLD && WORLD.buildings.edge ? rgb(WORLD.buildings.edge) : rgb(PALETTE.muted);

    // Cells that take in residents in the plan. First choice: plan/cells.csv, one row per 100 m cell
    // with the columns x, y and moved_in. Fallback while that file is missing: the plan districts with
    // residents_moved_in above 0. A district is a MultiPolygon of rectangles on the 100 m grid, so each
    // rectangle maps to a block of cells.
    const receivingCells = new Set();
    const cellsPath = SOURCES.cells ? SOURCES.cells.path : CELLS_PATH;
    let receivingSource = null;
    if (cellsCsv) {
      const rows = cellsCsv.split('\n');
      const head = rows[0].trim().split(',');
      const ix = head.indexOf('x');
      const iy = head.indexOf('y');
      const im = head.indexOf('moved_in');
      if (ix >= 0 && iy >= 0 && im >= 0) {
        for (let r = 1; r < rows.length; r++) {
          const c = rows[r].split(',');
          if (Number(c[im]) > 0) receivingCells.add(Number(c[iy]) * zones.width + Number(c[ix]));
        }
        receivingSource = cellsPath;
      }
    }
    const districtFeatures = receivingSource ? [] : (districts && districts.features) || [];
    if (!receivingSource && districts) receivingSource = SOURCES.districts.path;
    for (const f of districtFeatures) {
      if (!f.geometry || !(Number(f.properties && f.properties.residents_moved_in) > 0)) continue;
      const polys = f.geometry.type === 'MultiPolygon' ? f.geometry.coordinates : f.geometry.type === 'Polygon' ? [f.geometry.coordinates] : [];
      for (const poly of polys) {
        let w = Infinity;
        let e = -Infinity;
        let so = Infinity;
        let no = -Infinity;
        for (const [x, y] of poly[0]) {
          if (x < w) w = x;
          if (x > e) e = x;
          if (y < so) so = y;
          if (y > no) no = y;
        }
        const x0 = Math.round((w - zones.west) / zones.dx);
        const x1 = Math.round((e - zones.west) / zones.dx) - 1;
        const y0 = Math.round((zones.north - no) / zones.dy);
        const y1 = Math.round((zones.north - so) / zones.dy) - 1;
        for (let y = Math.max(0, y0); y <= Math.min(zones.height - 1, y1); y++) {
          for (let x = Math.max(0, x0); x <= Math.min(zones.width - 1, x1); x++) receivingCells.add(y * zones.width + x);
        }
      }
    }

    const safe = [];
    const receiving = [];
    const zoned = [];
    const byHazard = HAZARDS.map(() => []);
    const heightSources = { height_m: 0, num_floors: 0, cell: 0, fallback: 0 };
    let n = 0;
    for (const f of buildings.features) {
      const geom = f.geometry;
      if (!geom) continue;
      const polys = geom.type === 'Polygon' ? [geom.coordinates] : geom.type === 'MultiPolygon' ? geom.coordinates : [];
      const p = f.properties || {};
      for (const polygon of polys) {
        if (!polygon.length || polygon[0].length < 4) continue;
        const [lon, lat] = ringCentroid(polygon[0]);
        const cell = zones.index(lon, lat);
        let h;
        let src;
        if (p.height_m > 0) {
          h = p.height_m;
          src = 'height_m';
        } else if (p.num_floors > 0) {
          h = p.num_floors * FLOOR_M;
          src = 'num_floors';
        } else {
          const hc = cellHeight && heights ? cellHeight[heights.index(lon, lat)] : NaN;
          if (hc > 0) {
            h = hc;
            src = 'cell';
          } else {
            h = DEFAULT_M;
            src = 'fallback';
          }
        }
        heightSources[src]++;
        const t = Math.min(1, h / TALL_M);
        const k = 1 - jit / 2 + jit * jitter(n);
        const shade = (c) => [Math.min(255, c[0] * k), Math.min(255, c[1] * k), Math.min(255, c[2] * k)];
        const b = {
          polygon,
          h,
          src,
          cell,
          lon,
          lat,
          floors: p.num_floors > 0 ? p.num_floors : null,
          height_m: p.height_m > 0 ? p.height_m : null,
          color: shade(mix(low, lit, t)),
          edge: mix(edgeLow, edgeLit, t)
        };
        if (tiles && h < ROOF_LOW_M) b.color = shade(tiles[Math.floor(jitter(n + 0.5) * tiles.length) % tiles.length]);
        if (photoAt) {
          const c = photoAt(lon, lat);
          if (c) b.color = shade(fromPhoto(c));
        }
        n++;
        let inZone = false;
        if (cell >= 0) for (const c of counted) if (c.band[cell] > 0) inZone = true;
        (inZone ? zoned : receivingCells.has(cell) ? receiving : safe).push(b);
        if (cell >= 0) hazardBands.forEach((band, i) => band && band[cell] > 0 && byHazard[i].push(b));
      }
    }
    // Roof outlines as binary line segments for a LineLayer: one segment per polygon edge.
    // A LineLayer draws these several times faster than a PathLayer with one path per ring.
    const outlines = (list) => {
      let n = 0;
      for (const b of list) for (const ring of b.polygon) n += ring.length - 1;
      const src = new Float64Array(n * 3);
      const dst = new Float64Array(n * 3);
      const col = new Uint8Array(n * 4);
      let k = 0;
      for (const b of list) {
        const z = b.h + OUTLINE_LIFT_M;
        const c = b.edge;
        for (const ring of b.polygon) {
          for (let i = 0; i < ring.length - 1; i++, k++) {
            src[k * 3] = ring[i][0];
            src[k * 3 + 1] = ring[i][1];
            src[k * 3 + 2] = z;
            dst[k * 3] = ring[i + 1][0];
            dst[k * 3 + 1] = ring[i + 1][1];
            dst[k * 3 + 2] = z;
            col[k * 4] = c[0];
            col[k * 4 + 1] = c[1];
            col[k * 4 + 2] = c[2];
            col[k * 4 + 3] = 255;
          }
        }
      }
      return {
        length: n,
        attributes: {
          getSourcePosition: { value: src, size: 3 },
          getTargetPosition: { value: dst, size: 3 },
          getColor: { value: col, size: 4 }
        }
      };
    };
    this.safe = safe;
    this.receiving = receiving;
    this.zoned = zoned;
    const tBuildings = performance.now();
    this.safeOutline = outlines(safe.concat(receiving));
    this.zonedOutline = outlines(zoned);
    const tOutlines = performance.now();
    this.byHazard = byHazard;
    this.counts = {
      buildings: n,
      safe: safe.length + receiving.length,
      receiving: receiving.length,
      receivingSource,
      zoned: zoned.length,
      inHazard: Object.fromEntries(HAZARDS.map((h, i) => [h.id, byHazard[i].length])),
      heightSources
    };

    // --- streets, water, rail
    const lines = (fc) => (fc && fc.features ? fc.features.filter((f) => f.geometry && f.geometry.type === 'LineString') : []);
    const classOf = new Map();
    ROAD_GROUPS.forEach((g, i) => g.classes.forEach((c) => classOf.set(c, i)));
    // A line counts as inside the city when its start, middle or end lies in a grid cell with data.
    const anyBand = zones.band(zones.names[0]);
    const cellInside = (pt) => {
      const i = zones.index(pt[0], pt[1]);
      return i >= 0 && !Number.isNaN(anyBand[i]);
    };
    const inside = (path) => cellInside(path[0]) || cellInside(path[path.length >> 1]) || cellInside(path[path.length - 1]);
    this.roads = ROAD_GROUPS.map(() => []);
    for (const f of lines(roads)) {
      const gi = classOf.get(f.properties && f.properties.class);
      const g = gi == null ? 1 : gi;
      const path = f.geometry.coordinates;
      const group = ROAD_GROUPS[g];
      this.roads[g].push({ path, color: rgb(group.color, inside(path) ? group.alpha : group.alpha * OUTSIDE_DIM) });
    }
    const waterColor = mix(rgb(PALETTE.waterBody), rgb(PALETTE.river), 0.3);
    this.waterways = lines(waterways).map((f) => {
      const path = f.geometry.coordinates;
      return {
        path,
        width: WATERWAY_WIDTH_M[f.properties.class] || WATERWAY_WIDTH_M.canal,
        color: [waterColor[0], waterColor[1], waterColor[2], inside(path) ? 255 : 255 * OUTSIDE_DIM]
      };
    });
    this.railways = lines(railways).map((f) => {
      const path = f.geometry.coordinates;
      const alpha = (f.properties.is_tunnel || f.properties.class === 'subway' ? RAIL_TUNNEL_ALPHA : RAIL_ALPHA) * (inside(path) ? 1 : OUTSIDE_DIM);
      return { path, color: rgb(PALETTE.rail, alpha) };
    });

    ctx.shared.city = { counts: this.counts, zoned: this.zoned, safe: this.safe, receiving: this.receiving };
    // Timing for the load report: fetch and parse, prepare, and the time from page start to the second
    // frame after load (by then deck.gl has built the geometry).
    this.timing = {
      fetch_ms: Math.round(tFetched - t0),
      prepare_ms: Math.round(performance.now() - tFetched),
      prepare_parts_ms: { ground: Math.round(tGround - tFetched), buildings: Math.round(tBuildings - tGround), outlines: Math.round(tOutlines - tBuildings), lines: Math.round(performance.now() - tOutlines) }
    };
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        this.timing.drawn_ms_since_page_start = Math.round(performance.now());
        console.info('[twin] city drawn', JSON.stringify(this.timing), JSON.stringify(this.counts));
      })
    );
  },

  layers(state, ctx) {
    const { deck } = ctx;
    const plan = clamp01(state.plan);
    const sink = 1 - smooth(plan); // zoned buildings sink into the ground with the plan
    const zonedVisible = plan < 1;
    const zonedOpacity = plan < 0.5 ? 1 : Math.max(0, 1 - (plan - 0.5) * 2);
    // Roof outlines fade while the living network is shown.
    const outlineOpacity = OUTLINE_OPACITY * (WORLD ? WORLD.buildings.outline : 1) * (1 - NETWORK_DIM * clamp01(state.progress.network));
    const lines = !(WORLD && state.sat); // streets, water lines and rail are part of the photo in photo mode
    const outlines = outlineOpacity > 0;
    // Buildings in receiving districts get lighter with the plan. The material is a uniform, and the
    // object is reused while the value stays the same.
    const lift = Math.round(RECEIVING_LIFT * smooth(plan) * 100) / 100;
    if (!this._receivingMaterial || this._receivingLift !== lift) {
      this._receivingLift = lift;
      this._receivingMaterial = lift > 0 ? { ...CITY_MATERIAL, ambient: CITY_MATERIAL.ambient + lift } : CITY_MATERIAL;
    }
    const out = [];

    // ground
    // The ground follows the filled grid cells. The outline is coarser than the grid, so it is only
    // used as a fill when the land-cover grid could not be loaded.
    if (this.boundary && !this.ground && !WORLD) {
      out.push(
        new deck.GeoJsonLayer({
          id: 'city-ground',
          data: this.boundary,
          filled: true,
          stroked: false,
          getFillColor: rgb(PALETTE.ground)
        })
      );
    }
    if (this.ground) {
      out.push(
        new deck.BitmapLayer({
          id: 'city-landcover',
          visible: !WORLD, // a world look draws its ground in layers/ground.js
          image: this.ground.image,
          bounds: this.ground.bounds,
          opacity: 0.9
        })
      );
    }
    if (this.boundary) {
      out.push(
        new deck.GeoJsonLayer({
          id: 'city-boundary',
          data: this.boundary,
          filled: false,
          stroked: true,
          getLineColor: rgb(PALETTE.boundary, 200),
          lineWidthMinPixels: 1.2
        })
      );
    }

    // water, streets, rail
    out.push(
      new deck.PathLayer({
        id: 'city-waterways',
        visible: lines,
        shadowEnabled: !WORLD,
        data: this.waterways,
        getPath: (d) => d.path,
        getWidth: (d) => d.width,
        getColor: (d) => d.color,
        widthUnits: 'meters',
        widthMinPixels: 0.8,
        capRounded: true,
        jointRounded: true
      })
    );
    ROAD_GROUPS.forEach((g, i) => {
      out.push(
        new deck.PathLayer({
          id: `city-roads-${g.id}`,
          visible: lines,
          shadowEnabled: !WORLD,
          data: this.roads[i],
          getPath: (d) => d.path,
          getColor: (d) => d.color,
          getWidth: g.width_m,
          widthUnits: 'meters',
          widthMinPixels: g.min_px,
          capRounded: true,
          jointRounded: true
        })
      );
    });
    out.push(
      new deck.PathLayer({
        id: 'city-railways',
        visible: lines,
        shadowEnabled: !WORLD,
        data: this.railways,
        getPath: (d) => d.path,
        getColor: (d) => d.color,
        getWidth: RAIL_WIDTH_M,
        widthUnits: 'meters',
        widthMinPixels: 0.8
      })
    );

    // buildings outside every counted zone: never change
    out.push(
      new deck.SolidPolygonLayer({
        id: 'city-buildings-safe',
        data: this.safe,
        getPolygon: (b) => b.polygon,
        extruded: true,
        getElevation: (b) => b.h,
        getFillColor: (b) => b.color,
        material: CITY_MATERIAL
      })
    );

    out.push(
      new deck.SolidPolygonLayer({
        id: 'city-buildings-receiving',
        data: this.receiving,
        getPolygon: (b) => b.polygon,
        extruded: true,
        getElevation: (b) => b.h,
        getFillColor: (b) => b.color,
        material: this._receivingMaterial
      })
    );
    out.push(
      new deck.LineLayer({
        id: 'city-outline-safe',
        visible: outlines,
        shadowEnabled: !WORLD,
        data: this.safeOutline,
        getWidth: OUTLINE_WIDTH_M,
        widthUnits: 'meters',
        opacity: outlineOpacity,
        widthMinPixels: OUTLINE_MIN_PX
      })
    );

    // buildings in a counted zone: sink with the plan, take the hazard colour with a worst case
    // The layers stay in the list and only switch `visible`, so their geometry is built once at load
    // and the first playback of a worst case does not stall.
    {
      out.push(
        new deck.SolidPolygonLayer({
          id: 'city-buildings-zoned',
          visible: zonedVisible,
          data: this.zoned,
          getPolygon: (b) => b.polygon,
          extruded: true,
          getElevation: (b) => b.h,
          elevationScale: sink,
          getFillColor: (b) => b.color,
          opacity: zonedOpacity,
          material: CITY_MATERIAL,
          pickable: true
        })
      );
      out.push(
        new deck.LineLayer({
          id: 'city-outline-zoned',
          visible: zonedVisible && outlines,
          shadowEnabled: !WORLD,
          data: this.zonedOutline,
          getWidth: OUTLINE_WIDTH_M,
          widthUnits: 'meters',
          opacity: outlineOpacity * zonedOpacity,
          widthMinPixels: OUTLINE_MIN_PX,
          modelMatrix: [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, sink, 0, 0, 0, 0, 1] // scales z only, so the outline sinks with its building
        })
      );
      HAZARDS.forEach((hz, i) => {
        const p = clamp01(state.progress[hz.id]);
        if (!this.byHazard[i].length) return;
        out.push(
          new deck.SolidPolygonLayer({
            id: `city-tint-${hz.id}`,
            visible: zonedVisible && p > 0,
            data: this.byHazard[i],
            getPolygon: (b) => b.polygon,
            extruded: true,
            getElevation: (b) => b.h + TINT_LIFT_M,
            elevationScale: sink,
            getFillColor: rgb(hz.color),
            opacity: HAZARD_TINT * smooth(p) * zonedOpacity,
            material: CITY_MATERIAL
          })
        );
      });
    }
    return out;
  },

  onClick(info, ctx) {
    const b = info.object;
    if (!b || !this.zones || info.layer.id !== 'city-buildings-zoned') return null;
    const g = this.zones;
    const receipt = SOURCES.grid100.call_id;
    const rows = [];
    for (const name of COUNTED) {
      if (!g.has(name) || b.cell < 0) continue;
      const v = g.band(name)[b.cell];
      if (v > 0) rows.push({ label: `${ZONE_LABELS[name] || name}: share of the cell`, value: v, receipt });
    }
    if (b.cell >= 0 && g.has('flood_river')) {
      const depth = g.band('flood_river')[b.cell];
      if (depth > 0) rows.push({ label: 'Water depth in this cell, 1-in-500-year river flood', value: depth, unit: 'm', receipt });
    }
    if (b.cell >= 0 && g.has('population')) rows.push({ label: 'Residents in this cell today', value: Math.round(g.band('population')[b.cell]), unit: 'residents', receipt });
    let how;
    if (b.src === 'height_m') {
      rows.push({ label: 'Building height', value: b.height_m, unit: 'm', receipt: SOURCES.buildings.call_id });
      how = 'The twin draws the building at the height recorded in the building data.';
    } else if (b.src === 'num_floors') {
      rows.push({ label: 'Storeys', value: b.floors, receipt: SOURCES.buildings.call_id });
      how = `The building data records storeys and no height, so the twin draws the building at storeys × ${FLOOR_M} m. The ${FLOOR_M} m per storey is a display assumption.`;
    } else if (b.src === 'cell') {
      rows.push({ label: 'Mean building height of its 100 m cell', value: b.h, unit: 'm', receipt: SOURCES.gridHeight.call_id });
      how = 'The building data records no height and no storeys, so the twin draws the building at the mean building height of its 100 m cell.';
    } else {
      how = `No source gives a height for this building, so the twin draws it at ${DEFAULT_M} m. The ${DEFAULT_M} m is a display assumption.`;
    }
    return {
      kicker: 'City today · building in a counted zone',
      title: `${b.lat.toFixed(4)}° N, ${Math.abs(b.lon).toFixed(4)}° ${b.lon < 0 ? 'W' : 'E'}`,
      rows,
      note: `The zones are read from the 100 m cell under the building's centre. In the plan nobody lives in this cell. ${how}`,
      source: SOURCES.buildings.path
    };
  },

  legend(state, ctx) {
    const src = (key) => `${SOURCES[key].tool} ${SOURCES[key].call_id}`;
    const sw = (color) => `<span class="sw" style="background:${color}"></span>`;
    const out = [
      `${sw(PALETTE.buildingLit)}<b>Buildings</b> The footprints come from Overture (${src('buildings')}). ` +
        `A building is drawn at its recorded height_m. If height_m is missing, the height is its storeys × ${FLOOR_M} m. ` +
        `If storeys are missing too, the height is the mean building height of its 100 m cell from GHSL (${src('gridHeight')}). ` +
        `All other buildings are drawn at ${DEFAULT_M} m. The ${FLOOR_M} m per storey and the ${DEFAULT_M} m are display assumptions.`,
      `${sw(PALETTE.green)}<b>Ground</b> The ground shows the land cover shares and the water occurrence of each 100 m cell (${src('gridLand')}). ` +
        `${sw(PALETTE.roadMajor)}Streets are drawn by road class (${src('roads')}). ${sw(PALETTE.rail)}Rail lines come from ${src('railways')}.`
    ];
    // City boundary: the areas come from the properties of data/boundary.geojson at run time.
    const bi = this.boundaryInfo || {};
    const fmt = (v) => (ctx && ctx.formatValue ? ctx.formatValue(v) : String(v));
    const boundaryCall = bi.call_id || (SOURCES.boundary && SOURCES.boundary.call_id) || '';
    let boundaryText =
      `${sw(PALETTE.boundary)}<b>City boundary</b> The line is the simplified outline that find_place returns for ${bi.name || (ctx && ctx.city && ctx.city.name) || 'the city'} (find_place ${boundaryCall}). ` +
      'The toolkit computes its numbers on its own full boundary, so 100 m cells can reach past the line.';
    if (bi.area_km2_outline > 0 && bi.area_km2_toolkit > 0) {
      boundaryText += ` The outline covers ${fmt(bi.area_km2_outline)} km², and the toolkit reports ${fmt(bi.area_km2_toolkit)} km² for the full boundary.`;
    }
    out.push(boundaryText);
    const active = HAZARDS.filter((h) => state.on[h.id]);
    if (active.length) {
      out.push(
        `<b>Coloured buildings</b> A building takes the colour of a worst case when the 100 m cell under its centre touches that zone (${src('grid100')}): ` +
          `${active.map((h) => `${sw(h.color)}${h.label.toLowerCase()}`).join(', ')}.`
      );
      // Built-up surface inside each zone, from the number registry. An unverified or missing entry shows no number.
      for (const h of active) {
        const n = ctx && ctx.numbers && ctx.numbers.verified ? ctx.numbers.verified(h.built) : null;
        if (!n) continue;
        const value = ctx.formatValue ? ctx.formatValue(n.value) : String(n.value);
        out.push(`${sw(h.color)}The toolkit counts ${value} ${UNIT_TEXT[n.unit] || n.unit || ''} of built-up surface inside the ${h.label.toLowerCase()} today (receipt ${n.call_id}).`);
      }
    }
    if (state.mode === 'plan') {
      out.push(
        `<b>Plan</b> The twin removes every building whose 100 m cell touches a counted zone (${src('grid100')}). ` +
          'The counted zones are river flood, coastal flood, soft ground, landslide and wildfire.'
      );
      if (this.receiving && this.receiving.length) {
        out.push(
          `${sw(PALETTE.buildingLit)}Buildings in 100 m cells that take in residents are drawn lighter. ` +
            `The intake per cell comes from ${this.counts.receivingSource}.`
        );
      }
    }
    return out.join('<br>');
  }
};
