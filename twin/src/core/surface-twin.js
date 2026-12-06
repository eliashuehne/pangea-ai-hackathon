// The surface "one bar" in the deck.gl twin (?skin=o2).
// This file is the only place where the surface meets the twin: it builds the host that
// surface/index.js asks for from what main.js hands to createUI, and it returns the interface of
// createUI (ui.js), so main.js can use either. The modules and tour.js need no change.

import { PALETTE, LOOK } from './style.js';
import { WORLD } from './world.js';
import { CITY } from './sources.js';
import { createSurface } from './surface/index.js';
import { withLead } from './surface-leads.js';

export function createSurfaceUI({ state, controls, modules, numbers, io, keys, legends, actions, shared = {} }) {
  const css = document.createElement('link');
  css.rel = 'stylesheet';
  css.href = new URL('./surface/surface.css', import.meta.url).href;
  document.head.appendChild(css);
  document.body.dataset.skin = 'o2';

  const root = document.getElementById('ui');
  const params = new URLSearchParams(location.search);
  if (params.get('cap') === 'film') root.dataset.cap = 'film'; // the caption of the flight without a box

  // The modules write legends and slot contents with the palette variables of ui.js.
  const rs = document.documentElement.style;
  for (const [k, v] of Object.entries(PALETTE)) rs.setProperty('--' + k, v);
  const light = !!WORLD || LOOK === 'day';
  if (light) {
    root.style.setProperty('--o2-plan', PALETTE.plan); // the plan colour of the world
  } else {
    // the night look has light text: inside the light sheets of the surface the modules' HTML takes dark ink
    for (const [k, v] of Object.entries({ text: '#1b1f24', muted: 'rgba(27, 31, 36, 0.66)', line: 'rgba(0, 0, 0, 0.08)', 'line-strong': 'rgba(0, 0, 0, 0.16)', warn: '#a85a00', bad: '#c0392b' })) rs.setProperty('--' + k, v);
  }

  const extra = new Map(); // notices of other parts of the twin (ui.status)
  const tour = () => shared.tour || null;
  // A part of the twin that offers times of day publishes shared.time = {options: [{id, label, icon}], get(), set(id)}.
  const time = () => shared.time || null;
  // More grounds than the map and the aerial photo: shared.grounds = [{id, label, icon, set()}].
  const moreGrounds = () => shared.grounds || [];

  const host = {
    cityName: CITY.name,
    state() {
      const t = tour();
      const f = t && t.scenes && t.scenes.length ? t.state() : null;
      const other = moreGrounds().find((g) => g.active && g.active());
      return {
        mode: state.mode,
        on: state.on,
        progress: state.progress,
        ground: other ? other.id : WORLD ? (state.sat ? 'aerial' : 'drawn') : null,
        time: time() ? time().get() : null,
        flight: f ? { running: f.phase === 'run', index: f.index, scene_t: f.scene_t, total_t: f.total_t, total_s: t.total_s, scenes: t.scenes } : null
      };
    },
    controls: () => controls,
    // The ground can change only inside a world look, where the aerial photo is at hand (key S).
    grounds: () =>
      WORLD
        ? [
            { id: 'drawn', label: WORLD.id === 'w3' ? 'Model' : 'Map', icon: WORLD.id === 'w3' ? 'model' : 'map', title: WORLD.name, key: 's' },
            { id: 'aerial', label: 'Aerial', icon: 'aerial', title: 'Aerial photo', key: 's' },
            ...moreGrounds()
          ]
        : [],
    times: () => (time() ? time().options : []),
    setMode: (mode) => actions.set({ mode }),
    toggle: (id) => actions.toggle(id),
    setAll: (on) => actions.allWorstCases(on),
    setGround(id) {
      const other = moreGrounds().find((g) => g.id === id);
      if (other) return other.set();
      for (const g of moreGrounds()) if (g.active && g.active() && g.unset) g.unset();
      if (actions.sat) actions.sat(id === 'aerial');
    },
    setTime: (id) => time() && time().set(id),
    toggleFlight: () => tour() && tour().toggle(),
    goToScene: (i) => tour() && tour().go(i),
    select: (card) => actions.select(card),
    numbers,
    receipt: (callId) => io.calllog.get(callId),
    legends,
    keys: () => keys.list(),
    notices() {
      const out = [];
      const loading = modules.filter((m) => m.status === 'loading').map((m) => m.id);
      if (loading.length) out.push({ text: `Loading ${loading.join(', ')}`, tone: 'loading' });
      for (const m of modules) if (m.status === 'failed') out.push({ text: `${m.id} failed: ${m.error && m.error.message}`, tone: 'bad' });
      for (const [, s] of extra) out.push({ text: s.text, tone: s.bad ? 'bad' : '' });
      if (!numbers.available) out.push({ text: 'data/numbers.json is missing: numbers show “receipt missing”', tone: 'warn' });
      return out;
    }
  };

  const surface = createSurface(root, host);
  window.addEventListener('twin:tour', () => surface.update());
  keys.on('i', () => surface.about(), 'About the data');

  // ---------------------------------------------------------------- the interface of ui.js
  return {
    sync() {
      document.body.dataset.mode = state.mode;
      surface.update();
    },
    tick: surface.frame,
    // the modules' cards get their sentence here; state.selection keeps the card of the module
    card: (c) => surface.object(withLead(c)),
    // the flight draws its own panel into the slot "tour"; the bar shows a player instead
    slot: (name) => surface.slot(name, { hidden: name === 'tour' }),
    caption: surface.caption,
    toast: surface.toast,
    status(key, text, bad = false) {
      if (text) extra.set(key, { text, bad });
      else extra.delete(key);
      surface.update();
    },
    setHidden(hidden) {
      const h = hidden ?? !document.body.classList.contains('ui-hidden');
      document.body.classList.toggle('ui-hidden', h);
      surface.setHidden(h);
    },
    /** The key ? opens the sheet with the list of keys, Esc closes what is open. */
    help(show) {
      if (show === false) surface.closeTransient();
      else surface.about(show);
    }
  };
}
