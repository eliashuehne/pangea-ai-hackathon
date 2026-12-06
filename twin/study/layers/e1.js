/* global deck */
// E1 "Area and edge": calm flat areas with a clear edge, one hue per worst case, and the form says what
// the data holds. Solid steps = a depth is known (river). Hatch = a zone without depth (coast).
// Stipple = wildfire zone. An outline around the whole city = heat. Buildings in a zone take its hue.

import { DEPTH_BREAKS_M } from './data.js';
import { C, art, bitmap, flatArt, lines, paint, sampler, scaleOf, inside, withAlpha, mix, css, footprints, shownHazard, FLAT } from './common.js';
import { hazardWords, planWords, networkWords, fmt } from './words.js';

const PERIOD_PX = 11; // hatch and stipple repeat about every 11 screen pixels
const FILL_ALPHA = 218;
const clamp01 = (v) => Math.max(0, Math.min(1, v));
let intakeMax = 1;

function riverArt(D) {
  const f = D.fields.river;
  const g = f.g;
  const m = sampler(f.mask, g.width, g.height);
  const d = sampler(f.depth, g.width, g.height);
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const depth = d(fx, fy);
    const col = depth < DEPTH_BREAKS_M[0] ? C.riverSteps[0] : depth < DEPTH_BREAKS_M[1] ? C.riverSteps[1] : C.riverSteps[2];
    out[0] = col[0];
    out[1] = col[1];
    out[2] = col[2];
    out[3] = FILL_ALPHA * a;
  });
}

function coastArt(D, S) {
  const f = D.fields.coast;
  const g = f.g;
  const scale = scaleOf(g);
  const m = sampler(f.mask, g.width, g.height);
  const mx = g.metres.x / scale;
  const my = g.metres.y / scale;
  const period = PERIOD_PX * S.mpp * 1.414;
  const stroke = period * 0.24;
  return paint(g, scale, (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const k = (px * mx + py * my) % period;
    const cov = clamp01((stroke / 2 - Math.abs(k - period / 2)) / (my * 1.2) + 0.5);
    out[0] = C.coast[0] + (C.coastLine[0] - C.coast[0]) * cov;
    out[1] = C.coast[1] + (C.coastLine[1] - C.coast[1]) * cov;
    out[2] = C.coast[2] + (C.coastLine[2] - C.coast[2]) * cov;
    out[3] = (52 + (235 - 52) * cov) * a;
  });
}

function fireArt(D, S) {
  const f = D.fields.fire;
  const g = f.g;
  const scale = scaleOf(g);
  const m = sampler(f.mask, g.width, g.height);
  const mx = g.metres.x / scale;
  const my = g.metres.y / scale;
  const period = PERIOD_PX * S.mpp;
  const rowH = period * 0.866;
  const r = period * 0.21;
  return paint(g, scale, (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const y = py * my;
    const row = Math.floor(y / rowH);
    const x = px * mx + (row & 1 ? period / 2 : 0);
    const dist = Math.hypot((x % period) - period / 2, (y % rowH) - rowH / 2);
    const cov = clamp01((r - dist) / (my * 1.2) + 0.5);
    out[0] = C.fire[0];
    out[1] = C.fire[1];
    out[2] = C.fire[2];
    out[3] = (44 + (235 - 44) * cov) * a;
  });
}

function freedArt(D) {
  const f = D.fields.freed;
  const g = f.g;
  const m = sampler(f.mask, g.width, g.height);
  const col = mix(C.white, C.plan, 0.26);
  return paint(g, scaleOf(g), (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    out[0] = col[0];
    out[1] = col[1];
    out[2] = col[2];
    out[3] = 215 * a;
  });
}

const TINT = { river: C.river, coast: C.coastLine, fire: C.fire };

// ---- city systems. They add no hue: power is a neutral slate, everything the plan plants or builds is the
// plan green, a heat spot is the heat hue. The form tells the systems apart: panels and squares are power,
// rows of dots are trees, a green building or a round pin is a shelter.
const POWER = [62, 78, 104];
const SPOT_BUILDING = [247, 222, 170];
const WETLAND = [190, 226, 224];
const PIN_M = 46; // display assumption: a pin stands this far above the ground, or 26 m above a roof

/** Solar canopies over paved yards: horizontal rows, the same size on screen at every zoom step. */
function rowsArt(D, S) {
  const f = D.fields.groundPv;
  const g = f.g;
  const scale = scaleOf(g);
  const m = sampler(f.mask, g.width, g.height);
  const my = g.metres.y / scale;
  const period = 9 * S.mpp;
  const stroke = period * 0.36;
  return paint(g, scale, (fx, fy, px, py, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const k = (py * my) % period;
    const cov = clamp01((stroke / 2 - Math.abs(k - period / 2)) / (my * 1.2) + 0.5);
    out[0] = POWER[0];
    out[1] = POWER[1];
    out[2] = POWER[2];
    out[3] = (36 + (235 - 36) * cov) * a;
  });
}

/** One small atlas for the pins: round = shelter, square = substation. */
function pinAtlas() {
  const size = 64;
  const names = ['shelter', 'sub-new', 'sub-today', 'sub-zone'];
  const cv = document.createElement('canvas');
  cv.width = size * names.length;
  cv.height = size;
  const c = cv.getContext('2d');
  const mapping = {};
  names.forEach((name, i) => {
    const x = i * size + size / 2;
    const y = size / 2;
    mapping[name] = { x: i * size, y: 0, width: size, height: size, mask: false };
    c.lineWidth = 7;
    if (name === 'shelter') {
      c.beginPath();
      c.arc(x, y, 22, 0, Math.PI * 2);
      c.fillStyle = css(C.plan);
      c.fill();
      c.strokeStyle = '#ffffff';
      c.stroke();
      return;
    }
    c.beginPath();
    c.roundRect(x - 21, y - 21, 42, 42, 6);
    c.fillStyle = name === 'sub-new' ? css(POWER) : '#ffffff';
    c.fill();
    c.strokeStyle = name === 'sub-new' ? '#ffffff' : name === 'sub-today' ? css(POWER) : css(C.ghost);
    c.stroke();
    if (name === 'sub-zone') {
      c.lineWidth = 6;
      c.beginPath();
      c.moveTo(x - 11, y - 11);
      c.lineTo(x + 11, y + 11);
      c.moveTo(x + 11, y - 11);
      c.lineTo(x - 11, y + 11);
      c.stroke();
    }
  });
  return { atlas: cv, mapping };
}

export default {
  id: 'E1',
  name: 'Area and edge',

  under(D, S) {
    intakeMax = D.intakeMax || 1;
    const out = [];
    const mk = Math.round(S.mpp * 10);
    if (S.mode === 'plan') {
      out.push(bitmap('e1-freed', art('e1-freed', () => freedArt(D))));
      out.push(lines('e1-freed-edge', D.outlines.freed, withAlpha(C.plan, 230), 1.8));
      out.push(footprints('e1-ghosts', D.buildingsZoned, withAlpha(C.ghost, 150), 1));
    }
    if (S.on.heat) {
      out.push(new deck.GeoJsonLayer({
        id: 'e1-heat',
        data: D.boundary,
        filled: true,
        stroked: true,
        getFillColor: withAlpha(C.heat, 30),
        getLineColor: withAlpha(C.heat, 255),
        getLineWidth: 5,
        lineWidthUnits: 'pixels',
        parameters: FLAT
      }));
    }
    if (S.on.fire) {
      out.push(bitmap('e1-fire', art(`e1-fire-${mk}`, () => fireArt(D, S))));
      out.push(lines('e1-fire-edge', D.outlines.fire, withAlpha(C.fire, 255), 2.2));
    }
    // the river steps lie under the coast hatch, so an area in both zones shows both
    if (S.on.river) {
      out.push(bitmap('e1-river', art('e1-river', () => riverArt(D))));
      D.outlines.riverDepth.forEach((segs, i) => out.push(lines(`e1-river-depth-${i}`, segs, [255, 255, 255, 170], 1)));
    }
    if (S.on.coast) {
      out.push(bitmap('e1-coast', art(`e1-coast-${mk}`, () => coastArt(D, S))));
      out.push(lines('e1-coast-edge', D.outlines.coast, withAlpha(C.coastLine, 255), 2.2));
    }
    if (S.on.river) out.push(lines('e1-river-edge', D.outlines.river, withAlpha(C.river, 255), 2.4));
    const Y = D.systems;
    if (S.systems === 'power') {
      out.push(bitmap('e1-gpv', art(`e1-gpv-${mk}`, () => rowsArt(D, S))));
      out.push(lines('e1-gpv-edge', D.outlines.groundPv, withAlpha(POWER, 255), 1.8));
    }
    if (S.systems === 'shade') {
      out.push(bitmap('e1-spot', art('e1-spot', () => flatArt(D.fields.heatSpot, C.heat)), { opacity: 0.18 }));
      out.push(lines('e1-spot-edge', D.outlines.heatSpot, withAlpha(C.heat, 255), 2.2));
      out.push(new deck.PolygonLayer({
        id: 'e1-wetland',
        data: Y.wetlands,
        getPolygon: (d) => d.polygon,
        filled: true,
        stroked: true,
        getFillColor: withAlpha(WETLAND, 220),
        getLineColor: withAlpha(C.plan, 255),
        getLineWidth: 2,
        lineWidthUnits: 'pixels',
        parameters: FLAT
      }));
      out.push(new deck.PathLayer({ id: 'e1-trees-line', data: Y.treeRows, getPath: (d) => d, getColor: C.plan, getWidth: 7, widthUnits: 'meters', widthMinPixels: 2.4, capRounded: true, jointRounded: true, parameters: FLAT }));
      out.push(new deck.ScatterplotLayer({
        id: 'e1-trees-dots',
        data: Y.treeDots,
        getPosition: (d) => d,
        getRadius: 8,
        radiusUnits: 'meters',
        radiusMinPixels: 2.6,
        getFillColor: mix(C.plan, C.ink, 0.25),
        stroked: true,
        getLineColor: [255, 255, 255],
        getLineWidth: 1,
        lineWidthUnits: 'pixels',
        parameters: FLAT
      }));
    }
    return out;
  },

  building(b, S) {
    if (S.systems === 'shelters' && b.shelter) return mix(C.white, C.plan, b.shelter === 'new_shelter' ? 0.92 : 0.62);
    if (S.systems === 'shade' && b.spot) return SPOT_BUILDING;
    if (S.mode === 'plan') return b.intake > 0 && S.change ? mix([226, 242, 233], C.plan, 0.15 + 0.7 * Math.sqrt(b.intake / intakeMax)) : null;
    const hz = shownHazard(b.hz, S.on);
    return hz ? TINT[hz] : null;
  },

  over(D, S) {
    const out = [];
    if (S.systems === 'power' || S.systems === 'shelters') {
      const Y = D.systems;
      const pins = [];
      if (S.systems === 'power') {
        // panels on the roofs: an inset field with the usable share of the footprint from the registry
        const share = D.number('valencia.energy.rooftop.usable_share');
        const k = Math.sqrt(share ? share.value : 0.3);
        const panels = art('e1-panels', () => D.buildingsSafe.filter((b) => b.pv).map((b) => ({ polygon: [b.polygon[0].map(([x, y]) => [b.lon + (x - b.lon) * k, b.lat + (y - b.lat) * k, b.h + 0.3])] })));
        out.push(new deck.SolidPolygonLayer({ id: 'e1-panels', data: panels, extruded: true, getPolygon: (d) => d.polygon, getElevation: 0.6, getFillColor: POWER, material: false }));
        for (const sub of Y.substations) {
          pins.push({ base: [sub.position[0], sub.position[1], 0], pos: [sub.position[0], sub.position[1], PIN_M], icon: sub.kind === 'substation_new' ? 'sub-new' : sub.inZone ? 'sub-zone' : 'sub-today', size: sub.kind === 'substation_new' ? 30 : 24 });
        }
      } else {
        for (const sh of Y.shelters) {
          if (sh.kind !== 'new_shelter') continue;
          pins.push({ base: [sh.position[0], sh.position[1], sh.z], pos: [sh.position[0], sh.position[1], sh.z + 26], icon: 'shelter', size: 28 });
        }
      }
      const A = art('e1-pin-atlas', pinAtlas);
      out.push(new deck.LineLayer({ id: `e1-pin-stems-${S.systems}`, data: pins, getSourcePosition: (d) => d.base, getTargetPosition: (d) => d.pos, getColor: withAlpha(C.ink, 200), getWidth: 1.6, widthUnits: 'pixels' }));
      out.push(new deck.IconLayer({
        id: `e1-pins-${S.systems}`,
        data: pins,
        iconAtlas: A.atlas,
        iconMapping: A.mapping,
        getIcon: (d) => d.icon,
        getPosition: (d) => d.pos,
        getSize: (d) => d.size,
        sizeUnits: 'pixels',
        billboard: true,
        parameters: { depthCompare: 'always', depthWriteEnabled: false }
      }));
    }
    if (S.change) {
      const hazardColor = (hz) => (hz & 1 ? C.river : hz & 2 ? C.coastLine : hz & 4 ? C.fire : C.ghost);
      out.push(new deck.ArcLayer({
        id: 'e1-flows',
        data: D.majorFlows,
        getSourcePosition: (f) => [f.from[0], f.from[1], 0],
        getTargetPosition: (f) => [f.to[0], f.to[1], 0],
        getSourceColor: (f) => withAlpha(hazardColor(f.hz), 200),
        getTargetColor: withAlpha(C.plan, 240),
        getWidth: (f) => 1.2 + 4.5 * Math.sqrt(f.residents / D.residentsMax),
        widthUnits: 'pixels',
        getHeight: 0.16
      }));
    }
    if (S.network) {
      const w = (e) => 6 + 30 * Math.sqrt(e.rel);
      const path = (id, data, getPath, color, width, min) =>
        new deck.PathLayer({ id, data, getPath, getColor: color, getWidth: width, widthUnits: 'meters', widthMinPixels: min, capRounded: true, jointRounded: true, parameters: FLAT });
      out.push(path('e1-net-casing', D.edges, (e) => e.path, [255, 255, 255, 240], (e) => w(e) + 10, 4));
      out.push(path('e1-net', D.edges, (e) => e.path, C.net, w, 2));
      out.push(path('e1-cross-casing', D.crossings, (x) => x.path, [255, 255, 255, 255], 52, 10));
      out.push(path('e1-cross', D.crossings, (x) => x.path, mix(C.net, C.ink, 0.25), 34, 6));
      const ends = D.crossings.flatMap((x) => [x.path[0], x.path[x.path.length - 1]]);
      out.push(new deck.ScatterplotLayer({
        id: 'e1-cross-ends',
        data: ends,
        getPosition: (p) => p,
        getRadius: 30,
        radiusUnits: 'meters',
        radiusMinPixels: 6,
        getFillColor: [255, 255, 255],
        stroked: true,
        getLineColor: mix(C.net, C.ink, 0.25),
        getLineWidth: 9,
        lineWidthUnits: 'meters',
        lineWidthMinPixels: 2,
        parameters: FLAT
      }));
    }
    return out;
  },

  legend(D, S) {
    const rows = [];
    const steps = C.riverSteps.map((c) => css(c));
    if (S.on.river) rows.push({ sw: { kind: 'steps', colors: steps, edge: css(C.river), ticks: DEPTH_BREAKS_M.map((m) => `${m} m`) }, ...hazardWords(D, S, 'river') });
    if (S.on.coast) rows.push({ sw: { kind: 'hatch', color: css(C.coastLine), edge: css(C.coastLine), bg: css(C.coast, 0.2) }, ...hazardWords(D, S, 'coast', 'zone without depth') });
    if (S.on.fire) rows.push({ sw: { kind: 'dots', color: css(C.fire), edge: css(C.fire), bg: css(C.fire, 0.16) }, ...hazardWords(D, S, 'fire') });
    if (S.on.heat) rows.push({ sw: { kind: 'fill', color: css(C.heat, 0.14), edge: css(C.heat), lw: 4 }, ...hazardWords(D, S, 'heat') });
    if (S.change) {
      const p = planWords(D);
      rows.push({ sw: { kind: 'fill', color: css(mix(C.white, C.plan, 0.26)), edge: css(C.plan) }, label: 'Freed land', note: p.freed });
      rows.push({ sw: { kind: 'line', color: css(C.river), to: css(C.plan), width: 5, arc: true }, label: 'Moves', note: p.moves });
      rows.push({ sw: { kind: 'box', color: css(mix([226, 242, 233], C.plan, 0.7)), side: css(mix(C.plan, C.ink, 0.25)) }, label: 'Buildings that take residents in' });
      rows.push({ sw: { kind: 'fill', color: null, edge: css(C.ghost), lw: 1.5 }, label: 'Buildings removed from the zones' });
    }
    if (S.network) {
      rows.push({ sw: { kind: 'line', color: css(C.net), casing: '#ffffff', width: 6 }, label: 'Living network', note: 'width follows the share of trips' });
      rows.push({ sw: { kind: 'line', color: css(mix(C.net, C.ink, 0.25)), casing: '#ffffff', width: 12 }, label: 'Crossing through a zone', note: networkWords(D).crossings });
    }
    const n = D.systems.counts;
    const reg = (id) => {
      const v = D.number(id);
      return v ? fmt(v) : null;
    };
    if (S.systems === 'power') {
      const roofs = reg('valencia.energy.rooftop.buildings_count');
      const mwp = reg('valencia.energy.ground.capacity_mwp');
      const subs = reg('valencia.energy.substations.count');
      const inZone = reg('valencia.energy.substations.in_zone_count');
      rows.push({ sw: { kind: 'fill', color: css(POWER), edge: null }, label: 'Solar on roofs', note: roofs ? `${roofs} buildings` : '' });
      rows.push({ sw: { kind: 'rows', color: css(POWER), edge: css(POWER), bg: css(POWER, 0.1) }, label: 'Solar canopies over paved yards', note: mwp ? `${mwp} MWp` : '' });
      rows.push({
        sw: { kind: 'square', items: [{ fill: css(POWER), stroke: '#ffffff' }, { fill: '#ffffff', stroke: css(POWER) }, { fill: '#ffffff', stroke: css(C.ghost) }] },
        label: 'Substation: new, stays, in a zone',
        note: subs && inZone ? `${inZone} of ${subs} stand in a zone and get a replacement` : ''
      });
    }
    if (S.systems === 'shade') {
      rows.push({ sw: { kind: 'fill', color: css(C.heat, 0.18), edge: css(C.heat), lw: 3 }, label: 'Heat spots', note: `${n.heat_spot || 0} places, their buildings in a light amber` });
      rows.push({ sw: { kind: 'dot', color: css(mix(C.plan, C.ink, 0.25)), count: 5, r: 4.5, lw: 1 }, label: 'Tree rows', note: `${n.tree_row || 0} streets` });
      rows.push({ sw: { kind: 'fill', color: css(WETLAND), edge: css(C.plan) }, label: 'Retention wetlands', note: `${n.wetland || 0} on freed land` });
    }
    if (S.systems === 'shelters') {
      rows.push({ sw: { kind: 'box', color: css(mix(C.white, C.plan, 0.62)), side: css(mix(C.plan, C.ink, 0.3)) }, label: 'Shelter in an existing building', note: `${n.existing_building || 0}` });
      rows.push({ sw: { kind: 'dot', color: css(C.plan), count: 1, r: 9, lw: 3 }, label: 'New shelter', note: `${n.new_shelter || 0}` });
    }
    return rows;
  }
};
