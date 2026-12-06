// A stand-in for the state of Twin.tsx, to check host.js and the surface without the React app.
// The numbers and receipts are the files of this repo that the API serves: data/numbers.json and
// data/calllog.jsonl.

import { createSurface } from '../index.js';
import { sceneHost } from '../host.js';

const root = new URL('../../../../../', import.meta.url); // the repo root
const registry = await fetch(new URL('data/numbers.json', root)).then((r) => r.json());
const all = Array.isArray(registry.numbers) ? registry.numbers : Object.entries(registry.numbers).map(([id, v]) => ({ id, ...v }));
const numbers = all.filter((n) => n.verified); // as GET /numbers?verified_only=true

async function receipts() {
  const text = await fetch(new URL('data/calllog.jsonl', root)).then((r) => r.text());
  const out = [];
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    try {
      const r = JSON.parse(line);
      if (r.call_id) out.push({ call_id: r.call_id, tool: r.tool, args: r.args || {}, data_version: r.data_version || null, summary: (r.response && r.response.summary) || null, ts_utc: r.ts_utc || null });
    } catch (e) {
      /* a broken line is skipped */
    }
  }
  return out;
}

// the state of Twin.tsx: useState values, and what it derives from them
const state = {
  scenario: 'today',
  hazards: { flood_river: false, flood_coast: false, wildfire: false },
  view: { time: 'golden', model: 'generated' },
  groundMode: 'map',
  photorealAvailable: new URLSearchParams(location.search).get('ion') === '1'
};
const derived = () => {
  const overlaysOn = state.scenario === 'proposal' || Object.values(state.hazards).some(Boolean);
  // Twin.tsx: with overlays on and no elevation grid, the 3D tiles give way to the generated city
  const activeKind = state.photorealAvailable && state.view.model === 'photoreal' && !overlaysOn ? 'photoreal' : 'generated';
  return { ...state, activeKind, photoGround: activeKind === 'generated' && state.groundMode === 'photo', loading: [], error: undefined };
};

let surface = null;
const changed = () => {
  document.getElementById('readout').textContent = JSON.stringify({ scenario: state.scenario, hazards: state.hazards, view: state.view, groundMode: state.groundMode }, null, 1);
  if (surface) surface.update();
};

surface = createSurface(
  document.getElementById('surface'),
  sceneHost({
    project: 'valencia',
    cityName: 'Valencia',
    get: derived,
    setScenario: (s) => ((state.scenario = s), changed()),
    setHazards: (update) => ((state.hazards = update(state.hazards)), changed()),
    changeView: (v) => ((state.view = v), changed()),
    setGroundMode: (m) => ((state.groundMode = m), changed()),
    numbers: () => numbers,
    receipts
  })
);
changed();
document.body.dataset.ready = '1';
window.demo = { state, surface };
