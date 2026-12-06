// Package 3: the worst cases.
//   river  water at its modelled depth, rising in three stages (1 in 10, 1 in 100, 1 in 500 years)
//   coast  the zone as an area that advances from the sea (the toolkit gives no depth)
//   fire   the wildfire zone as embers
//   heat   a state of the whole city
// Contract: twin/README.md. Layer ids start with "hazards-".
// Every number on screen is read from the rasters at run time. The constants below are
// display assumptions; the legend names the ones a viewer can see.

import { PALETTE, rgb, mix, smooth, E1 } from '../core/style.js';
import { SOURCES } from '../core/sources.js';
import * as e1 from './e1/hazards.js'; // the drawing of the look E1, used when E1 is on

// ---- display assumptions
const DEPTH_SCALE = 1; // vertical exaggeration of the water depth; 1 = true scale
const DEEP_QUANTILE = 0.95; // the depth quantile (1 in 500, flood cells) at which the blue is darkest
const STAGE_FROM = [0, 1 / 3, 2 / 3]; // playback position at which stage 1, 2, 3 begins
const RISE_MS = 2600; // time the water takes to rise to the next stage
const DRAIN_MS = 700; // time it takes to fall back
const JUMP = 0.3; // a playback jump larger than this (a scrub or an instant set) uses the short change
const JUMP_MS = 160;
const RISE_FROM = 0.8; // the surface of the next stage starts at this share of its depth and rises to 1
const FADE_SHARE = 0.5; // first share of a stage change: the new surface fades in; the rest: the old one fades out
const WATER_ALPHA = 208; // alpha (0 to 255) of the water surface
const WATER_MATERIAL = { ambient: 0.42, diffuse: 0.2, shininess: 64, specularColor: [24, 32, 48] }; // keeps the palette blue under the city lights
const COAST_FRONT = 0.06; // width of the bright advancing front, in units of the display order
const COAST_EASE = 0.5; // exponent on the distance from the sea: below 1 gives the first kilometres more playback time
const COAST_FILL_ALPHA = [30, 92]; // zone share 0 and 1
const EMBER_GROUPS = 3; // groups of cells that flicker out of phase
const EMBER_RADIUS_M = 19; // radius of an ember dot for a cell fully in the zone
const OVERLAY_HEIGHT_M = 10; // embers and the coastal limit line are drawn this far above the ground so the water does not hide them
const HEAT_ALPHA = 24; // alpha (0 to 255) of the city-wide heat tint
const HEAT_BREATH = 0.25; // share of the tint that slowly comes and goes

// additive blending: embers add light and never darken what lies below
const EMBER_BLEND = { depthWriteEnabled: false, blendColorSrcFactor: 'src-alpha', blendColorDstFactor: 'one', blendAlphaSrcFactor: 'one', blendAlphaDstFactor: 'one' };

// Flat areas (heat, wildfire area, coastal zone, standing water) all lie on the ground and overlap.
// They do not write depth, so they cannot fight each other, and they sit a fixed step in front of
// the ground. Below zoom 12 deck.gl positions are coarser and the default step was too small.
const FLAT = { depthWriteEnabled: false };
const flatOffset = ({ layerIndex }) => [0, -layerIndex * 100 - 600];

const STAGES = [
  null,
  { label: '1 in 10 years', band: 'flood_river_rp10', source: 'gridReturnPeriods' },
  { label: '1 in 100 years', band: 'flood_river_rp100', source: 'gridReturnPeriods' },
  { label: '1 in 500 years', band: 'flood_river', source: 'grid50' }
];
const ZERO_CHECKS = [
  { band: 'liquefaction:in_zone', label: 'liquefaction', number: 'valencia.today.liquefaction.residents_in_zone' },
  { band: 'landslide:in_zone', label: 'landslide', number: 'valencia.today.landslide.residents_in_zone' },
  { band: 'quake_pga:in_zone', label: 'earthquake shaking' }
];
const NUM = (hazard) => ({
  today: `valencia.today.${hazard}.residents_in_zone`,
  plan: `valencia.plan.${hazard}.residents_in_zone`
});

const hash = (i) => (Math.imul(i + 1, 2654435761) >>> 0) / 4294967296;
const receiptText = (id) => `<span style="font:10.5px ui-monospace,Menlo,monospace;opacity:.85">receipt ${id}</span>`;
const sw = (hex) => `<span class="sw" style="background:${hex}"></span>`;

/** A small binary min-heap of [key, cell] pairs for the display order of the coastal zone. */
function makeHeap() {
  const a = [];
  return {
    get size() {
      return a.length;
    },
    push(item) {
      a.push(item);
      let i = a.length - 1;
      while (i > 0) {
        const p = (i - 1) >> 1;
        if (a[p][0] <= a[i][0]) break;
        [a[p], a[i]] = [a[i], a[p]];
        i = p;
      }
    },
    pop() {
      const top = a[0];
      const last = a.pop();
      if (a.length) {
        a[0] = last;
        let i = 0;
        for (;;) {
          const l = 2 * i + 1;
          const r = l + 1;
          let m = i;
          if (l < a.length && a[l][0] < a[m][0]) m = l;
          if (r < a.length && a[r][0] < a[m][0]) m = r;
          if (m === i) break;
          [a[m], a[i]] = [a[i], a[m]];
          i = m;
        }
      }
      return top;
    }
  };
}

/**
 * Display order of the coastal zone: distance from the sea edge, walked through the cells of
 * the zone. The sea edge is the easternmost data cell of each row (the coast of this city
 * faces east). Returns rank 0..1 per cell index, NaN outside the zone. COAST_EASE stretches
 * the first part, where the built city lies. This orders the drawing. It is not a flood model.
 */
function coastOrder(g, share) {
  const { width: W, height: H } = g;
  const mx = g.metres.x;
  const my = g.metres.y;
  const md = Math.hypot(mx, my);
  const dist = new Float32Array(W * H).fill(Infinity);
  const done = new Uint8Array(W * H);
  const edgeX = new Int32Array(H).fill(-1);
  const heap = makeHeap();
  const inZone = (i) => share[i] > 0;
  for (let y = 0; y < H; y++) {
    for (let x = W - 1; x >= 0; x--) {
      const i = y * W + x;
      if (Number.isNaN(share[i])) continue;
      edgeX[y] = x;
      if (inZone(i)) {
        dist[i] = 0;
        heap.push([0, i]);
      }
      break;
    }
  }
  while (heap.size) {
    const [d, i] = heap.pop();
    if (done[i]) continue;
    done[i] = 1;
    const x = i % W;
    const y = (i - x) / W;
    for (let oy = -1; oy <= 1; oy++) {
      for (let ox = -1; ox <= 1; ox++) {
        if (!ox && !oy) continue;
        const nx = x + ox;
        const ny = y + oy;
        if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
        const j = ny * W + nx;
        if (done[j] || !inZone(j)) continue;
        const nd = d + (ox && oy ? md : ox ? mx : my);
        if (nd < dist[j]) {
          dist[j] = nd;
          heap.push([nd, j]);
        }
      }
    }
  }
  // zone cells with no path through the zone to the sea edge: straight distance to the edge of their row
  let max = 0;
  for (let i = 0; i < share.length; i++) {
    if (!inZone(i)) continue;
    if (!done[i]) {
      const x = i % W;
      const y = (i - x) / W;
      dist[i] = edgeX[y] >= 0 ? (edgeX[y] - x) * mx : 0;
    }
    if (dist[i] > max) max = dist[i];
  }
  const rank = new Float32Array(W * H).fill(NaN);
  for (let i = 0; i < share.length; i++) if (inZone(i)) rank[i] = Math.pow(dist[i] / (max || 1), COAST_EASE);
  return rank;
}

/**
 * The water surface of one stage as a mesh. It runs through the modelled depth of every wet cell
 * at the cell centre. A cell corner takes the mean depth of the wet cells that meet there, so the
 * surface is continuous instead of stepped. Where a wet cell borders a dry one, a wall goes down
 * to the ground. Colour follows the depth at each vertex. Positions are [lon, lat, depth in m].
 */
function waterSurface(g, cells, stage, deepM) {
  const { width: W, height: H } = g;
  const depth = new Float32Array(W * H);
  for (const c of cells) depth[c.i] = c.d[stage] > 0 ? c.d[stage] : 0;
  const wet = (x, y) => x >= 0 && y >= 0 && x < W && y < H && depth[y * W + x] > 0;
  const shallow = rgb(PALETTE.river);
  const deep = rgb(PALETTE.riverDeep);
  const pos = [];
  const col = [];
  const nor = [];
  const idx = [];
  const vert = (lon, lat, z, n, tone = z) => {
    const k = Math.min(1, tone / deepM);
    pos.push(lon, lat, z);
    col.push((shallow[0] + (deep[0] - shallow[0]) * k) / 255, (shallow[1] + (deep[1] - shallow[1]) * k) / 255, (shallow[2] + (deep[2] - shallow[2]) * k) / 255);
    nor.push(n[0], n[1], n[2]);
    return pos.length / 3 - 1;
  };
  const UP = [0, 0, 1];
  const corners = new Map();
  const corner = (cx, cy) => {
    const key = cy * (W + 1) + cx;
    let v = corners.get(key);
    if (v === undefined) {
      let sum = 0;
      let n = 0;
      for (const [ox, oy] of [[-1, -1], [0, -1], [-1, 0], [0, 0]]) {
        if (!wet(cx + ox, cy + oy)) continue;
        sum += depth[(cy + oy) * W + cx + ox];
        n++;
      }
      v = vert(g.west + cx * g.dx, g.north - cy * g.dy, n ? sum / n : 0, UP);
      corners.set(key, v);
    }
    return v;
  };
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      if (!wet(x, y)) continue;
      const c = vert(g.west + (x + 0.5) * g.dx, g.north - (y + 0.5) * g.dy, depth[y * W + x], UP);
      const nw = corner(x, y);
      const ne = corner(x + 1, y);
      const se = corner(x + 1, y + 1);
      const sw = corner(x, y + 1);
      idx.push(c, nw, sw, c, sw, se, c, se, ne, c, ne, nw);
      const sides = [
        [x - 1, y, nw, sw, [-1, 0, 0]],
        [x + 1, y, se, ne, [1, 0, 0]],
        [x, y - 1, ne, nw, [0, 1, 0]],
        [x, y + 1, sw, se, [0, -1, 0]]
      ];
      for (const [nx, ny, a, b, n] of sides) {
        if (wet(nx, ny)) continue;
        const za = pos[a * 3 + 2];
        const zb = pos[b * 3 + 2];
        const a1 = vert(pos[a * 3], pos[a * 3 + 1], za, n);
        const b1 = vert(pos[b * 3], pos[b * 3 + 1], zb, n);
        const a0 = vert(pos[a * 3], pos[a * 3 + 1], 0, n, za);
        const b0 = vert(pos[b * 3], pos[b * 3 + 1], 0, n, zb);
        idx.push(a1, a0, b0, a1, b0, b1);
      }
    }
  }
  return {
    topology: 'triangle-list',
    attributes: {
      POSITION: { value: new Float32Array(pos), size: 3 },
      NORMAL: { value: new Float32Array(nor), size: 3 },
      COLOR_0: { value: new Float32Array(col), size: 3 }
    },
    indices: { value: new Uint32Array(idx), size: 1 }
  };
}

const ONE = [0]; // the mesh layers draw one object
const ORIGIN = [0, 0, 0];
const WATER_TINT = [255, 255, 255, WATER_ALPHA];
const CLEAR = [0, 0, 0, 0];
const DEPTH_WRITE = { depthWriteEnabled: true };
const NO_DEPTH_WRITE = { depthWriteEnabled: false };
const zScale = (z) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, z, 0, 0, 0, 0, 1];

export default {
  id: 'hazards',

  // duration_s: how long the worst case takes to play from 0 to 1.
  controls: [
    { id: 'river', key: '1', label: 'River flood', note: '1 in 500 years', color: PALETTE.river, duration_s: 12, counter: NUM('flood_river') },
    { id: 'coast', key: '2', label: 'Coastal flood', note: '1 in 1000 years on the sea level of 2100', color: PALETTE.coast, duration_s: 8, counter: NUM('flood_coast') },
    { id: 'fire', key: '3', label: 'Wildfire zone', note: 'wildland-urban interface or burned since 2017', color: PALETTE.fire, duration_s: 4, counter: NUM('wildfire') },
    { id: 'heat', key: '4', label: 'Extreme heat', note: 'city-wide, 2041 to 2060', color: PALETTE.heat, duration_s: 3 }
  ],

  stage: 0,
  lastRiver: 0,
  riverMs: RISE_MS,
  riverMoving: false,
  lastT: 0,
  surf: [null, 1, 2, 3].map((st) => (st ? { a: 0, ph: 0, z0: 0, z: -1, matrix: null } : null)),

  async load(ctx) {
    const [g100, g50, gRP] = await Promise.all([
      ctx.grid(SOURCES.grid100.path),
      ctx.grid(SOURCES.grid50.path),
      ctx.grid(SOURCES.gridReturnPeriods.path)
    ]);
    this.g100 = g100;
    this.g50 = g50;
    this.gRP = gRP;

    // ---- river: 50 m cells. Stage depths 1 and 2 come from the 100 m cell around the 50 m cell.
    const d500 = g50.band('flood_river');
    const zone = g50.band('flood_river:in_zone');
    const d10 = gRP.band('flood_river_rp10');
    const d100 = gRP.band('flood_river_rp100');
    const flood = [];
    const standing = [];
    let zoneNoDepth = 0;
    for (let i = 0; i < d500.length; i++) {
      const wet = d500[i] > 0;
      const inZone = zone[i] > 0;
      if (inZone && !wet) zoneNoDepth++;
      if (!wet) continue;
      const pos = g50.center(i);
      if (!inZone) {
        standing.push({ i, pos, ring: g50.rect(i), depth: d500[i] });
        continue;
      }
      const j = gRP.index(pos[0], pos[1]);
      flood.push({ i, pos, ring: g50.rect(i), share: zone[i], d: [0, j >= 0 ? d10[j] || 0 : 0, j >= 0 ? d100[j] || 0 : 0, d500[i]] });
    }
    const sorted = flood.map((c) => c.d[3]).sort((a, b) => a - b);
    this.deepM = sorted.length ? sorted[Math.min(sorted.length - 1, Math.floor(DEEP_QUANTILE * sorted.length))] : 1;
    this.surfaces = [null, 1, 2, 3].map((st) => (st ? waterSurface(g50, flood, st, this.deepM) : null));
    this.river = flood;
    this.standing = standing;
    this.riverStats = {
      wet: [0, 1, 2, 3].map((s) => flood.reduce((n, c) => n + (c.d[s] > 0 ? 1 : 0), 0)),
      standing: standing.length,
      zoneNoDepth
    };

    // ---- coast: 50 m cells of the zone, with the display order from the sea
    const share = g50.band('flood_coast');
    const rank = coastOrder(g50, share);
    const coast = [];
    const edge = [];
    const W = g50.width;
    const H = g50.height;
    for (let i = 0; i < share.length; i++) {
      if (!(share[i] > 0)) continue;
      const ring = g50.rect(i); // [sw, se, ne, nw, sw]
      coast.push({ i, pos: g50.center(i), ring, share: share[i], rank: rank[i] });
      const x = i % W;
      const y = (i - x) / W;
      // inland limit of the zone: sides that face a data cell outside the zone
      const sides = [
        [x > 0 ? i - 1 : -1, ring[3], ring[0]],
        [x < W - 1 ? i + 1 : -1, ring[1], ring[2]],
        [y > 0 ? i - W : -1, ring[2], ring[3]],
        [y < H - 1 ? i + W : -1, ring[0], ring[1]]
      ];
      for (const [j, a, b] of sides) if (j >= 0 && share[j] === 0) edge.push({ a: [a[0], a[1], OVERLAY_HEIGHT_M], b: [b[0], b[1], OVERLAY_HEIGHT_M], rank: rank[i] });
    }
    this.coast = coast;
    this.coastEdge = edge;
    this.filter = new ctx.deck.DataFilterExtension({ filterSize: 1 });

    // ---- wildfire: 100 m cells of the zone
    const fire = g100.band('wildfire:in_zone');
    this.fireClasses = g100.names.filter((n) => n.startsWith('wildfire:') && n !== 'wildfire:in_zone');
    const cells = g100.cells('wildfire:in_zone').map((i) => {
      const [lon, lat] = g100.center(i);
      const h = hash(i);
      const h2 = hash(i * 7 + 3);
      return {
        i,
        pos: [lon, lat],
        ring: g100.rect(i),
        share: fire[i],
        ember: [lon + (h - 0.5) * 0.5 * g100.dx, lat + (h2 - 0.5) * 0.5 * g100.dy, OVERLAY_HEIGHT_M],
        tone: h2
      };
    });
    this.fire = cells;
    this.embers = Array.from({ length: EMBER_GROUPS }, (_, k) => cells.filter((c) => Math.floor(hash(c.i * 13 + 5) * EMBER_GROUPS) === k));

    // ---- heat: one state for the whole city. Span of the band, read here.
    const hot = g100.band('hot_days');
    let lo = Infinity;
    let hi = -Infinity;
    for (let i = 0; i < hot.length; i++) {
      const v = hot[i];
      if (Number.isNaN(v)) continue;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    this.heat = { lo, hi, unit: g100.units[g100.names.indexOf('hot_days')] || '' };

    // ---- hazards without a zone cell in this city: counted here, named in the legend
    this.zero = ZERO_CHECKS.filter((z) => g100.has(z.band)).map((z) => {
      const b = g100.band(z.band);
      let valid = 0;
      let inZone = 0;
      for (let i = 0; i < b.length; i++) {
        if (Number.isNaN(b[i])) continue;
        valid++;
        if (b[i] > 0) inZone++;
      }
      return { ...z, valid, inZone };
    });

    // ---- what the toolkit itself says about these layers (caveats of the logged call)
    const rec = await ctx.calllog.get(SOURCES.grid100.call_id);
    const caveats = (rec && rec.response && rec.response.caveats) || [];
    const across = caveats.map((c) => /cells are ([\d.]+) km across/.exec(c)).filter(Boolean).map((m) => Number(m[1]));
    this.heatCellKm = across.length ? Math.max(...across) : null; // the coarsest layer of that call is hot_days
    this.coastCaveat = caveats.find((c) => /defences/.test(c)) || null;

    const place = await ctx.calllog.get(ctx.city.find_place_call_id);
    const cand = place && place.response && place.response.payload && (place.response.payload.candidates || []).find((c) => c.ref === ctx.city.boundary_ref);
    this.boundary = cand && cand.preview ? { type: 'Feature', properties: {}, geometry: cand.preview } : null;
    if (E1) await e1.prepare(this, ctx);
    this.loaded = true;
  },

  /** Which stage of the river flood the playback position shows. A change starts the surfaces moving. */
  trackRiver(state, ctx) {
    const p = state.progress.river || 0;
    const stage = p <= 0 ? 0 : p < STAGE_FROM[1] ? 1 : p < STAGE_FROM[2] ? 2 : 3;
    if (stage !== this.stage) {
      this.riverMs = Math.abs(p - this.lastRiver) > JUMP ? JUMP_MS : stage > this.stage ? RISE_MS : DRAIN_MS;
      if (stage) {
        const f = this.surf[stage];
        if (f.a <= 0) {
          // a surface that comes in over a lower one starts a little below its depth and rises;
          // the first surface rises from the ground; a lower surface after a higher one stands at once
          const any = this.surf.some((x) => x && x.a > 0);
          f.z0 = !any ? 0 : stage > this.stage ? RISE_FROM : 1;
          f.ph = f.z0 === 1 ? 1 : 0;
        }
      }
      this.stage = stage;
      if (!this.riverMoving) this.lastT = state.t;
      this.riverMoving = true;
      if (ctx.ui && ctx.ui.legendChanged) ctx.ui.legendChanged();
    }
    this.lastRiver = p;
    return p;
  },

  /**
   * Moves the three water surfaces towards the current stage: opacity `a` and rise phase `ph`
   * per surface, three numbers per frame, nothing per cell. Time comes from state.t.
   */
  stepSurfaces(state) {
    const dt = this.riverMoving ? Math.min(0.25, Math.max(0, state.t - this.lastT)) : 0;
    this.lastT = state.t;
    const dur = Math.max(0.001, this.riverMs / 1000);
    const cur = this.stage;
    let moving = false;
    for (let st = 1; st < this.surf.length; st++) {
      const f = this.surf[st];
      if (st === cur) {
        f.a = Math.min(1, f.a + dt / (dur * FADE_SHARE));
        f.ph = Math.min(1, f.ph + dt / dur);
        if (f.a < 1 || f.ph < 1) moving = true;
      } else if (f.a > 0) {
        if (cur === 0) {
          // draining: the surface sinks and fades
          f.z0 = 0;
          f.ph = Math.max(0, f.ph - dt / dur);
          f.a = Math.min(f.a, f.ph);
        } else if (this.surf[cur].a >= 1) {
          f.a = Math.max(0, f.a - dt / (dur * (1 - FADE_SHARE)));
        }
        if (f.a > 0) moving = true;
      }
    }
    this.riverMoving = moving;
  },

  layers(state, ctx) {
    if (!this.loaded) return [];
    if (E1) return e1.layers(this, state, ctx);
    const { deck } = ctx;
    const p = state.progress;
    const t = state.t;
    const river = this.trackRiver(state, ctx);
    this.stepSurfaces(state);
    const stage = this.stage;
    const coast = p.coast || 0;
    const fire = p.fire || 0;
    const heat = p.heat || 0;
    const front = coast * (1 + COAST_FRONT);
    const teal = rgb(PALETTE.coast);
    const ember = rgb(PALETTE.fire);
    const emberHot = rgb(PALETTE.warn);

    return [
      // ---- heat: the whole city
      this.boundary &&
        new deck.GeoJsonLayer({
          id: 'hazards-heat',
          parameters: FLAT,
          getPolygonOffset: flatOffset,
          data: this.boundary,
          visible: heat > 0,
          filled: true,
          stroked: false,
          getFillColor: rgb(PALETTE.heat, HEAT_ALPHA),
          opacity: heat * (1 - HEAT_BREATH * (0.5 + 0.5 * Math.sin(t * 0.9))),
          material: false,
          pickable: true
        }),
      this.boundary &&
        new deck.GeoJsonLayer({
          id: 'hazards-heat-line',
          parameters: FLAT,
          getPolygonOffset: flatOffset,
          data: this.boundary,
          visible: heat > 0,
          filled: false,
          stroked: true,
          getLineColor: rgb(PALETTE.heat),
          lineWidthMinPixels: 2.5,
          opacity: 0.85 * heat
        }),

      // ---- wildfire: faint zone area under the embers
      new deck.SolidPolygonLayer({
        id: 'hazards-fire',
        material: false,
        parameters: FLAT,
        getPolygonOffset: flatOffset,
        data: this.fire,
        visible: fire > 0,
        getPolygon: (c) => c.ring,
        getFillColor: (c) => [ember[0], ember[1], ember[2], 24 + 56 * c.share],
        opacity: fire,
        pickable: true
      }),

      // ---- coast: zone area, bright front, inland limit. All three follow the display order.
      new deck.SolidPolygonLayer({
        id: 'hazards-coast',
        material: false,
        parameters: FLAT,
        getPolygonOffset: flatOffset,
        data: this.coast,
        visible: coast > 0,
        getPolygon: (c) => c.ring,
        getFillColor: (c) => [teal[0], teal[1], teal[2], COAST_FILL_ALPHA[0] + (COAST_FILL_ALPHA[1] - COAST_FILL_ALPHA[0]) * c.share],
        getFilterValue: (c) => c.rank,
        filterRange: [-1, front],
        extensions: [this.filter],
        pickable: true
      }),
      new deck.SolidPolygonLayer({
        id: 'hazards-coast-front',
        material: false,
        parameters: FLAT,
        getPolygonOffset: flatOffset,
        data: this.coast,
        visible: coast > 0 && coast < 1,
        getPolygon: (c) => c.ring,
        getFillColor: [teal[0], teal[1], teal[2], 210],
        getFilterValue: (c) => c.rank,
        filterRange: [front - COAST_FRONT, front],
        filterSoftRange: [front - COAST_FRONT * 0.1, front],
        extensions: [this.filter]
      }),
      new deck.LineLayer({
        id: 'hazards-coast-limit',
        data: this.coastEdge,
        visible: coast > 0,
        getSourcePosition: (e) => e.a,
        getTargetPosition: (e) => e.b,
        getColor: [teal[0], teal[1], teal[2], 235],
        getWidth: 1.4,
        widthUnits: 'pixels',
        getFilterValue: (e) => e.rank,
        filterRange: [-1, front],
        extensions: [this.filter]
      }),

      // ---- river: standing water (depth, no zone share), then the flood at its depth
      new deck.SolidPolygonLayer({
        id: 'hazards-standing',
        material: false,
        parameters: FLAT,
        getPolygonOffset: flatOffset,
        data: this.standing,
        visible: river > 0,
        getPolygon: (c) => c.ring,
        getFillColor: rgb(PALETTE.waterBody, 235),
        opacity: smooth(Math.min(1, river / 0.08)),
        pickable: true
      }),
      // one smooth surface per stage; only opacity and the height share change per frame
      ...[1, 2, 3].map((st) => {
        const f = this.surf[st];
        const z = (f.z0 + (1 - f.z0) * smooth(f.ph)) * DEPTH_SCALE;
        if (z !== f.z) {
          f.z = z;
          f.matrix = zScale(z);
        }
        return new deck.SimpleMeshLayer({
          id: `hazards-river-surface-${st}`,
          data: ONE,
          mesh: this.surfaces[st],
          _instanced: false,
          _useMeshColors: true,
          getPosition: ORIGIN,
          getColor: WATER_TINT,
          visible: f.a > 0,
          opacity: f.a,
          modelMatrix: f.matrix,
          parameters: st === stage ? DEPTH_WRITE : NO_DEPTH_WRITE,
          material: WATER_MATERIAL
        });
      }),
      // the cells themselves, invisible: they take the clicks and give the card its cell
      new deck.SolidPolygonLayer({
        id: 'hazards-river',
        data: this.river,
        visible: river > 0 && stage > 0,
        getPolygon: (c) => c.ring,
        extruded: true,
        getElevation: (c) => c.d[stage],
        elevationScale: DEPTH_SCALE,
        getFillColor: CLEAR,
        updateTriggers: { getElevation: stage },
        parameters: NO_DEPTH_WRITE,
        material: false,
        pickable: true
      }),

      // ---- wildfire: embers in groups that flicker out of phase
      ...this.embers.map(
        (cells, k) =>
          new deck.ScatterplotLayer({
            id: `hazards-fire-embers-${k}`,
            data: cells,
            visible: fire > 0,
            getPosition: (c) => c.ember,
            getRadius: (c) => EMBER_RADIUS_M * Math.sqrt(c.share),
            radiusUnits: 'meters',
            radiusMinPixels: 0.8,
            getFillColor: (c) => mix(ember, emberHot, c.tone * 0.7),
            opacity: fire * (0.62 + 0.38 * Math.sin(t * (1.7 + 0.6 * k) + 2.1 * k)),
            parameters: EMBER_BLEND
          })
      )
    ];
  },

  animated(state) {
    if (E1) return this.riverMoving; // E1 has no flicker and no breathing
    return !!(state.on.fire || state.on.heat) || this.riverMoving;
  },

  /** Rows for every switched-on worst case at one point, read from the rasters. */
  rowsAt(lon, lat, on) {
    const { g100, g50, gRP } = this;
    const i5 = g50.index(lon, lat);
    const i1 = g100.index(lon, lat);
    const r50 = SOURCES.grid50.call_id;
    const r100 = SOURCES.grid100.call_id;
    const rRP = SOURCES.gridReturnPeriods.call_id;
    const rows = [];
    const notes = [];
    if (on.river && i5 >= 0) {
      const d = g50.band('flood_river')[i5];
      const z = g50.band('flood_river:in_zone')[i5];
      if (d > 0 && z > 0) {
        rows.push({ label: 'River flood: water depth, 1 in 500 years (50 m cell)', value: d, unit: 'm', receipt: r50 });
        if (i1 >= 0) {
          rows.push({ label: 'Water depth, 1 in 100 years (100 m cell)', value: gRP.band('flood_river_rp100')[i1] || 0, unit: 'm', receipt: rRP });
          rows.push({ label: 'Water depth, 1 in 10 years (100 m cell)', value: gRP.band('flood_river_rp10')[i1] || 0, unit: 'm', receipt: rRP });
        }
        rows.push({ label: 'Share of the cell in the river flood zone', value: z, receipt: r50 });
      } else if (d > 0) {
        rows.push({ label: 'Standing water: depth in the 1-in-500 raster', value: d, unit: 'm', receipt: r50 });
        rows.push({ label: 'Share of the cell in the river flood zone', value: z || 0, receipt: r50 });
        notes.push('The raster gives a depth here but no zone share. The twin draws this as standing water, not as flood.');
      }
    }
    if (on.coast && i5 >= 0) {
      const s = g50.band('flood_coast')[i5];
      if (s > 0) {
        rows.push({ label: 'Coastal flood: share of the cell in the zone', value: s, receipt: r50 });
        rows.push({ label: 'Elevation of the cell', value: g50.band('elevation')[i5], unit: 'm', receipt: r50 });
        notes.push('Coastal flood: the toolkit gives a zone, no water depth, and models no defences.');
      }
    }
    if (on.fire && i1 >= 0) {
      const s = g100.band('wildfire:in_zone')[i1];
      if (s > 0) {
        rows.push({ label: 'Wildfire: share of the 100 m cell in the zone', value: s, receipt: r100 });
        let best = null;
        for (const n of this.fireClasses) {
          const v = g100.band(n)[i1];
          if (v > 0 && (!best || v > best.v)) best = { n, v };
        }
        if (best) rows.push({ label: 'Largest wildfire class in the cell', value: best.n.replace('wildfire:', ''), receipt: r100 });
      }
    }
    if (rows.length && i1 >= 0) {
      rows.push({ label: 'Residents in the 100 m cell today', value: Math.round(g100.band('population')[i1] || 0), unit: 'residents', receipt: r100 });
    }
    return { rows, notes };
  },

  heatCard(ctx) {
    const r100 = SOURCES.grid100.call_id;
    const rows = [
      { label: 'Hot days per year, lowest cell', value: this.heat.lo, unit: this.heat.unit, receipt: r100 },
      { label: 'Hot days per year, highest cell', value: this.heat.hi, unit: this.heat.unit, receipt: r100 }
    ];
    for (const z of this.zero) rows.push({ label: `Cells in the ${z.label} zone`, value: z.inZone, unit: `of ${z.valid} cells`, receipt: r100 });
    for (const z of this.zero) if (z.number && ctx.numbers.verified && ctx.numbers.verified(z.number)) rows.push({ label: `Residents in the ${z.label} zone today`, number: z.number });
    return {
      kicker: 'Worst case · whole city',
      title: 'Extreme heat',
      rows,
      note: `Band hot_days covers the city with ${this.heatCellKm ? `cells of ${this.heatCellKm} km` : 'a few coarse cells'}, so the twin shows heat as one state of the whole city.`,
      source: SOURCES.grid100.path
    };
  },

  onClick(info, ctx) {
    if (!this.loaded) return null;
    const id = info.layer.id;
    if (id === 'hazards-heat') return E1 ? e1.card(this.heatCard(ctx)) : this.heatCard(ctx);
    const c = info.object;
    if (!c || !c.pos) return null;
    if (id === 'hazards-river' && !(c.d[this.stage] > 0)) return null; // dry at the stage on screen
    const on = { ...ctx.state.on };
    if (id === 'hazards-river' || id === 'hazards-standing') on.river = true;
    if (id === 'hazards-coast') on.coast = true;
    if (id === 'hazards-fire') on.fire = true;
    const [lon, lat] = c.pos;
    const { rows, notes } = this.rowsAt(lon, lat, on);
    if (!rows.length) return null;
    const fine = id !== 'hazards-fire';
    const card = {
      kicker: `Worst cases · ${fine ? '50 m' : '100 m'} cell`,
      title: `${Math.abs(lat).toFixed(4)}° ${lat < 0 ? 'S' : 'N'}, ${Math.abs(lon).toFixed(4)}° ${lon < 0 ? 'W' : 'E'}`,
      rows,
      note: notes.join(' '),
      source: fine ? `${SOURCES.grid50.path} and ${SOURCES.grid100.path}` : SOURCES.grid100.path
    };
    return E1 ? e1.card(card) : card;
  },

  legend(state, ctx) {
    if (!this.loaded) return '';
    if (E1) return e1.legend(this, state, ctx, STAGES);
    const f = ctx.formatValue;
    const src = (...keys) => `Source: ${SOURCES[keys[0]].tool}, ${keys.map((k) => receiptText(SOURCES[k].call_id)).join(' and ')}.`;
    const out = [];
    if (state.on.river) {
      const st = STAGES[this.stage] || STAGES[1];
      const n = Math.max(1, this.stage);
      out.push(
        `${sw(PALETTE.river)}<b>River flood · stage ${n} of ${STAGES.length - 1}: ${st.label}</b><br>` +
          `The water stands at its modelled depth, ${DEPTH_SCALE === 1 ? 'at true scale' : `drawn ${DEPTH_SCALE} times as high`}. ` +
          `In the toolkit's river model the Turia runs through its old bed in the city, which is the park Jardí del Túria today. ` +
          `The surface runs through the depth of each 50 m cell at the centre of the cell and is interpolated between the centres. ` +
          `Light blue is shallow water, the darkest blue is water of ${f(this.deepM)} m or deeper. ` +
          `${f(this.riverStats.wet[n])} cells of 50 m are wet at this stage. ` +
          `The depths for 1 in 10 and 1 in 100 years exist only at 100 m, so the twin draws them inside the 50 m footprint of the 1-in-500 flood. ` +
          src('grid50', 'gridReturnPeriods')
      );
      out.push(
        `${sw(PALETTE.waterBody)}<b>Standing water</b> ${f(this.riverStats.standing)} cells have a depth in the raster but no share in the flood zone. ` +
          `The twin reads them as permanent water, draws them flat and does not count them as flood.` +
          (this.riverStats.zoneNoDepth ? ` ${f(this.riverStats.zoneNoDepth)} cells of the zone carry no depth and are not drawn.` : '')
      );
    }
    if (state.on.coast) {
      out.push(
        `${sw(PALETTE.coast)}<b>Coastal flood zone</b> The zone is the flood of 1 in 1000 years on the sea level of 2100. ` +
          `The toolkit gives a zone and no water depth${this.coastCaveat ? `, and its caveat reads: “${this.coastCaveat}”` : ', and it models no defences'}. ` +
          `The zone appears in order of distance from the sea edge. That order is a drawing order and not a modelled flood. ` +
          `The line marks the inland limit of the zone. ` +
          src('grid50')
      );
    }
    if (state.on.fire) {
      out.push(
        `${sw(PALETTE.fire)}<b>Wildfire zone</b> ${f(this.fire.length)} cells of 100 m have a share in the zone. ` +
          `The size of a dot follows that share. The flicker is decoration: the data holds a zone and no fire. ` +
          src('grid100')
      );
    }
    if (state.on.heat) {
      out.push(
        `${sw(PALETTE.heat)}<b>Extreme heat, whole city</b> Band hot_days gives ${f(this.heat.lo)} to ${f(this.heat.hi)} ${this.heat.unit || 'days per year'} across the city. ` +
          `${this.heatCellKm ? `Its cells are ${f(this.heatCellKm)} km across` : 'Its cells are coarse'}, so the twin tints the whole city evenly. ` +
          src('grid100')
      );
    }
    if (this.zero.length) {
      const none = this.zero.every((z) => z.inZone === 0);
      out.push(
        `<b>${none ? 'No zone cell in Valencia' : 'Other zones'}</b> The in_zone bands hold ` +
          this.zero.map((z) => `${z.label} in ${f(z.inZone)} of ${f(z.valid)} cells`).join(', ') +
          `. ` +
          src('grid100') +
          // residents in these zones come from the registry, and only once the entry is verified
          this.zero
            .map((z) => {
              const n = z.number && ctx.numbers.verified ? ctx.numbers.verified(z.number) : null;
              return n ? ` The registry counts ${f(n.value)} residents in the ${z.label} zone (${receiptText(ctx.numbers.receipt(z.number))}).` : '';
            })
            .join('')
      );
    }
    // the core wraps the legend of a module in one .legend-block; this gives every worst case its own block
    return out.join('</div><div class="legend-block">');
  }
};
