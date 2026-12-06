// Package 6: the living network. It grows on today's streets, outside the counted zones, and crosses
// the river zone on a few hardened crossings.
// This is the walking skeleton for the network format v1 (files in network/, written by
// scripts/build_network.py on the branch netzmodell). Without the files the module draws nothing.
// Contract: twin/README.md. Layer ids must start with "network-".
//
// edges.geojson      LineStrings in growth direction: order, dist_m, length_m, class, crossing, flow
// crossings.geojson  LineStrings through the zone: id, name, required, depth_max_m, flood_level_m,
//                    anchor [lon, lat], zone_length_m, trips_share, receipt, verified, numbers
// cut.geojson        today's roads inside counted zones: hazards
// meta.json          key figures and assumptions
//
// ?network=<folder> reads the files from another folder (for test data).

import { PALETTE, rgb, E1 } from '../core/style.js';
import * as e1 from './e1/network.js'; // the look E1, used when E1 is on

const LIFT_M = 6; // display assumption: a crossing is drawn this far above the 1-in-500 water depth
const WIDTH_MIN_M = 4; // line width at flow 0
const WIDTH_MAX_M = 34; // line width of the street with the largest flow in the file
const CUT_WIDTH_M = 4; // line width of today's streets inside a zone that is switched on
const CUT_OPACITY = 0.3; // they stay faint so that the network is the brightest layer
const TIP_SHARE = 0.035; // length of the bright growing tip, as a share of the whole growth
const HAZARD_OF = { flood_river: 'river', flood_coast: 'coast', wildfire: 'fire' };

function metres(a, b) {
  const la = ((a[1] + b[1]) / 2) * (Math.PI / 180);
  const dx = (b[0] - a[0]) * 111320 * Math.cos(la);
  const dy = (b[1] - a[1]) * 110574;
  return Math.hypot(dx, dy);
}

export default {
  id: 'network',

  // group 'layer': the key 0 (all worst cases) leaves this switch alone.
  controls: [
    { id: 'network', key: '5', label: 'Living network', note: 'safe routes on today’s streets', color: PALETTE.network, duration_s: 20, fade_s: 2, group: 'layer' }
  ],

  async load(ctx) {
    const base = (ctx.params.get('network') || 'network').replace(/\/$/, '');
    const [edges, crossings, cut, meta] = await Promise.all([
      ctx.optionalJson(`${base}/edges.geojson`, null),
      ctx.optionalJson(`${base}/crossings.geojson`, null),
      ctx.optionalJson(`${base}/cut.geojson`, null),
      ctx.optionalJson(`${base}/meta.json`, null)
    ]);
    this.base = base;
    this.meta = meta;
    this.empty = !edges || !edges.features || !edges.features.length;
    if (this.empty) return;

    // Each vertex gets the time at which the growth reaches it: dist_m of the edge plus the length so far.
    let tMax = 0;
    this.edges = edges.features
      .filter((f) => f.geometry && f.geometry.type === 'LineString')
      .map((f) => {
        const c = f.geometry.coordinates;
        const p = f.properties || {};
        const times = [p.dist_m || 0];
        for (let i = 1; i < c.length; i++) times.push(times[i - 1] + metres(c[i - 1], c[i]));
        tMax = Math.max(tMax, times[times.length - 1]);
        return { path: c, times, flow: Math.max(0, Math.min(1, p.flow || 0)), crossing: p.crossing || null };
      });
    this.tMax = tMax || 1;
    // widths are relative to the largest flow in the file
    const flowMax = this.edges.reduce((m, e) => Math.max(m, e.flow), 0) || 1;
    for (const e of this.edges) e.rel = e.flow / flowMax;

    // A crossing is drawn as an arc that rises above the water depth of the 1-in-500 flood.
    this.crossings = ((crossings && crossings.features) || [])
      .filter((f) => f.geometry && f.geometry.type === 'LineString')
      .map((f) => {
        const c = f.geometry.coordinates;
        const p = f.properties || {};
        const top = (p.depth_max_m || 0) + LIFT_M;
        const cum = [0];
        for (let i = 1; i < c.length; i++) cum.push(cum[i - 1] + metres(c[i - 1], c[i]));
        const total = cum[cum.length - 1] || 1;
        // ramps over the first and last 15 % of the route, level in between
        const path = c.map((pt, i) => {
          const u = cum[i] / total;
          const ramp = u <= 0.15 ? u / 0.15 : u >= 0.85 ? (1 - u) / 0.15 : 1;
          return [pt[0], pt[1], top * Math.sin((Math.PI / 2) * ramp)];
        });
        return { path, props: p, time: 0 };
      });
    // A crossing appears when the growth reaches the first edge that carries its id.
    const firstTime = {};
    for (const e of this.edges) if (e.crossing && (firstTime[e.crossing] == null || e.times[0] < firstTime[e.crossing])) firstTime[e.crossing] = e.times[0];
    for (const x of this.crossings) x.time = firstTime[x.props.id] ?? 0;

    this.cut = ((cut && cut.features) || []).filter((f) => f.geometry && f.geometry.type === 'LineString').map((f) => ({
      path: f.geometry.coordinates,
      hazards: (f.properties && f.properties.hazards) || []
    }));
    this.cutBy = {};
    for (const [hazard, id] of Object.entries(HAZARD_OF)) this.cutBy[id] = this.cut.filter((r) => r.hazards.includes(hazard));
  },

  layers(state, ctx) {
    if (this.empty) return [];
    const { deck } = ctx;
    const p = state.progress.network ?? 0;
    if (p <= 0) return [];
    const now = p * this.tMax;
    const yellow = rgb(PALETTE.network);
    const width = (d) => WIDTH_MIN_M + (WIDTH_MAX_M - WIDTH_MIN_M) * Math.sqrt(d.rel);
    const layers = [];

    // Today's streets inside a zone that is switched on: the worst case cuts them.
    for (const [id, roads] of Object.entries(this.cutBy)) {
      const q = state.progress[id] ?? 0;
      if (q <= 0 || !roads.length) continue;
      layers.push(new deck.PathLayer({
        id: `network-cut-${id}`,
        data: roads,
        getPath: (d) => d.path,
        getColor: rgb(PALETTE.bad, 200),
        getWidth: CUT_WIDTH_M,
        widthUnits: 'meters',
        widthMinPixels: 0.6,
        opacity: CUT_OPACITY * q * Math.min(1, p * 4)
      }));
    }

    const trips = (id, extra) => new deck.TripsLayer({
      id,
      data: this.edges,
      getPath: (d) => d.path,
      getTimestamps: (d) => d.times,
      currentTime: now,
      widthUnits: 'meters',
      capRounded: true,
      jointRounded: true,
      ...extra
    });
    // glow, thread and the bright growing tip
    layers.push(trips('network-glow', { trailLength: this.tMax * 2, fadeTrail: false, getColor: yellow, getWidth: (d) => width(d) * 3.2, widthMinPixels: 3, opacity: 0.12 }));
    layers.push(trips('network-edges', { trailLength: this.tMax * 2, fadeTrail: false, getColor: yellow, getWidth: width, widthMinPixels: 1.2, opacity: 0.95 }));
    if (p < 1) layers.push(trips('network-tip', { trailLength: this.tMax * TIP_SHARE, fadeTrail: true, getColor: [255, 255, 235], getWidth: (d) => width(d) * 1.6, widthMinPixels: 2, opacity: 1 }));

    const shown = this.crossings.filter((x) => x.time <= now);
    if (shown.length) {
      layers.push(new deck.PathLayer({
        id: 'network-crossings',
        data: shown,
        getPath: (d) => d.path,
        getColor: (d) => (d.props.required ? [255, 250, 215] : yellow),
        getWidth: 16,
        widthUnits: 'meters',
        widthMinPixels: 3,
        capRounded: true,
        jointRounded: true,
        pickable: true,
        updateTriggers: { getPath: shown.length }
      }));
    }
    return E1 ? e1.network(layers) : layers;
  },

  onClick(info) {
    if (info.layer.id !== 'network-crossings' || !info.object) return null;
    const p = info.object.props;
    const receipt = p.verified && p.receipt ? p.receipt : null;
    const status = p.verified ? undefined : 'not verified yet';
    const card = {
      kicker: 'Network · hardened crossing',
      title: p.name ? `${p.id} · ${p.name}` : p.id,
      rows: [
        { label: 'Deepest water on the route, 1-in-500-year river flood', value: p.depth_max_m, unit: 'm', receipt, status },
        { label: 'Length inside counted zones', value: p.zone_length_m, unit: 'm', receipt, status },
        { label: 'Share of resident-weighted trips that use it', value: p.trips_share, receipt, status },
        { label: 'Needed to connect every district', value: p.required ? 'yes' : 'no' }
      ],
      note: `The crossing is drawn ${LIFT_M} m above the deepest water on its route. That height is a display assumption.`,
      source: `${this.base}/crossings.geojson`
    };
    return E1 ? e1.card(card) : card;
  },

  legend(state) {
    if (this.empty) return state.on.network ? '<b>Living network</b> The files in network/ are not in this checkout yet.' : '';
    if (!state.on.network) return '';
    if (E1) return e1.legendNetwork(this);
    const fixture = this.meta && this.meta.fixture ? ' <b>These are synthetic test data, not the network model.</b>' : '';
    return `<span class="sw" style="background:${PALETTE.network}"></span><b>Living network</b> Line width follows the share of resident-weighted trips on each street. Crossings are drawn ${LIFT_M} m above the deepest water on their route (display assumption). Red streets lie inside a zone that is switched on.${fixture}`;
  }
};
