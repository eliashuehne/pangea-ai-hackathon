// Writes the geometry of the look E1 as files that any renderer can load: rasters with coordinates
// (PNG), lines and points (GeoJSON) and one manifest with the rules. The files are the same geometry the
// twin draws, taken from what e1/hazards.js prepared.
//
// Run: python3 twin/study/layers/serve.py 8822, then open /twin/?look=day&e1export=1 once. The page posts
// the files to the server, which writes them into twin/e1/. Format and rules: twin/e1/README.md.

import { PALETTE } from '../../core/style.js';
import { SOURCES } from '../../core/sources.js';
import { CODE, GOLDEN, SPACINGS_M } from './code.js';
import { contour, chain, OUTLINE_LEVEL } from './zones.js';

// heat and wildfire at golden hour: hues as by day, a dark casing under lines (wider on each side) and dots (larger radius)
const GOLDEN_CASING = { casing: { color: GOLDEN.casing, opacity: GOLDEN.alpha, line_extra_px_each_side: GOLDEN.line_extra_px, dot_extra_radius_px: GOLDEN.dot_extra_px } };

// Hazards of other cities (landslide, liquefaction): hues and forms for every renderer. Written as data, because the
// deck.gl twin of Valencia does not draw them. Validated with the palette checker of the dataviz skill.
const HAZARD_LOOKS = {
  "note": "Hues and forms of the hazards for every city and renderer. A city shows the hazards its data carry. Light: all eight hues pass the palette validator together (CVD 8.1, normal vision 16, tritan 8.0). Dark: landslide and wildfire stay 7.1 (protan) and 13.9 (normal) apart, so their forms carry them.",
  "landslide": {
    "subject": "landslide zone",
    "form": "dashes",
    "depth": false,
    "light": {
      "hue": "#883300",
      "tint_opacity": 0.16,
      "edge_px": 3,
      "dash": {
        "opacity": 0.9,
        "width_px": 2.4,
        "length_px": 7,
        "row_px": 12
      }
    },
    "dark": {
      "hue": "#995533",
      "tint_opacity": 0.18,
      "edge_px": 3,
      "dash": {
        "opacity": 0.95,
        "width_px": 2.4,
        "length_px": 7,
        "row_px": 12
      }
    },
    "rule": "Inside the zone where mask >= 0.4: a faint tint, rows of short horizontal dashes (rows shifted by half a period) and an edge, all in the landslide hue. A zone without depth."
  },
  "liquefaction": {
    "subject": "liquefaction zone",
    "form": "cross-hatch",
    "depth": false,
    "light": {
      "hue": "#dd77aa",
      "tint_opacity": 0.16,
      "edge_px": 3,
      "cross": {
        "opacity": 0.85,
        "width_px": 1.6,
        "spacing_px": 15
      }
    },
    "dark": {
      "hue": "#aa5599",
      "tint_opacity": 0.18,
      "edge_px": 3,
      "cross": {
        "opacity": 0.9,
        "width_px": 1.6,
        "spacing_px": 15
      }
    },
    "rule": "Inside the zone where mask >= 0.4: a faint tint, a cross-hatch at 45 and 135 degrees and an edge, all in the liquefaction hue. A zone without depth."
  }
};

const STAGES = [null, { id: 'rp10', label: '1 in 10 years' }, { id: 'rp100', label: '1 in 100 years' }, { id: 'rp500', label: '1 in 500 years' }];
const r6 = (v) => Math.round(v * 1e6) / 1e6;
const pt = (p) => [r6(p[0]), r6(p[1])];

async function post(name, body, type) {
  const res = await fetch(`/__e1?name=${encodeURIComponent(name)}`, { method: 'POST', headers: { 'Content-Type': type }, body });
  if (!res.ok) throw new Error(`${res.status} ${name}`);
}
const postJson = (name, obj) => post(name, JSON.stringify(obj), 'application/json');
const canvasBlob = (cv) => new Promise((resolve) => cv.toBlob(resolve, 'image/png'));

/** A cell field as an 8-bit grey PNG, one pixel per cell, north up. value = pixel * scale. */
async function fieldPng(name, g, field, scale) {
  const cv = document.createElement('canvas');
  cv.width = g.width;
  cv.height = g.height;
  const c2 = cv.getContext('2d');
  const img = c2.createImageData(g.width, g.height);
  for (let i = 0; i < field.length; i++) {
    const v = Math.max(0, Math.min(255, Math.round((field[i] > 0 ? field[i] : 0) / scale)));
    img.data[i * 4] = v;
    img.data[i * 4 + 1] = v;
    img.data[i * 4 + 2] = v;
    img.data[i * 4 + 3] = 255;
  }
  c2.putImageData(img, 0, 0);
  await post(name, await canvasBlob(cv), 'image/png');
  return { file: name, width: g.width, height: g.height, bounds: boundsOf(g), value_per_unit: scale };
}
const boundsOf = (g) => ({ west: r6(g.west), south: r6(g.north - g.height * g.dy), east: r6(g.west + g.width * g.dx), north: r6(g.north) });

const lines = (paths, properties = {}) => ({ type: 'FeatureCollection', features: [{ type: 'Feature', properties, geometry: { type: 'MultiLineString', coordinates: paths.map((p) => p.map(pt)) } }] });
const points = (pts, properties = {}) => ({ type: 'FeatureCollection', features: [{ type: 'Feature', properties, geometry: { type: 'MultiPoint', coordinates: pts.map(pt) } }] });

export async function run(mod, ctx) {
  const E = mod.e1;
  const g50 = mod.g50;
  const g100 = mod.g100;
  const say = (m) => fetch('/__log?msg=' + encodeURIComponent(m)).catch(() => {});
  const layers = [];

  // ---- river flood: per stage a mask, a depth field, a painted fill, the edge and the depth lines
  let depthMax = 0;
  for (let st = 1; st <= 3; st++) for (const v of E.river[st].depth) if (v > depthMax) depthMax = v;
  const depthScale = Math.ceil((depthMax / 255) * 1000) / 1000;
  for (let st = 1; st <= 3; st++) {
    const R = E.river[st];
    const id = `river-${STAGES[st].id}`;
    const mask = await fieldPng(`${id}-mask.png`, g50, R.mask, 1 / 255);
    const depth = await fieldPng(`${id}-depth.png`, g50, R.depth, depthScale);
    await post(`${id}-steps.png`, await canvasBlob(R.art.image), 'image/png');
    await postJson(`${id}-edge.geojson`, lines(R.edge, { layer: id, what: 'edge of the flood' }));
    const depthLines = [];
    for (const b of CODE.river.breaks_m) {
      const name = `${id}-depth-${b}m.geojson`;
      await postJson(name, lines(chain(contour(R.depth, g50, b)), { layer: id, what: 'depth line', depth_m: b }));
      depthLines.push({ file: name, depth_m: b });
    }
    layers.push({
      id,
      subject: 'river flood',
      scenario: STAGES[st].label,
      form: 'steps',
      mask,
      depth: { ...depth, unit: 'm' },
      painted: { file: `${id}-steps.png`, width: R.art.image.width, height: R.art.image.height, bounds: R.art.bounds && { west: R.art.bounds[0], south: R.art.bounds[1], east: R.art.bounds[2], north: R.art.bounds[3] }, opacity: CODE.river.fill },
      edge: { file: `${id}-edge.geojson`, color: PALETTE.river, width_px: CODE.river.edge_px },
      depth_lines: { files: depthLines, ...CODE.river.depthLine },
      classes: { limits_m: CODE.river.breaks_m, colors: CODE.river.steps, opacity: CODE.river.fill },
      rule: `Inside the flood where mask >= ${OUTLINE_LEVEL} (mask is 0 to 1 = pixel / 255, sampled with linear filtering). The colour is the class of the depth field: under ${CODE.river.breaks_m[0]} m, ${CODE.river.breaks_m[0]} to ${CODE.river.breaks_m[1]} m, over ${CODE.river.breaks_m[1]} m. The depth is shown as a colour, not as a height. The stages cross-fade.`
    });
  }

  // ---- coastal flood: a zone without depth
  const coastMask = await fieldPng('coast-mask.png', g50, E.coast.mask, 1 / 255);
  const rank = new Float32Array(E.coast.rank.length);
  for (let i = 0; i < rank.length; i++) rank[i] = E.coast.rank[i] === E.coast.rank[i] ? E.coast.rank[i] : 0;
  const coastRank = await fieldPng('coast-reveal.png', g50, rank, 1 / 255);
  const ranked = (segs) => ({ type: 'FeatureCollection', features: [{ type: 'Feature', properties: { reveal: segs.map((s) => Math.round(s.rank * 1000) / 1000) }, geometry: { type: 'MultiLineString', coordinates: segs.map((s) => s.path.map(pt)) } }] });
  await postJson('coast-edge.geojson', ranked(E.coast.edge));
  const hatches = [];
  for (let i = 0; i < SPACINGS_M.length; i++) {
    const name = `coast-hatch-${SPACINGS_M[i]}m.geojson`;
    await postJson(name, ranked(E.coast.hatch[i]));
    hatches.push({ file: name, spacing_m: SPACINGS_M[i] });
  }
  layers.push({
    id: 'coast',
    subject: 'coastal flood',
    scenario: '1 in 1000 years on the sea level of 2100',
    form: 'hatch',
    mask: coastMask,
    reveal: coastRank,
    tint: { color: PALETTE.coast, opacity: CODE.coast.fill },
    hatch: { files: hatches, color: CODE.coast.line, opacity: CODE.coast.hatch.alpha, width_px: CODE.coast.hatch.px, angle_deg: 45 },
    edge: { file: 'coast-edge.geojson', color: CODE.coast.line, width_px: CODE.coast.edge_px },
    rule: `Inside the zone where mask >= ${OUTLINE_LEVEL}. The data give a zone and no water depth, so the zone is a faint tint with a hatch and never a water surface. Hatch sets are nested; use the set whose spacing is 8 to 16 pixels on screen. Each line of the edge and of the hatch has a value "reveal" from 0 (at the sea) to 1; to play the worst case, show the lines whose value is below the playback position. coast-reveal.png holds the same order per cell.`
  });

  // ---- wildfire zone
  const fireMask = await fieldPng('fire-mask.png', g100, E.fire.mask, 1 / 255);
  await postJson('fire-edge.geojson', lines(E.fire.edge, { layer: 'fire', what: 'edge of the zone' }));
  const stipples = [];
  for (let i = 0; i < SPACINGS_M.length; i++) {
    const name = `fire-stipple-${SPACINGS_M[i]}m.geojson`;
    await postJson(name, points(E.fire.dots[i], { layer: 'fire', spacing_m: SPACINGS_M[i] }));
    stipples.push({ file: name, spacing_m: SPACINGS_M[i] });
  }
  layers.push({
    id: 'fire',
    subject: 'wildfire zone',
    scenario: 'wildland-urban interface or burned since 2017',
    form: 'stipple',
    mask: fireMask,
    tint: { color: PALETTE.fire, opacity: CODE.fire.fill },
    stipple: { files: stipples, color: PALETTE.fire, opacity: CODE.fire.dot.alpha, radius_px: CODE.fire.dot.px },
    edge: { file: 'fire-edge.geojson', color: PALETTE.fire, width_px: CODE.fire.edge_px },
    golden: GOLDEN_CASING,
    rule: `Inside the zone where mask >= ${OUTLINE_LEVEL}: a faint tint, a stipple of dots on a staggered lattice and an edge. No flicker. Use the stipple set whose spacing is 8 to 16 pixels on screen. At golden hour the edge and the dots get a dark casing (golden).`
  });

  // ---- heat: the whole city
  layers.push({
    id: 'heat',
    subject: 'extreme heat',
    scenario: 'city-wide, 2041 to 2060',
    form: 'outline',
    outline: { file: `../../${SOURCES.boundary.path}`, color: PALETTE.heat, width_px: CODE.heat.edge_px },
    tint: { color: PALETTE.heat, opacity: CODE.heat.fill },
    golden: GOLDEN_CASING,
    rule: 'The heat layer has cells of about 28 km, so heat is a state of the whole city: an outline around the city boundary with a faint tint inside. No pulsing. At golden hour the outline gets a dark casing (golden).'
  });

  // ---- the plan
  if (E.freed) {
    const freedMask = await fieldPng('freed-mask.png', g100, E.freed.mask, 1 / 255);
    await postJson('freed-edge.geojson', lines(E.freed.edge, { layer: 'freed', what: 'edge of the freed land' }));
    layers.push({
      id: 'freed',
      subject: 'plan: freed land',
      form: 'area and edge',
      mask: freedMask,
      fill: { color: CODE.plan.freed, opacity: CODE.plan.freedFill },
      edge: { file: 'freed-edge.geojson', color: PALETTE.plan, opacity: CODE.plan.edge.alpha, width_px: CODE.plan.edge.px },
      source: `../../${SOURCES.freedLand.path}`,
      rule: `Every 100 m cell the plan clears, as one flat area where mask >= ${OUTLINE_LEVEL}, with an edge. It lies below the worst cases. No planting in E1.`
    });
  }
  layers.push({
    id: 'removed-buildings',
    subject: 'plan: buildings removed from the zones',
    form: 'footprint outline',
    outline: { color: CODE.plan.ghost.color, opacity: CODE.plan.ghost.alpha, width_px: CODE.plan.ghost.px },
    source: `../../${SOURCES.buildings.path} and ../../${SOURCES.grid100.path}`,
    rule: 'A building is removed when the 100 m cell of its centroid has a share above 0 in flood_river:in_zone, flood_coast, wildfire:in_zone, liquefaction:in_zone or landslide:in_zone. In the plan it is drawn as the outline of its footprint on the ground.'
  });
  layers.push({
    id: 'receiving-buildings',
    subject: 'plan: buildings that take residents in',
    form: 'green roof',
    roof: { colors: CODE.plan.roof },
    source: `../../${SOURCES.districts.path}`,
    rule: 'Residents moving in per cell = residents_moved_in of the district / its cells. A building outside every zone whose cell takes residents in gets a roof between the two colours, mixed by sqrt(value / largest value). The roofs give up four fifths of their colour while the network or a city system is shown.'
  });
  layers.push({
    id: 'moves',
    subject: 'plan: residents who move',
    form: 'arc',
    source: `../../${SOURCES.moves.path}`,
    rule: 'Only the largest moves between different places that together carry half of the moving residents, as arcs. Width follows the square root of the residents. No dots for people.'
  });

  // ---- network and city systems: existing files, drawn by rule
  layers.push({
    id: 'network',
    subject: 'living network',
    form: 'line with casing',
    line: { color: PALETTE.network, width_m: '4 to 34 by the square root of flow / largest flow' },
    casing: CODE.network.casing,
    crossing: { color: CODE.network.crossing, casing_extra_m: CODE.network.crossingCasing_m, lift_m: 6 },
    source: `../../${SOURCES.networkEdges.path}, ../../${SOURCES.networkCrossings.path}, ../../network/growth/`,
    rule: 'A line in the network hue with a white casing and no glow. A crossing is darker and wider, with a casing, and is drawn 6 m above the deepest water on its route (property depth_max_m). The grown network uses the same colours.'
  });
  layers.push({
    id: 'systems',
    subject: 'city systems',
    form: 'by system',
    colors: { power: PALETTE.energy, shade: PALETTE.shade, shelters: PALETTE.shelters, transit: PALETTE.transit, heat_spot: PALETTE.heat },
    source: `../../${SOURCES.systemSites.path}`,
    rule: 'The systems add no hue. Power is a neutral slate: solar on a roof is a panel field with the usable share of the footprint (registry valencia.energy.rooftop.usable_share), scaled around the centre of the roof. Shade and shelters are the plan green, a heat spot is the heat hue, transit is the network hue.'
  });

  await postJson('manifest.json', {
    name: 'E1 "Area and edge": geometry of the layer language as data',
    format: 'e1-layers/1',
    city: 'Valencia',
    crs: 'EPSG:4326 (longitude, latitude). A raster covers its bounds with one pixel per cell, north up.',
    made_by: 'twin/src/layers/e1/export.js from what twin/src/layers/e1/hazards.js draws',
    sources: { grid50: SOURCES.grid50, grid100: SOURCES.grid100, gridReturnPeriods: SOURCES.gridReturnPeriods },
    hues: { river: PALETTE.river, coast: PALETTE.coast, fire: PALETTE.fire, heat: PALETTE.heat, plan: PALETTE.plan, network: PALETTE.network },
    outline_level: OUTLINE_LEVEL,
    spacings_m: SPACINGS_M,
    hazard_looks: HAZARD_LOOKS,
    layers
  });
  await say('E1 EXPORT DONE');
  console.info('[twin] e1 export done');
}
