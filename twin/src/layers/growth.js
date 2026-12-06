// Package 6b: the network grown by the adaptive model of Tero et al. 2010 (Science 327:439-442,
// "Rules for biologically inspired adaptive network design", the model behind the slime mould
// experiment that rebuilt the Tokyo rail network). Written by scripts/grow_network.py.
// Format living-city-growth/1, files in network/growth/:
//
// tubes.geojson      LineStrings, one per tube (road chain between junctions): id, reach_m, zone_m,
//                    hazards, crossing (G1 ...), alive, r_final
// frames.json        frames[k] = {t, t_model, step, phase, r}; t is the share of the playback (0 to 1,
//                    by frame), t_model the model time, phase the name of the phase the frame belongs
//                    to. r holds one value 0..255 per tube, in the order of tubes.geojson:
//                    r = 255 (D / d_ref)^(1/4), the tube radius from D = pi r^4 / (8 eta)
// crossings.geojson  places where the grown network passes a counted zone: id, kind, name, zone_m,
//                    depth_max_m, stage1 (ids of stage 1 crossings on the same tubes)
// meta.json          parameters with their place in the paper, rules, measures, comparison with stage 1
//
// ?growth=<folder> reads the files from another folder. network/growth/strike holds the worst-case
// run of the same model: the same format, with an event at the frame where the worst case strikes.
// The switch plays the frames of the file in order: the playback position maps linearly to the frame
// index, and the radii are interpolated between two frames. The phases come from the file, not from
// this module.

import { PALETTE, rgb, E1 } from '../core/style.js';
import * as e1 from './e1/network.js'; // the look E1, used when E1 is on

const WIDTH_MAX_M = 34; // width of a tube with r = 255 (display choice)
const WIDTH_MIN_PX = 0.7;

export default {
  id: 'growth',

  controls: [
    { id: 'growth', key: '8', label: 'Growing network', note: 'adaptive model of Tero et al. 2010', color: PALETTE.network, duration_s: 24, fade_s: 2, group: 'layer' }
  ],

  async load(ctx) {
    const base = (ctx.params.get('growth') || 'network/growth').replace(/\/$/, '');
    const [tubes, frames, crossings, meta] = await Promise.all([
      ctx.optionalJson(`${base}/tubes.geojson`, null),
      ctx.optionalJson(`${base}/frames.json`, null),
      ctx.optionalJson(`${base}/crossings.geojson`, null),
      ctx.optionalJson(`${base}/meta.json`, null)
    ]);
    this.base = base;
    this.meta = meta;
    this.empty = !tubes || !tubes.features || !frames || !frames.frames || !frames.frames.length;
    if (this.empty) return;
    this.tubes = tubes.features.map((f, i) => ({ i, path: f.geometry.coordinates, p: f.properties || {} }));
    this.n = this.tubes.length;
    this.frames = frames.frames.map((f) => Uint8Array.from(f.r));
    // model time per frame; older files only have t
    this.times = frames.frames.map((f) => (Number.isFinite(f.t_model) ? f.t_model : f.t));
    this.phases = frames.frames.map((f) => f.phase || '');
    this.phase = '';
    // events: [{frame, t_model, what}], for example the frame at which the worst case strikes
    this.events = Array.isArray(frames.events) ? frames.events.filter((e) => Number.isFinite(e.frame)) : [];
    this.at = 0;
    this.r = new Float32Array(this.n);
    this.crossings = ((crossings && crossings.features) || []).map((f) => ({ paths: f.geometry.coordinates, p: f.properties || {} }));
    this.tAt = 0;
  },

  // tube radii (0..255) for the playback position p: p maps linearly to the frame index
  radii(p) {
    const F = this.frames.length;
    if (F === 1) {
      this.r.set(this.frames[0]);
      this.tAt = this.times[0];
      this.phase = this.phases[0];
      return;
    }
    const x = Math.max(0, Math.min(1, p)) * (F - 1);
    const k = Math.min(F - 2, Math.floor(x));
    const w = Math.min(1, x - k);
    const a = this.frames[k];
    const b = this.frames[k + 1];
    for (let i = 0; i < this.n; i++) this.r[i] = a[i] + (b[i] - a[i]) * w;
    this.tAt = this.times[k] + (this.times[k + 1] - this.times[k]) * w;
    this.phase = this.phases[w < 0.5 ? k : k + 1];
    this.at = x;
  },

  layers(state, ctx) {
    if (this.empty) return [];
    const p = state.progress.growth ?? 0;
    if (p <= 0) return [];
    this.radii(p);
    // the legend names the phase and the model time: refresh it when either changes
    const shown = `${this.phase}|${Math.round(this.tAt)}|${this.events.filter((e) => this.at >= e.frame).length}`;
    if (shown !== this.shown) {
      this.shown = shown;
      ctx.ui.legendChanged();
    }
    const { deck } = ctx;
    const key = Math.round(p * 4000);
    const yellow = rgb(PALETTE.network);
    const red = rgb(PALETTE.bad);
    const r = this.r;
    const layers = [
      new deck.PathLayer({
        id: 'growth-tubes',
        data: this.tubes,
        getPath: (d) => d.path,
        getWidth: (d) => (r[d.i] >= 1 ? (WIDTH_MAX_M * r[d.i]) / 255 : 0),
        getColor: (d) => {
          const c = d.p.zone_m > 0 ? red : yellow;
          return [c[0], c[1], c[2], r[d.i] >= 1 ? Math.min(255, 40 + r[d.i]) : 0];
        },
        widthUnits: 'meters',
        widthMinPixels: WIDTH_MIN_PX,
        capRounded: true,
        jointRounded: true,
        pickable: true,
        updateTriggers: { getWidth: key, getColor: key }
      })
    ];
    if (p >= 1 && this.crossings.length) {
      layers.push(new deck.PathLayer({
        id: 'growth-crossings',
        data: this.crossings.flatMap((c) => c.paths.map((path) => ({ path, p: c.p }))),
        getPath: (d) => d.path,
        getColor: [255, 250, 215],
        getWidth: 14,
        widthUnits: 'meters',
        widthMinPixels: 2.5,
        capRounded: true,
        jointRounded: true,
        pickable: true
      }));
    }
    return E1 ? e1.growth(layers) : layers;
  },

  onClick(info) {
    if (!info.object) return null;
    if (info.layer.id === 'growth-crossings') {
      const p = info.object.p;
      return {
        kicker: 'Grown network · crossing of a counted zone',
        title: p.name ? `${p.id} · ${p.name}` : p.id,
        rows: [
          { label: 'Kind', value: p.kind },
          { label: 'Length inside counted zones', value: p.zone_m, unit: 'm' },
          { label: 'Deepest water on the candidate route, 1-in-500-year river flood', value: p.depth_max_m, unit: 'm' },
          { label: 'Stage 1 crossings on the same tubes', value: (p.stage1 || []).join(', ') || 'none' }
        ],
        note: 'Kept by the adaptive model; the route was a candidate link of stage 1.',
        source: `${this.base}/crossings.geojson`
      };
    }
    if (info.layer.id === 'growth-tubes') {
      const p = info.object.p;
      return {
        kicker: 'Grown network · tube',
        title: p.name ? `${p.id} · ${p.name}` : p.id,
        rows: [
          { label: 'Length', value: p.length_m, unit: 'm' },
          { label: 'In the grown network', value: p.alive ? 'yes' : 'no' },
          { label: 'Relative tube radius at the end (0 to 255)', value: p.r_final }
        ],
        source: `${this.base}/tubes.geojson`
      };
    }
    return null;
  },

  legend(state) {
    if (this.empty) return state.on.growth ? '<b>Growing network</b> The files in network/growth/ are not in this checkout yet.' : '';
    if (!state.on.growth) return '';
    if (E1) return e1.legendGrowth(this);
    const esc = (t) => String(t).replace(/[&<>]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' }[c]));
    const past = this.events
      .filter((e) => this.at >= e.frame)
      .map((e) => ` At model time ${Number(e.t_model).toFixed(1)}: ${esc(e.what)}.`)
      .join('');
    const par = this.meta && this.meta.params ? ` I0 = ${this.meta.params.I0}, gamma = ${this.meta.params.gamma}.` : '';
    return `<span class="sw" style="background:${PALETTE.network}"></span><b>Growing network</b> Adaptive network model of Tero et al. 2010 on today's safe streets, phase ${this.phase || 'not named in the file'}, model time t_model = ${this.tAt.toFixed(1)}.${par} Width follows the tube radius. Red tubes pass a counted zone.${past}`;
  }
};
