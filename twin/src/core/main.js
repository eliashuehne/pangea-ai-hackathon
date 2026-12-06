/* global deck */
// Boot, state, frame loop and picking. Layer modules and the tour plug in through `ctx`.
// The contract is documented in twin/README.md.

import { PALETTE, rgb, mix, clamp01, smooth, easeInOut, MATERIAL, makeLighting, THEME } from './style.js';
import { SOURCES, CITY } from './sources.js';
import { createIO } from './io.js';
import { createNumbers, formatValue } from './numbers.js';
import { createKeys } from './keys.js';
import { createUI } from './ui.js';
import { createSurfaceUI } from './surface-twin.js'; // the surface "one bar"
import { WORLD, WORLD_ID, SAT_START, PHOTO } from './world.js'; // design study: world looks

// Design study, not for merge: ?under=<url> loads a three.js city in a frame behind the transparent
// canvas and sends it the camera. That page draws ground, buildings, trees and light; this twin keeps
// its layers, its flight and its cards. See "city under the canvas" below.
const UNDER = new URLSearchParams(location.search).get('under');
const MODULE_IDS = WORLD && !UNDER
  ? ['ground', 'city', 'hazards', 'plan', 'network', 'systems', 'growth']
  : ['city', 'hazards', 'plan', 'network', 'systems', 'growth']; // load list and draw order
const HOME = { longitude: -0.3745, latitude: 39.468, zoom: 12.3, pitch: 52, bearing: -16 };
const LIMITS = { maxPitch: 85, minZoom: 8.5, maxZoom: 19.5 };
const VIEW_KEYS = ['longitude', 'latitude', 'zoom', 'pitch', 'bearing'];

const params = new URLSearchParams(location.search);

// ---------------------------------------------------------------- state
// mode      'today' | 'plan'
// plan      0..1, follows mode (today -> plan transition)
// on        control id -> boolean (which worst cases are switched on)
// progress  control id -> 0..1, follows `on` over the control's duration_s (the playback)
// t         seconds since load, for shimmer and flicker
// sat       true: the ground is the aerial photo (world looks only)
const state = { mode: 'today', plan: 0, on: {}, progress: {}, t: 0, selection: null, sat: !!WORLD && SAT_START };
const manual = {}; // id -> true while a caller scrubs progress by hand
const config = { plan_s: 5 };
const controls = []; // all module controls, in registration order
const frameHooks = new Set();
const interactionHooks = new Set();
let dirty = true;
let currentView = { ...HOME };
const instantStart = params.has('on') || params.has('mode');

const modules = MODULE_IDS.map((id) => {
  const m = { id, def: null, status: 'loading', error: null };
  m.promise = new Promise((resolve, reject) => {
    m.resolve = resolve;
    m.reject = reject;
  });
  m.promise.catch(() => {});
  return m;
});

const io = createIO();
const keys = createKeys();
// ?numbers=<path> reads the registry from another file (for tests before the registry is merged).
const numbers = await createNumbers(io, params.get('numbers') || SOURCES.numbers.path);

// ---------------------------------------------------------------- state changes
function approach(cur, target, dt, upS, downS) {
  if (cur === target) return cur;
  const step = dt / Math.max(0.001, target > cur ? upS : downS);
  return target > cur ? Math.min(target, cur + step) : Math.max(target, cur - step);
}

function stepProgress(dt) {
  let moving = false;
  for (const c of controls) {
    if (manual[c.id]) continue;
    const cur = state.progress[c.id] ?? 0;
    const next = approach(cur, state.on[c.id] ? 1 : 0, dt, c.duration_s ?? 6, c.fade_s ?? 1.5);
    if (next !== cur) {
      state.progress[c.id] = next;
      moving = true;
    }
  }
  if (!manual.plan) {
    const next = approach(state.plan, state.mode === 'plan' ? 1 : 0, dt, config.plan_s, config.plan_s * 0.6);
    if (next !== state.plan) {
      state.plan = next;
      moving = true;
    }
  }
  return moving;
}

/**
 * Change the state.
 *   set({mode: 'plan'})                 plays the today -> plan transition
 *   set({on: {river: true}})            plays that worst case
 *   set({progress: {river: 0.4}})       scrub by hand; stays until `on` is set again
 *   set({...}, {instant: true})         jump to the end state without playing
 */
function set(patch = {}, { instant = false } = {}) {
  let discrete = false;
  if (patch.mode && patch.mode !== state.mode) {
    state.mode = patch.mode === 'plan' ? 'plan' : 'today';
    delete manual.plan;
    discrete = true;
  }
  if (patch.on) {
    for (const [id, v] of Object.entries(patch.on)) {
      if (!!v !== !!state.on[id]) discrete = true;
      state.on[id] = !!v;
      delete manual[id];
    }
  }
  if (patch.progress) {
    for (const [id, v] of Object.entries(patch.progress)) {
      state.progress[id] = clamp01(v);
      manual[id] = true;
    }
  }
  if (patch.plan != null) {
    state.plan = clamp01(patch.plan);
    manual.plan = true;
  }
  if (instant) {
    for (const c of controls) if (!manual[c.id]) state.progress[c.id] = state.on[c.id] ? 1 : 0;
    if (!manual.plan) state.plan = state.mode === 'plan' ? 1 : 0;
  }
  dirty = true;
  if (discrete || instant) ui.sync();
}

const toggle = (id) => set({ on: { [id]: !state.on[id] } });

function worstCaseIds() {
  return controls.filter((c) => (c.group ?? 'worst') === 'worst').map((c) => c.id);
}

/** Switch every worst case on (true), off (false) or toggle (undefined). */
function allWorstCases(on, opts) {
  const ids = worstCaseIds();
  const target = on ?? !ids.every((id) => state.on[id]);
  set({ on: Object.fromEntries(ids.map((id) => [id, target])) }, opts);
}

function select(card) {
  state.selection = card || null;
  ui.card(state.selection);
}

// ---------------------------------------------------------------- deck
function pickView(v) {
  const out = {};
  for (const k of VIEW_KEYS) if (Number.isFinite(v[k])) out[k] = v[k];
  return out;
}

function fail(m, error) {
  m.status = 'failed';
  m.error = error;
  console.error(`[twin] module "${m.id}" failed:`, error);
  dirty = true;
  if (ui) ui.sync();
}

let deckgl = null;
let ui = null;

// ---------------------------------------------------------------- world look: sky, haze, attribution
// The sky is the page background behind the transparent canvas. A band of haze sits on the horizon
// line and fades downward, so the far ground and the far clip plane end in haze, never in an edge.
// The horizon follows from the pitch: the camera's half field of view is atan(1/3) in deck.gl's MapView.
function updateHorizon() {
  if (!WORLD) return;
  const p = (Math.max(1, Math.min(89, currentView.pitch || 0)) * Math.PI) / 180;
  const hz = (window.innerHeight / 2) * (1 - 3 / Math.tan(p));
  document.documentElement.style.setProperty('--hz', `${hz.toFixed(1)}px`);
}
/** The aerial photo as ground: on (true), off (false) or toggle (undefined). World looks only. */
function setSat(on) {
  if (!WORLD) return;
  state.sat = on ?? !state.sat;
  dirty = true;
  syncWorld();
  if (ui) ui.sync();
}
function syncWorld() {
  if (!WORLD) return;
  const a = document.getElementById('attrib');
  const photoShown = state.sat || !!WORLD.wash;
  if (a) a.textContent = photoShown ? `Aerial photo: ${PHOTO.attribution}` : '';
  document.body.dataset.sat = state.sat ? '1' : '0';
}
if (WORLD) {
  document.body.dataset.world = WORLD_ID;
  if (WORLD.tiltShift) document.body.dataset.tilt = '1';
  const rs = document.documentElement.style;
  rs.setProperty('--sky-zenith', WORLD.sky.zenith);
  rs.setProperty('--sky-horizon', WORLD.sky.horizon);
  rs.setProperty('--haze', WORLD.haze.join(', '));
  rs.setProperty('--canvas-filter', WORLD.canvasFilter);
  for (const id of ['haze', 'tilt-top-a', 'tilt-top-b', 'tilt-bot-a', 'tilt-bot-b', 'attrib']) {
    const el = document.createElement('div');
    el.id = id;
    if (id.startsWith('tilt')) el.className = 'tilt';
    document.body.appendChild(el);
  }
  window.addEventListener('resize', updateHorizon);
}

const view = {
  home: { ...HOME },
  /** Current camera {longitude, latitude, zoom, pitch, bearing}. */
  get: () => ({ ...currentView }),
  /** Jump, no transition. Safe to call every frame for scripted camera paths. */
  set(v) {
    currentView = { ...currentView, ...pickView(v) };
    updateHorizon();
    deckgl.setProps({ initialViewState: { ...currentView, ...LIMITS } });
  },
  /** Animated move. linear: straight interpolation (good for slow pushes and orbits). */
  flyTo(v, { duration_s = 3, linear = false, easing = easeInOut } = {}) {
    const target = { ...currentView, ...pickView(v) };
    deckgl.setProps({
      initialViewState: {
        ...target,
        ...LIMITS,
        transitionDuration: Math.max(0, duration_s * 1000),
        transitionEasing: easing,
        transitionInterpolator: linear
          ? new deck.LinearInterpolator({ transitionProps: VIEW_KEYS })
          : new deck.FlyToInterpolator({ curve: 1.2 })
      }
    });
  }
};

function handleClick(info) {
  if (!info || info.x == null) return select(null);
  let picks = [];
  try {
    picks = deckgl.pickMultipleObjects({ x: info.x, y: info.y, radius: 3, depth: 6 });
  } catch (e) {
    picks = info.layer ? [info] : [];
  }
  for (const p of picks) {
    if (!p.layer) continue;
    const m = modules.find((x) => x.id === String(p.layer.id).split('-')[0]);
    if (!m || m.status !== 'ready' || !m.def.onClick) continue;
    try {
      const card = m.def.onClick(p, ctx);
      if (card) return select(card);
    } catch (e) {
      console.error(`[twin] ${m.id}.onClick`, e);
    }
  }
  select(null);
}

// ---------------------------------------------------------------- context for modules
const ctx = {
  deck, // deck.gl namespace: ctx.deck.SolidPolygonLayer, ctx.deck.PathLayer, ...
  style: { PALETTE, rgb, mix, clamp01, smooth, easeInOut, MATERIAL },
  sources: SOURCES,
  city: CITY,
  params,
  // data
  url: io.url,
  json: io.json,
  text: io.text,
  optionalJson: io.optionalJson,
  grid: io.grid,
  calllog: io.calllog,
  numbers,
  formatValue,
  // state
  state,
  config,
  set,
  toggle,
  allWorstCases,
  select,
  controls,
  // camera
  view,
  // input and frame
  keys,
  /** fn(dt, state) is called every frame; return true while it needs frames (for example a camera path). */
  onFrame(fn) {
    frameHooks.add(fn);
    return () => frameHooks.delete(fn);
  },
  /** fn() is called when the user drags, zooms or rotates by hand. */
  onInteraction(fn) {
    interactionHooks.add(fn);
    return () => interactionHooks.delete(fn);
  },
  requestRender() {
    dirty = true;
  },
  /** Promise of another module's definition, resolved after its load(). */
  ready: (id) => (modules.find((m) => m.id === id) || {}).promise || Promise.reject(new Error(`no module ${id}`)),
  /** Resolves when every module has loaded or failed. */
  allReady: () => Promise.allSettled(modules.map((m) => m.promise)),
  /** Scratch space for data one module publishes for others. */
  shared: {},
  ui: null // set below
};

// The surface "one bar" (surface-twin.js) is the standard surface, chosen by Johannes on 5 December 2026.
// ?skin=classic keeps the panel of ui.js, for scripts that need #panel or #card.
ui = (params.get('skin') === 'classic' ? createUI : createSurfaceUI)({
  state,
  controls,
  modules,
  numbers,
  io,
  keys,
  legends: () => modules.filter((m) => m.status === 'ready' && m.def.legend).map((m) => {
    try {
      return m.def.legend(state, ctx);
    } catch (e) {
      return null;
    }
  }),
  actions: { set, toggle, allWorstCases, select, sat: setSat },
  shared: ctx.shared
});
ctx.ui = { legendChanged: () => ui.sync(), slot: ui.slot, caption: ui.caption, toast: ui.toast, status: ui.status, setHidden: ui.setHidden };

try {
  deckgl = new deck.Deck({
    parent: document.getElementById('map'),
    views: new deck.MapView({ repeat: false }),
    initialViewState: { ...HOME, ...LIMITS },
    controller: WORLD ? { inertia: 600, touchRotate: true, dragRotate: true, scrollZoom: { speed: 0.008, smooth: true } } : { inertia: 250, touchRotate: true, dragRotate: true },
    effects: [makeLighting(deck)],
    pickingRadius: 3,
    useDevicePixels: params.has('dpr') ? Number(params.get('dpr')) : true,
    layers: [],
    onViewStateChange: ({ viewState, interactionState }) => {
      currentView = pickView(viewState);
      updateHorizon();
      const s = interactionState || {};
      if (!s.inTransition && (s.isDragging || s.isZooming || s.isPanning || s.isRotating)) {
        for (const fn of interactionHooks) fn(s);
      }
    },
    onClick: handleClick,
    getCursor: ({ isDragging, isHovering }) => (isDragging ? 'grabbing' : isHovering ? 'pointer' : 'grab'),
    onError: (error, layer) => console.error('[twin] deck error', layer ? layer.id : '', error)
  });
} catch (e) {
  ui.status('webgl', `This twin needs WebGL2. ${e.message}`, true);
  throw e;
}
// With deck.gl's shadow pass on (?shadow=1 in a world look), picking finds no object in deck.gl 9.4, so
// no click opens a card. Picking then runs without the lighting effect: the layers drop the shadow
// module from their shaders before the pick and take it back after, on a forced layer update, at
// about half a second per pick. No world runs the shadow pass by default, so a normal click picks
// directly.
if (WORLD && WORLD.light.shadow) {
  const pick = deckgl.pickMultipleObjects.bind(deckgl);
  const refresh = (reason) => {
    const lm = deckgl.layerManager;
    if (!lm) return;
    lm.setNeedsUpdate(reason);
    lm.updateLayers();
  };
  deckgl.pickMultipleObjects = (opts) => {
    const effects = deckgl.props.effects;
    deckgl.setProps({ effects: [] });
    refresh('pick without shadows');
    try {
      return pick(opts);
    } finally {
      deckgl.setProps({ effects });
      refresh('shadows back');
    }
  };
}
ctx.deckgl = deckgl;
window.twin = ctx; // for the console and for tests
updateHorizon();
syncWorld();
// Frame-rate test: turn the camera at a constant speed (degrees per second) until called with 0.
let orbitSpeed = 0;
window.__orbit = (degPerSecond) => {
  orbitSpeed = Number(degPerSecond) || 0;
};
frameHooks.add((dt) => {
  if (!orbitSpeed) return false;
  view.set({ bearing: currentView.bearing + orbitSpeed * dt });
  return true;
});

// ---------------------------------------------------------------- study backgrounds (design-ui, not for merge)
// ?theme=photo puts the PNOA orthophoto of the IGN under the city (CC BY 4.0, "Obra derivada de
// PNOA 2024 CC-BY 4.0 scne.es") and hides the drawn ground. The tiles come from the WMS at run time.
if (THEME) document.documentElement.dataset.theme = THEME;
const PHOTO_HIDE = new Set((params.get('hide') || 'city-ground,city-landcover').split(','));
let photo = null;
function photoLayer() {
  if (photo) return photo;
  const R = 6378137;
  const X = (lon) => ((lon * Math.PI) / 180) * R;
  const Y = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360)) * R;
  photo = new deck.TileLayer({
    id: 'photo-pnoa',
    tileSize: 512,
    minZoom: 9,
    maxZoom: 18,
    extent: [-0.66, 39.2, -0.1, 39.66],
    maxRequests: 12,
    getTileData: async ({ bbox, signal }) => {
      const { west, south, east, north } = bbox;
      const url =
        'https://www.ign.es/wms-inspire/pnoa-ma?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&LAYERS=OI.OrthoimageCoverage&STYLES=' +
        `&FORMAT=image/jpeg&CRS=EPSG:3857&WIDTH=512&HEIGHT=512&BBOX=${X(west)},${Y(south)},${X(east)},${Y(north)}`;
      const r = await fetch(url, { signal });
      if (!r.ok) return null;
      const bmp = await createImageBitmap(await r.blob());
      // Far out at sea the WMS has no photo and answers with white. Those pixels become
      // transparent, so the sea colour of the page shows instead of white wedges.
      const c = new OffscreenCanvas(bmp.width, bmp.height);
      const g = c.getContext('2d', { willReadFrequently: true });
      g.drawImage(bmp, 0, 0);
      const img = g.getImageData(0, 0, c.width, c.height);
      const d = img.data;
      let white = 0;
      for (let i = 0; i < d.length; i += 4) if (d[i] > 250 && d[i + 1] > 250 && d[i + 2] > 250) white++;
      const share = white / (d.length / 4);
      if (share < 0.02) return bmp;
      if (share > 0.98) return null;
      for (let i = 0; i < d.length; i += 4) if (Math.min(d[i], d[i + 1], d[i + 2]) > 185) d[i + 3] = 0;
      g.putImageData(img, 0, 0);
      return c.transferToImageBitmap();
    },
    renderSubLayers: (props) => {
      if (!props.data) return null;
      const { west, south, east, north } = props.tile.bbox;
      return new deck.BitmapLayer(props, { data: null, image: props.data, bounds: [west, south, east, north] });
    },
    onViewportLoad: () => {
      window.__photoLoads = (window.__photoLoads || 0) + 1;
      dirty = true;
    }
  });
  return photo;
}

// ---------------------------------------------------------------- city under the canvas (design study)
// With ?under=<url> the ground, the streets and the roof outlines are left to the page in the frame.
// The buildings stay in this canvas with opacity 0: they draw no colour, but they still write depth
// and still take clicks, so a layer behind a building is hidden by it as before.
const UNDER_LEAVE_OUT = ['city-ground', 'city-landcover', 'city-waterways', 'city-roads', 'city-railways', 'city-outline'];
let postUnder = null; // set below when ?under is used; called at the end of every frame
function underLayers(layers) {
  const out = [];
  for (const l of layers) {
    if (UNDER_LEAVE_OUT.some((prefix) => l.id.startsWith(prefix))) continue;
    out.push(l.id.startsWith('city-buildings') ? l.clone({ opacity: 0, shadowEnabled: false }) : l);
  }
  return out;
}
if (UNDER) {
  document.body.dataset.under = '0'; // '1' once the page in the frame reports that it is ready
  const under = document.createElement('iframe');
  under.id = 'under';
  // Times of day. The page under the canvas has day, golden hour and night (?time=). ?time= on this page
  // sets it there as well; without it the inner address decides.
  const TIMES = ['day', 'golden', 'night'];
  const innerUrl = new URL(UNDER, location.href);
  let underTime = TIMES.includes(params.get('time')) ? params.get('time') : TIMES.includes(innerUrl.searchParams.get('time')) ? innerUrl.searchParams.get('time') : 'day';
  innerUrl.searchParams.set('time', underTime);
  under.src = innerUrl.href;
  // The bar of the surface shows the times of day once shared.time exists. Day and golden hour switch in
  // the frame alone. Night also changes the colours of this twin's layers (E1 for a dark ground), and those
  // are fixed at load, so a change to or from night reloads this page with ?time= and keeps the camera,
  // the mode and the switches.
  ctx.shared.time = {
    options: [{ id: 'day', label: 'Day', icon: 'day' }, { id: 'golden', label: 'Evening light', icon: 'golden' }, { id: 'night', label: 'Night', icon: 'night' }],
    get: () => underTime,
    set(id) {
      if (!TIMES.includes(id) || id === underTime) return;
      const reload = (underTime === 'night') !== (id === 'night');
      underTime = id;
      if (!reload) {
        if (under.contentWindow) under.contentWindow.postMessage({ type: 'twin-time', time: id }, '*');
        set({}, { instant: true }); // the surface reads the new time
        return;
      }
      const u = new URL(location.href);
      const v = currentView;
      u.searchParams.set('time', id);
      u.searchParams.set('view', [v.longitude, v.latitude, v.zoom, v.pitch, v.bearing].map((x) => +Number(x).toFixed(5)).join(','));
      for (const k of ['scene', 'play', 'autoplay', 'lead']) u.searchParams.delete(k);
      if (state.mode === 'plan') u.searchParams.set('mode', 'plan');
      else u.searchParams.delete('mode');
      const on = Object.keys(state.on).filter((k) => state.on[k]);
      if (on.length) u.searchParams.set('on', on.join(','));
      else u.searchParams.delete('on');
      location.href = u.href;
    }
  };
  under.setAttribute('aria-hidden', 'true');
  under.tabIndex = -1;
  document.body.insertBefore(under, document.getElementById('map'));
  let sent = '';
  const post = () => {
    const v = currentView;
    const key = [v.longitude, v.latitude, v.zoom, v.pitch, v.bearing, window.innerHeight].join(',');
    if (key === sent || !under.contentWindow) return;
    sent = key;
    under.contentWindow.postMessage({ type: 'twin-view', view: { longitude: v.longitude, latitude: v.latitude, zoom: v.zoom, pitch: v.pitch, bearing: v.bearing } }, '*');
  };
  window.addEventListener('message', (e) => {
    if (e.source !== under.contentWindow || !e.data || e.data.type !== 'twin-under-ready') return;
    sent = '';
    post();
    document.body.dataset.under = '1';
  });
  // Sent at the end of the frame, after the flight has set the camera of this frame. deck.gl draws that
  // camera in the next frame, and the page in the frame receives it before its next frame, so both show
  // the same camera in the same frame. (Sent before the flight step, the city was one frame behind.)
  postUnder = post;
}

// ---------------------------------------------------------------- frame loop
function render() {
  dirty = false;
  let layers = [];
  for (const m of modules) {
    if (m.status !== 'ready' || !m.def.layers) continue;
    try {
      const out = m.def.layers(state, ctx);
      if (out) for (const l of out) if (l) layers.push(l);
    } catch (e) {
      fail(m, e);
    }
  }
  if (THEME === 'photo') layers = [photoLayer(), ...layers.filter((l) => !PHOTO_HIDE.has(l.id))];
  if (UNDER) layers = underLayers(layers);
  deckgl.setProps({ layers });
  ui.tick();
}

let last = performance.now();
function frame(now) {
  // The clock is the requestAnimationFrame timestamp. demoreel records frame by frame by slowing
  // that clock and performance.now tenfold, so everything that follows dt, state.t or a deck.gl
  // transition records at the right speed. Do not add a second time source.
  const dt = Math.min(0.25, (now - last) / 1000);
  last = now;
  state.t += dt;
  let active = stepProgress(dt);
  for (const fn of frameHooks) {
    try {
      if (fn(dt, state)) active = true;
    } catch (e) {
      console.error('[twin] frame hook', e);
      frameHooks.delete(fn);
    }
  }
  if (!active) {
    for (const m of modules) {
      if (m.status === 'ready' && m.def.animated && m.def.animated(state)) {
        active = true;
        break;
      }
    }
  }
  if (active || dirty) render();
  if (postUnder) postUnder();
  requestAnimationFrame(frame);
}
requestAnimationFrame(frame);

// ---------------------------------------------------------------- keys owned by the core
keys.on('0', () => allWorstCases(), 'All worst cases on / off');
keys.on('p', () => set({ mode: state.mode === 'plan' ? 'today' : 'plan' }), 'Today / plan');
keys.on('h', () => ui.setHidden(), 'Hide / show the panels');
if (WORLD) keys.on('s', () => setSat(), 'Aerial photo on / off');
keys.on('?', () => ui.help(), 'This list of keys');
keys.on('escape', () => {
  ui.help(false);
  select(null);
}, 'Close');
keys.on('c', () => {
  const v = view.get();
  const txt = JSON.stringify({
    longitude: +v.longitude.toFixed(5), latitude: +v.latitude.toFixed(5), zoom: +v.zoom.toFixed(2),
    pitch: +v.pitch.toFixed(1), bearing: +v.bearing.toFixed(1)
  });
  console.log('[twin] camera', txt);
  if (navigator.clipboard) navigator.clipboard.writeText(txt).catch(() => {});
  ui.toast('Camera copied: ' + txt);
}, 'Copy the camera as JSON (for tour scenes)');

// ---------------------------------------------------------------- URL parameters
// ?ui=0  ?mode=plan  ?on=river,coast  ?view=lon,lat,zoom,pitch,bearing  ?dpr=1
if (params.get('ui') === '0') ui.setHidden(true);
if (params.get('mode') === 'plan') state.mode = 'plan', (state.plan = 1);
if (params.get('on')) for (const id of params.get('on').split(',')) state.on[id.trim()] = true;
if (params.get('view')) {
  const [longitude, latitude, zoom, pitch, bearing] = params.get('view').split(',').map(Number);
  view.set({ longitude, latitude, zoom, pitch, bearing });
}

// ---------------------------------------------------------------- modules
function registerControls(m) {
  for (const c of m.def.controls || []) {
    if (controls.some((x) => x.id === c.id)) continue;
    controls.push({ ...c, module: m.id });
    // modules load in parallel: keep the switches in module order, whatever loads first
    controls.sort((a, b) => MODULE_IDS.indexOf(a.module) - MODULE_IDS.indexOf(b.module));
    state.on[c.id] = !!state.on[c.id];
    state.progress[c.id] = instantStart && state.on[c.id] ? 1 : state.progress[c.id] ?? 0;
    if (c.key) keys.on(c.key, () => toggle(c.id), c.label);
  }
}

async function loadModule(m) {
  try {
    const mod = await import(new URL(`../layers/${m.id}.js`, import.meta.url).href);
    m.def = mod.default;
    if (!m.def) throw new Error('module has no default export');
    registerControls(m);
    ui.sync();
    if (m.def.load) await m.def.load(ctx);
    m.status = 'ready';
    m.resolve(m.def);
  } catch (e) {
    fail(m, e);
    m.reject(e);
  }
  dirty = true;
  ui.sync();
}

async function loadTour() {
  try {
    const mod = await import(new URL('../tour.js', import.meta.url).href);
    if (mod.default && mod.default.init) await mod.default.init(ctx);
  } catch (e) {
    console.error('[twin] tour failed:', e);
    ui.status('tour', `tour failed: ${e.message}`, true);
  }
}

ui.sync();
// <body data-ready="1"> is set when every module and the tour have loaded or failed, every layer
// reports that its data and images are loaded, and deck.gl has drawn READY_FRAMES frames in that
// state. Recorders and tests can wait for it. If a layer never reports loaded, the signal comes
// after READY_TIMEOUT_S, so a recorder does not wait for ever.
const READY_FRAMES = 3;
const READY_TIMEOUT_S = 30;
Promise.allSettled([...modules.map(loadModule), loadTour()]).then(() => {
  dirty = true;
  let drawn = 0;
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    deckgl.setProps({ onAfterRender: null });
    document.body.dataset.ready = '1';
  };
  deckgl.setProps({
    onAfterRender: () => {
      const layers = deckgl.props.layers || [];
      if (layers.length && layers.every((l) => l.isLoaded)) drawn += 1;
      else drawn = 0;
      if (drawn >= READY_FRAMES) finish();
    }
  });
  // ask for one draw per animation frame until the signal is set; never from inside the render callback
  const nudge = () => {
    if (done) return;
    deckgl.redraw('ready');
    requestAnimationFrame(nudge);
  };
  requestAnimationFrame(nudge);
  setTimeout(finish, READY_TIMEOUT_S * 1000);
});
