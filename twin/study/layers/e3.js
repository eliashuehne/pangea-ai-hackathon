/* global deck */
// E3 "Only the affected": the world stays neutral. A zone is a hairline. What stands out are the
// buildings in a zone and the people: one dot per 100 residents, placed on a roof of their 100 m cell.
// Heat reaches everyone, so every dot shows. In the plan a ring marks where residents lived, a dot
// where they live now, and a thin line joins the two.

import { DEPTH_BREAKS_M, PEOPLE_PER_DOT, HZ } from './data.js';
import { C, art, bitmap, flatArt, lines, withAlpha, mix, css, footprints, shownHazard, FLAT } from './common.js';
import { hazardWords, planWords, networkWords } from './words.js';

const RIVER_BY_DEPTH = [[124, 170, 232], [48, 114, 206], [20, 70, 158]]; // buildings: under 1 m, 1 to 3 m, over 3 m
const DOT = { river: C.river, coast: C.coastLine, fire: C.fire };
// people dots: the hue of the zone, darkened, so a dot stands out on a building of the same hue
const PERSON = { river: mix(C.river, C.ink, 0.5), coast: mix(C.coastLine, C.ink, 0.42), fire: mix(C.fire, C.ink, 0.38) };
const DOT_PX = 5.2;
const HEAT_DOT_PX = 2.3;

const riverTone = (b) => RIVER_BY_DEPTH[b.depth < DEPTH_BREAKS_M[0] ? 0 : b.depth < DEPTH_BREAKS_M[1] ? 1 : 2];

export default {
  id: 'E3',
  name: 'Only the affected',

  under(D, S) {
    const out = [];
    const w = S.base === 'aerial' ? 1.8 : 1.2;
    const a = S.base === 'aerial' ? 255 : 190;
    // the area itself is only a faint wash: it says where the zone is and leaves the stage to buildings and people
    const wash = S.base === 'aerial' ? 0.17 : 0.13;
    const hint = (id, field, color) => out.push(bitmap(`e3-wash-${id}`, art(`e3-wash-${id}`, () => flatArt(field, color)), { opacity: wash }));
    if (S.mode === 'plan') {
      hint('freed', D.fields.freed, C.plan);
      out.push(footprints('e3-ghosts', D.buildingsZoned, withAlpha(C.ghost, 170), 1));
      out.push(lines('e3-freed-edge', D.outlines.freed, withAlpha(C.plan, a), w));
    }
    if (S.on.fire) hint('fire', D.fields.fire, C.fire);
    if (S.on.coast) hint('coast', D.fields.coast, C.coastLine);
    if (S.on.river) hint('river', D.fields.river, C.river);
    if (S.on.heat) {
      out.push(new deck.GeoJsonLayer({ id: 'e3-heat', data: D.boundary, filled: false, stroked: true, getLineColor: withAlpha(C.heat, 255), getLineWidth: 1.6, lineWidthUnits: 'pixels', parameters: FLAT }));
    }
    if (S.on.fire) out.push(lines('e3-fire-edge', D.outlines.fire, withAlpha(C.fire, a), w));
    if (S.on.coast) out.push(lines('e3-coast-edge', D.outlines.coast, withAlpha(C.coastLine, a), w));
    if (S.on.river) out.push(lines('e3-river-edge', D.outlines.river, withAlpha(C.river, a), w));
    return out;
  },

  building(b, S) {
    if (S.mode === 'plan') return null;
    const hz = shownHazard(b.hz, S.on);
    if (!hz) return null;
    return hz === 'river' ? riverTone(b) : DOT[hz];
  },

  over(D, S) {
    const out = [];
    const dots = (id, data, color, radius, ring = true) =>
      new deck.ScatterplotLayer({
        id,
        data,
        getPosition: (p) => p.pos,
        getFillColor: color,
        getRadius: radius,
        radiusUnits: 'pixels',
        billboard: true,
        stroked: ring,
        getLineColor: [255, 255, 255, 255],
        getLineWidth: 1.5,
        lineWidthUnits: 'pixels'
      });
    if (S.mode !== 'plan') {
      const mask = (S.on.river ? HZ.river : 0) | (S.on.coast ? HZ.coast : 0) | (S.on.fire ? HZ.fire : 0);
      if (S.on.heat) out.push(dots('e3-heat-dots', D.people.filter((p) => !(p.hz & mask)), withAlpha(C.heat, 235), HEAT_DOT_PX, false));
      const hit = D.people.filter((p) => p.hz & mask);
      out.push(dots(`e3-dots-${mask}`, hit, (p) => PERSON[shownHazard(p.hz, S.on)], DOT_PX));
    } else if (S.change) {
      const hue = (hz) => (hz & 1 ? C.river : hz & 2 ? C.coastLine : hz & 4 ? C.fire : C.ghost);
      out.push(new deck.ArcLayer({
        id: 'e3-moves',
        data: D.movers,
        getSourcePosition: (m) => m.from,
        getTargetPosition: (m) => m.to,
        getSourceColor: (m) => withAlpha(hue(m.hz), 105),
        getTargetColor: withAlpha(C.plan, 135),
        getWidth: 0.8,
        widthUnits: 'pixels',
        getHeight: 0.08
      }));
      out.push(new deck.ScatterplotLayer({
        id: 'e3-origins',
        data: D.movers,
        getPosition: (m) => m.from,
        filled: false,
        stroked: true,
        getLineColor: (m) => withAlpha(hue(m.hz), 255),
        getLineWidth: 1.5,
        lineWidthUnits: 'pixels',
        getRadius: 3.6,
        radiusUnits: 'pixels',
        billboard: true
      }));
      out.push(new deck.ScatterplotLayer({
        id: 'e3-arrivals',
        data: D.movers,
        getPosition: (m) => m.to,
        getFillColor: C.plan,
        getRadius: DOT_PX,
        radiusUnits: 'pixels',
        billboard: true,
        stroked: true,
        getLineColor: [255, 255, 255, 255],
        getLineWidth: 1.3,
        lineWidthUnits: 'pixels'
      }));
    }
    if (S.network) {
      const w = (e) => 3 + 12 * Math.sqrt(e.rel);
      const path = (id, data, getPath, color, width, min) =>
        new deck.PathLayer({ id, data, getPath, getColor: color, getWidth: width, widthUnits: 'meters', widthMinPixels: min, capRounded: true, jointRounded: true, parameters: FLAT });
      out.push(path('e3-net', D.edges, (e) => e.path, withAlpha(mix(C.net, C.ink, 0.1), 215), w, 1));
      out.push(path('e3-cross-casing', D.crossings, (x) => x.path, [255, 255, 255, 255], 44, 9));
      out.push(path('e3-cross', D.crossings, (x) => x.path, C.net, 28, 5.5));
      out.push(new deck.ScatterplotLayer({
        id: 'e3-cross-anchor',
        data: D.crossings.filter((x) => x.props.anchor),
        getPosition: (x) => [x.props.anchor[0], x.props.anchor[1], 2],
        getFillColor: [255, 255, 255],
        getRadius: 9,
        radiusUnits: 'pixels',
        stroked: true,
        getLineColor: C.net,
        getLineWidth: 4,
        lineWidthUnits: 'pixels',
        billboard: true,
        parameters: { depthCompare: 'always' }
      }));
    }
    return out;
  },

  legend(D, S) {
    const rows = [];
    const per = `1 dot = ${PEOPLE_PER_DOT} residents`;
    let first = true;
    const dot = (color, extra) => {
      const note = first ? per : '';
      first = false;
      return [extra, note].filter(Boolean).join(' · ');
    };
    if (S.mode !== 'plan') {
      if (S.on.river) rows.push({ sw: { kind: 'steps', colors: RIVER_BY_DEPTH.map((c) => css(c)), edge: null, ticks: DEPTH_BREAKS_M.map((m) => `${m} m`) }, ...hazardWords(D, S, 'river', dot(C.river, 'buildings by water depth')) });
      if (S.on.coast) rows.push({ sw: { kind: 'dot', color: css(PERSON.coast) }, ...hazardWords(D, S, 'coast', dot(C.coastLine, 'zone without depth')) });
      if (S.on.fire) rows.push({ sw: { kind: 'dot', color: css(PERSON.fire) }, ...hazardWords(D, S, 'fire', dot(C.fire, '')) });
      if (S.on.heat) rows.push({ sw: { kind: 'dot', color: css(C.heat), r: 4, lw: 0.01, ring: css(C.heat), count: 5 }, ...hazardWords(D, S, 'heat') });
    } else if (S.change) {
      const p = planWords(D);
      rows.push({ sw: { kind: 'dot', color: null, ring: css(C.river), r: 6, lw: 2.2 }, label: 'Lived here', note: 'in a zone today' });
      rows.push({ sw: { kind: 'dot', color: css(C.plan) }, label: 'Live here with the plan', note: `${p.moves} · ${per}` });
      rows.push({ sw: { kind: 'fill', color: null, edge: css(C.plan), lw: 1.5 }, label: 'Freed land', note: p.freed });
    } else {
      // the planned city under the worst cases: the zones are washes, nobody lives in them
      if (S.on.river) rows.push({ sw: { kind: 'fill', color: css(C.river, 0.13), edge: css(C.river), lw: 1.5 }, ...hazardWords(D, S, 'river') });
      if (S.on.coast) rows.push({ sw: { kind: 'fill', color: css(C.coastLine, 0.13), edge: css(C.coastLine), lw: 1.5 }, ...hazardWords(D, S, 'coast', 'zone without depth') });
      if (S.on.fire) rows.push({ sw: { kind: 'fill', color: css(C.fire, 0.13), edge: css(C.fire), lw: 1.5 }, ...hazardWords(D, S, 'fire') });
      if (S.on.heat) rows.push({ sw: { kind: 'fill', color: null, edge: css(C.heat), lw: 1.5 }, ...hazardWords(D, S, 'heat') });
    }
    if (S.network) {
      rows.push({ sw: { kind: 'line', color: css(mix(C.net, C.ink, 0.1)), width: 3 }, label: 'Living network', note: 'width follows the share of trips' });
      rows.push({ sw: { kind: 'line', color: css(C.net), casing: '#ffffff', width: 11 }, label: 'Crossing through a zone', note: networkWords(D).crossings });
    }
    return rows;
  }
};
