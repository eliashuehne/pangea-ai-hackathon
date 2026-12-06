/* global deck */
// Study page for the layer language: three looks (E1, E2, E3) of the hazards, the plan and the network,
// each on a light stand-in ground and on the PNOA orthophoto, at the standpoints of the flight scenes.
//
//   ?look=E1&scene=river&base=light        one picture on screen
//   ?shoot=E1,E2,E3                        renders every picture of those looks and posts it to /__shot
//   ?shoot=E1&scenes=river,all&bases=light renders a part
//
// Every picture is 1920 x 1080, rendered at twice that size and scaled down. The legend holds one line
// per layer; its numbers come from data/numbers.json.

import { createIO } from '../../src/core/io.js';
import { loadData, metresPerPixel } from './data.js';
import { groundLayers, buildingLayers, makeLighting, PNOA_CREDIT, css, C } from './common.js';
import E1 from './e1.js';
import E2 from './e2.js';
import E3 from './e3.js';

const LOOKS = { E1, E2, E3 };
const W = 1920;
const H = 1080;
const P = new URLSearchParams(location.search);

// Scene = standpoint of a flight scene (twin/tour/tour.json, end state) plus what is switched on.
const SCENES = {
  riverbed: { tour: 'riverbed', mode: 'today', on: ['river'] },
  river: { tour: 'river', mode: 'today', on: ['river'] },
  coast: { tour: 'coast', mode: 'today', on: ['coast'] },
  fire: { tour: 'fire', mode: 'today', on: ['fire'] },
  all: { tour: 'all', mode: 'today', on: ['river', 'coast', 'fire', 'heat'] },
  plan: { tour: 'plan', mode: 'plan', on: [] },
  crossings: { tour: 'crossings', mode: 'plan', on: ['river'], network: true },
  finale: { tour: 'all', mode: 'plan', on: ['river', 'coast', 'fire', 'heat'] },
  // city systems, one system per scene (drawn by E1 only)
  power: { tour: 'power', mode: 'plan', on: [], systems: 'power' },
  shade: { tour: 'shade', mode: 'plan', on: [], systems: 'shade' },
  shelters: { tour: 'shelters', mode: 'plan', on: [], systems: 'shelters' }
};
const SHOTS = [
  ['riverbed', 'light'], ['river', 'light'], ['coast', 'light'], ['fire', 'light'], ['all', 'light'], ['plan', 'light'], ['crossings', 'light'],
  ['river', 'aerial'], ['all', 'aerial']
];
const BASE_NAME = { light: 'light ground', aerial: 'aerial photo' };

const log = (msg) => {
  console.log('[study]', msg);
  fetch('/__log?msg=' + encodeURIComponent(msg)).catch(() => {});
};
window.addEventListener('error', (e) => log(`ERROR ${e.message} ${e.filename}:${e.lineno}`));
window.addEventListener('unhandledrejection', (e) => log(`REJECTION ${e.reason && (e.reason.stack || e.reason.message || e.reason)}`));

const frames = (n) => new Promise((resolve) => {
  const step = () => (n-- > 0 ? requestAnimationFrame(step) : resolve());
  step();
});

let grabbed = null;
const deckgl = new deck.Deck({
  parent: document.getElementById('map'),
  width: W,
  height: H,
  views: new deck.MapView({ repeat: false }),
  viewState: { longitude: -0.3745, latitude: 39.468, zoom: 12.3, pitch: 52, bearing: -16, maxPitch: 85 },
  controller: false,
  useDevicePixels: 2,
  effects: [makeLighting()],
  layers: [],
  onAfterRender: () => {
    if (!grabbed) return;
    const done = grabbed;
    grabbed = null;
    const out = document.createElement('canvas');
    out.width = W;
    out.height = H;
    const c = out.getContext('2d');
    c.fillStyle = css(C.paper);
    c.fillRect(0, 0, W, H);
    c.imageSmoothingEnabled = true;
    c.imageSmoothingQuality = 'high';
    c.drawImage(document.querySelector('#map canvas'), 0, 0, W, H);
    done(out);
  },
  onError: (error, layer) => log(`DECK ERROR ${layer ? layer.id : ''} ${error && (error.stack || error.message)}`)
});
window.deckgl = deckgl;

const D = await loadData(createIO(), log);
D.buildingsSafe = D.buildings.filter((b) => !b.hz);
D.buildingsZoned = D.buildings.filter((b) => b.hz);
window.D = D;

function sceneState(id, base) {
  const def = SCENES[id];
  const t = D.scenes[def.tour];
  const view = { ...t.view, ...(t.end || {}) };
  const on = Object.fromEntries(def.on.map((k) => [k, true]));
  // zoom step for painted patterns: hatches and stipples keep about the same size on screen
  const mpp = metresPerPixel(view.zoom);
  // change: the scene shows the step from today to the plan (moves, buildings that take residents in)
  return { id, base, view, mode: def.mode, on, network: !!def.network, systems: def.systems || null, change: id === 'plan', mpp };
}

// ------------------------------------------------------------------ legend, drawn onto the picture
function swatch(c, s, x, y, w, h) {
  const r = 5;
  const box = (fill, edge, lw = 2) => {
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    if (fill) {
      c.fillStyle = fill;
      c.fill();
    }
    if (edge) {
      c.lineWidth = lw;
      c.strokeStyle = edge;
      c.stroke();
    }
  };
  c.save();
  if (s.kind === 'steps') {
    const n = s.colors.length;
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    c.clip();
    s.colors.forEach((col, i) => {
      c.fillStyle = col;
      c.fillRect(x + (w * i) / n, y, w / n + 1, h);
    });
    c.restore();
    c.save();
    box(null, s.edge);
  } else if (s.kind === 'hatch' || s.kind === 'dots' || s.kind === 'waves') {
    box(s.bg || 'rgba(255,255,255,0.6)', null);
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    c.clip();
    c.strokeStyle = s.color;
    c.fillStyle = s.color;
    c.lineWidth = 2.4;
    if (s.kind === 'hatch') {
      for (let k = -h; k < w + h; k += 9) {
        c.beginPath();
        c.moveTo(x + k, y + h);
        c.lineTo(x + k + h, y);
        c.stroke();
      }
    } else if (s.kind === 'dots') {
      for (let j = 0; j < 4; j++) for (let i = 0; i < 10; i++) {
        c.beginPath();
        c.arc(x + 5 + i * 9 + (j % 2) * 4.5, y + 4 + j * 7.5, 2.2, 0, Math.PI * 2);
        c.fill();
      }
    } else {
      c.lineWidth = 1.8;
      for (let j = 0; j < 3; j++) {
        c.beginPath();
        for (let i = 0; i <= w; i += 4) c.lineTo(x + i, y + 7 + j * 8 + Math.sin(i / 5 + j) * 2.2);
        c.stroke();
      }
    }
    c.restore();
    c.save();
    box(null, s.edge);
  } else if (s.kind === 'rows') {
    box(s.bg || 'rgba(255,255,255,0.6)', null);
    c.beginPath();
    c.roundRect(x, y, w, h, r);
    c.clip();
    c.strokeStyle = s.color;
    c.lineWidth = 2.4;
    for (let k = 4; k < h; k += 7) {
      c.beginPath();
      c.moveTo(x, y + k);
      c.lineTo(x + w, y + k);
      c.stroke();
    }
    c.restore();
    c.save();
    box(null, s.edge);
  } else if (s.kind === 'square') {
    const n = s.items.length;
    s.items.forEach((it, i) => {
      const cx = x + 14 + i * ((w - 28) / Math.max(1, n - 1));
      c.beginPath();
      c.roundRect(cx - 10, y + h / 2 - 10, 20, 20, 3);
      c.fillStyle = it.fill;
      c.fill();
      c.lineWidth = 3;
      c.strokeStyle = it.stroke;
      c.stroke();
    });
  } else if (s.kind === 'grad') {
    const grad = c.createLinearGradient(x, 0, x + w, 0);
    s.colors.forEach((col, i) => grad.addColorStop(i / (s.colors.length - 1), col));
    box(grad, s.edge);
  } else if (s.kind === 'fill') {
    box(s.color, s.edge, s.lw || 2);
  } else if (s.kind === 'line') {
    c.lineCap = 'round';
    if (s.casing) {
      c.strokeStyle = s.casing;
      c.lineWidth = (s.width || 6) + 5;
      c.beginPath();
      c.moveTo(x + 4, y + h / 2);
      c.lineTo(x + w - 4, y + h / 2);
      c.stroke();
    }
    const grad = s.to ? c.createLinearGradient(x, 0, x + w, 0) : null;
    if (grad) {
      grad.addColorStop(0, s.color);
      grad.addColorStop(1, s.to);
    }
    c.strokeStyle = grad || s.color;
    c.lineWidth = s.width || 6;
    if (s.dash) c.setLineDash(s.dash);
    c.beginPath();
    if (s.arc) {
      c.moveTo(x + 4, y + h - 3);
      c.quadraticCurveTo(x + w / 2, y - h * 0.7, x + w - 4, y + h - 3);
    } else {
      c.moveTo(x + 4, y + h / 2);
      c.lineTo(x + w - 4, y + h / 2);
    }
    c.stroke();
  } else if (s.kind === 'dot') {
    const n = s.count || 3;
    for (let i = 0; i < n; i++) {
      c.beginPath();
      c.arc(x + 11 + i * ((w - 22) / Math.max(1, n - 1)), y + h / 2, s.r || 7, 0, Math.PI * 2);
      if (s.color) {
        c.fillStyle = s.color;
        c.fill();
      }
      c.lineWidth = s.lw || 2;
      c.strokeStyle = s.ring || '#ffffff';
      c.stroke();
    }
  } else if (s.kind === 'box') {
    // a small block seen from above: roof and one shaded side
    c.fillStyle = s.side || s.color;
    c.beginPath();
    c.roundRect(x + w / 2 - 15, y + 3, 30, h - 3, 3);
    c.fill();
    c.fillStyle = s.color;
    c.beginPath();
    c.roundRect(x + w / 2 - 15, y, 30, h - 9, 3);
    c.fill();
    if (s.edge) {
      c.strokeStyle = s.edge;
      c.lineWidth = 1.5;
      c.stroke();
    }
  }
  c.restore();
}

function drawLegend(c, rows, tag, credit) {
  const font = (weight, size) => `${weight} ${size}px -apple-system, "SF Pro Text", "Helvetica Neue", Arial, sans-serif`;
  // tag, top left
  c.font = font(700, 26);
  const t1 = tag[0];
  const w1 = c.measureText(t1).width;
  c.font = font(500, 26);
  const t2 = tag[1];
  const w2 = c.measureText(t2).width;
  c.fillStyle = 'rgba(255,255,255,0.92)';
  c.beginPath();
  c.roundRect(32, 30, w1 + w2 + 54, 52, 26);
  c.fill();
  c.fillStyle = css(C.ink);
  c.textBaseline = 'middle';
  c.font = font(700, 26);
  c.fillText(t1, 52, 57);
  c.fillStyle = '#56616e';
  c.font = font(500, 26);
  c.fillText(t2, 52 + w1 + 14, 57);

  if (rows.length) {
    const rowH = 48;
    const sw = 102;
    const shH = 26;
    const pad = 22;
    let width = 0;
    for (const r of rows) {
      c.font = font(650, 25);
      let w = c.measureText(r.label).width;
      if (r.note) {
        c.font = font(400, 25);
        w += 14 + c.measureText(r.note).width;
      }
      r.w = w;
      width = Math.max(width, w);
    }
    const boxW = pad * 2 + sw + 18 + width;
    const boxH = pad * 2 + rows.length * rowH - (rowH - shH) + 0;
    const x0 = 32;
    const y0 = H - 32 - boxH;
    c.fillStyle = 'rgba(255,255,255,0.93)';
    c.beginPath();
    c.roundRect(x0, y0, boxW, boxH, 18);
    c.fill();
    rows.forEach((r, i) => {
      const y = y0 + pad + i * rowH;
      swatch(c, r.sw, x0 + pad, y, sw, shH);
      if (r.sw.ticks) {
        // class limits written into the steps
        c.font = font(600, 14);
        c.textAlign = 'center';
        c.fillStyle = '#ffffff';
        r.sw.ticks.forEach((tick, k) => {
          const tx = x0 + pad + (sw * (k + 1)) / r.sw.colors.length;
          c.fillStyle = css(C.ink);
          c.fillText(tick, tx, y + shH + 11);
        });
        c.textAlign = 'left';
      }
      c.fillStyle = css(C.ink);
      c.font = font(650, 25);
      c.fillText(r.label, x0 + pad + sw + 18, y + shH / 2 + 1);
      if (r.note) {
        const lw = c.measureText(r.label).width;
        c.font = font(400, 25);
        c.fillStyle = '#56616e';
        c.fillText(r.note, x0 + pad + sw + 18 + lw + 14, y + shH / 2 + 1);
      }
    });
  }
  if (credit) {
    c.font = font(400, 17);
    const w = c.measureText(credit).width;
    c.fillStyle = 'rgba(255,255,255,0.85)';
    c.beginPath();
    c.roundRect(W - w - 44, H - 52, w + 24, 30, 8);
    c.fill();
    c.fillStyle = '#3d4753';
    c.fillText(credit, W - w - 32, H - 36);
  }
}

// ------------------------------------------------------------------ one picture
async function render(lookId, sceneId, base) {
  const look = LOOKS[lookId];
  const S = sceneState(sceneId, base);
  let tiles = Promise.resolve();
  if (base === 'aerial') {
    tiles = new Promise((resolve) => {
      S.onTiles = resolve;
      setTimeout(resolve, 150000);
    });
  }
  const layers = [
    ...groundLayers(D, S),
    ...look.under(D, S),
    ...buildingLayers(D, S, look),
    ...look.over(D, S)
  ].filter(Boolean);
  deckgl.setProps({ viewState: { ...S.view, maxPitch: 85 }, layers });
  await frames(4);
  await tiles;
  await frames(6);
  const out = await new Promise((resolve) => {
    grabbed = resolve;
    deckgl.redraw('shot');
  });
  const c = out.getContext('2d');
  drawLegend(c, look.legend(D, S), [lookId, `${look.name} · ${sceneId} · ${BASE_NAME[base]}`], base === 'aerial' ? PNOA_CREDIT : null);
  return out;
}

// ------------------------------------------------------------------ contact sheets (captions in German, for Johannes)
const TITLE_DE = { E1: 'Fläche und Kante', E2: 'Material', E3: 'Nur das Betroffene' };
const CAPTION_DE = {
  E1: 'Die Form sagt, was die Daten enthalten: Stufen = Wassertiefe, Schraffur = Zone ohne Tiefe, Punktraster = Brandzone. Aufwand gering.',
  E2: 'Wasser, verbranntes Land, Hitzeschleier und Bepflanzung sehen aus wie das, was sie sind. Aufwand mittel bis hoch.',
  E3: 'Die Welt bleibt neutral. Sichtbar sind nur betroffene Gebäude und Menschen, ein Punkt je 100 Einwohner. Aufwand gering bis mittel.'
};
const thumbs = new Map();
function keepThumb(key, canvas) {
  const t = document.createElement('canvas');
  t.width = 640;
  t.height = 360;
  const c = t.getContext('2d');
  c.imageSmoothingQuality = 'high';
  c.drawImage(canvas, 0, 0, 640, 360);
  thumbs.set(key, t);
}
function wrap(c, text, width) {
  const out = [];
  let line = '';
  for (const word of text.split(' ')) {
    const next = line ? `${line} ${word}` : word;
    if (c.measureText(next).width > width && line) {
      out.push(line);
      line = word;
    } else line = next;
  }
  if (line) out.push(line);
  return out;
}
function contactSheet(rows) {
  const cols = ['E1', 'E2', 'E3'];
  const tw = 640;
  const th = 360;
  const gap = 20;
  const left = 28;
  const headH = 168;
  const labelH = 40;
  const sheet = document.createElement('canvas');
  sheet.width = left * 2 + cols.length * tw + (cols.length - 1) * gap;
  sheet.height = headH + rows.length * (th + labelH) + 56;
  const c = sheet.getContext('2d');
  const font = (weight, size) => `${weight} ${size}px -apple-system, "SF Pro Text", "Helvetica Neue", Arial, sans-serif`;
  c.fillStyle = '#ffffff';
  c.fillRect(0, 0, sheet.width, sheet.height);
  c.textBaseline = 'alphabetic';
  cols.forEach((id, i) => {
    const x = left + i * (tw + gap);
    c.fillStyle = '#1c2530';
    c.font = font(700, 32);
    c.fillText(`${id}  ${TITLE_DE[id]}`, x, 52);
    c.font = font(400, 21);
    c.fillStyle = '#4d5866';
    wrap(c, CAPTION_DE[id], tw - 8).slice(0, 3).forEach((line, k) => c.fillText(line, x, 86 + k * 27));
  });
  rows.forEach(([scene, base], r) => {
    const y = headH + r * (th + labelH);
    c.font = font(600, 21);
    c.fillStyle = '#1c2530';
    c.fillText(`${scene} · ${base === 'aerial' ? 'Luftbild' : 'heller Grund'}`, left, y + 27);
    cols.forEach((id, i) => {
      const t = thumbs.get(`${id}|${scene}|${base}`);
      if (t) c.drawImage(t, left + i * (tw + gap), y + labelH);
    });
  });
  c.font = font(400, 17);
  c.fillStyle = '#6a7480';
  c.fillText(`Luftbild: ${PNOA_CREDIT}. Heller Grund und Luftbild sind Stellvertreter, die Welt entwirft die Sitzung W.`, left, sheet.height - 22);
  return sheet;
}

const show = (canvas) => {
  const out = document.getElementById('out');
  out.getContext('2d').drawImage(canvas, 0, 0);
  out.style.display = 'block';
};

if (P.get('shoot')) {
  const looks = P.get('shoot').split(',').filter((l) => LOOKS[l]);
  const scenes = P.get('scenes') ? P.get('scenes').split(',') : null;
  const bases = P.get('bases') ? P.get('bases').split(',') : null;
  for (const lookId of looks) {
    for (const [sceneId, base] of SHOTS.concat(P.get('extra') ? P.get('extra').split(',').map((s) => [s, 'light']) : [])) {
      if (scenes && !scenes.includes(sceneId)) continue;
      if (bases && !bases.includes(base)) continue;
      const t0 = performance.now();
      try {
        const canvas = await render(lookId, sceneId, base);
        const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
        const name = `${lookId}-${sceneId}${base === 'aerial' ? '-luftbild' : ''}.png`;
        await fetch('/__shot?name=' + name, { method: 'POST', body: blob });
        keepThumb(`${lookId}|${sceneId}|${base}`, canvas);
        log(`done ${name} in ${Math.round(performance.now() - t0)} ms`);
      } catch (e) {
        log(`FAILED ${lookId} ${sceneId} ${base}: ${e && (e.stack || e.message)}`);
      }
    }
  }
  if (looks.length === 3 && !scenes && !bases) {
    const post = async (name, canvas) => {
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
      await fetch('/__shot?name=' + name, { method: 'POST', body: blob });
    };
    await post('E-kontaktbogen.png', contactSheet(SHOTS));
    await post('E-kontaktbogen-kurz.png', contactSheet([['riverbed', 'light'], ['all', 'light'], ['plan', 'light'], ['river', 'aerial']]));
  }
  log('ALL DONE');
  document.body.dataset.ready = '1';
} else {
  const canvas = await render(P.get('look') || 'E1', P.get('scene') || 'river', P.get('base') || 'light');
  show(canvas);
  document.body.dataset.ready = '1';
}
