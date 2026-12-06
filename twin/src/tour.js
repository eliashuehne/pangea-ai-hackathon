// Package 4: the flight and the presenter mode.
// Scenes come from twin/tour/tour.json. Format, keys and recording URLs: twin/tour/README.md.
// Contract with the core: twin/README.md.
//
// How the camera moves
//   Every scene has a path: the camera drifts at constant speed from `view` to `end` over the
//   scene's duration. When a scene starts, the camera does not jump to that path. It blends
//   from where it is (and from how fast it was moving) onto the path over `move_s` seconds.
//   So speed never drops to zero between scenes, and a jump with the arrow keys is as smooth
//   as the scripted flight.
//
// Time
//   The flight has one time source: the dt that ctx.onFrame passes, which the core takes from the
//   requestAnimationFrame timestamp. A recorder that slows the page clock therefore records the
//   flight at the right speed. The module starts no timer and counts no frames. The core caps dt
//   at a quarter of a second, so below four frames per second the flight runs longer than scripted.

// ---------------------------------------------------------------- display and timing assumptions
const DEFAULT_MOVE_S = 4; // blend onto a scene's path when the scene gives no move_s
const JUMP_MOVE_MIN_S = 2.5; // shortest blend when a key or a click jumps to a scene
const REJOIN_S = 2.5; // blend back onto the path after the user moved the camera by hand
const RESUME_S = 1.2; // soft start after a pause without a camera change
const MOMENTUM_S = 1.5; // how long the previous camera motion carries into a blend
const COAST_S = 4; // after a scene's end, pan and zoom fade out over this time; the orbit goes on
const LEAD_S = 1; // default wait on the start frame before ?autoplay=1 or ?play=1 begins (?lead=<s>)
const MAX_VELOCITY_GAP_S = 1.5; // frames further apart than this give no camera velocity
const PICK_RADIUS_PX = 3; // a scripted click looks this far around its point, like a click by hand
const PICK_DEPTH = 8; // how many stacked objects a scripted click looks through
const DEFAULT_REFERENCE_WIDTH_PX = 1024; // window width the scene cameras were framed at, unless tour.json says otherwise
const ZOOM_FIT_MIN = -1; // limits of the zoom correction for narrow and wide windows
const ZOOM_FIT_MAX = 1.6;
const LOG_LIMIT = 200;

const VIEW_KEYS = ['longitude', 'latitude', 'zoom', 'pitch', 'bearing'];

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const clamp01 = (v) => Math.max(0, Math.min(1, v));
const ease = (t) => t * t * t * (t * (t * 6 - 15) + 10); // smootherstep: speed and acceleration are zero at both ends
const lerp = (a, b, t) => a + (b - a) * t;
const wrap180 = (d) => ((((d + 180) % 360) + 360) % 360) - 180;
const clock = (s) => {
  const v = Math.max(0, Math.round(s));
  return `${Math.floor(v / 60)}:${String(v % 60).padStart(2, '0')}`;
};
const zeroVelocity = () => ({ longitude: 0, latitude: 0, zoom: 0, pitch: 0, bearing: 0 });

const STYLE = `
  #slot-tour .tour-state { display: flex; align-items: baseline; gap: 6px; font-size: 12px; color: var(--muted); }
  #slot-tour .tour-state b { color: var(--text); font-weight: 600; }
  #slot-tour .tour-title { margin-top: 4px; font-size: 13.5px; font-weight: 600; color: var(--text); line-height: 1.25; }
  #slot-tour .tour-chapter { font-size: 11px; color: var(--muted); }
  #slot-tour .tour-time { margin-top: 6px; display: flex; justify-content: space-between; font-size: 11.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
  #slot-tour .tour-time b { color: var(--text); font-weight: 600; }
  #slot-tour .tour-bar { margin-top: 6px; display: flex; gap: 2px; height: 14px; align-items: center; }
  #slot-tour .tour-seg { position: relative; height: 4px; border-radius: 2px; overflow: hidden; background: color-mix(in srgb, var(--muted) 28%, transparent); cursor: pointer; padding: 0; border: 0; min-width: 2px; }
  #slot-tour .tour-seg.gap { margin-left: 4px; }
  #slot-tour .tour-seg:hover { height: 8px; }
  #slot-tour .tour-seg i { position: absolute; inset: 0; background: var(--network); transform-origin: left center; transform: scaleX(0); }
  #slot-tour .tour-seg.done i { transform: scaleX(1); opacity: 0.55; }
  #slot-tour .tour-keys { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 4px; }
  #slot-tour .tour-keys button { font: inherit; font-size: 11px; color: var(--muted); background: transparent; border: 1px solid color-mix(in srgb, var(--muted) 30%, transparent); border-radius: 7px; padding: 3px 7px; cursor: pointer; }
  #slot-tour .tour-keys button:hover { color: var(--text); border-color: color-mix(in srgb, var(--muted) 60%, transparent); }
`;

export default {
  async init(ctx) {
    const data = await ctx.optionalJson('twin/tour/tour.json', { scenes: [] });
    const chapters = new Map(((data && data.chapters) || []).map((c) => [c.id, c]));
    const problems = [];

    // ---------------------------------------------------------------- scenes
    const scenes = ((data && data.scenes) || []).filter((s, i) => {
      const ok = s && s.id && s.view && VIEW_KEYS.every((k) => Number.isFinite(s.view[k])) && s.duration_s > 0;
      if (!ok) problems.push(`scene ${i + 1} needs id, duration_s and a full view`);
      return ok;
    });
    let offset = 0;
    for (const s of scenes) {
      s._end = { ...s.view };
      for (const k of VIEW_KEYS) if (s.end && Number.isFinite(s.end[k])) s._end[k] = s.end[k];
      s._move = Math.min(s.duration_s, Math.max(0, s.move_s ?? DEFAULT_MOVE_S));
      s._steps = [...(s.steps || [])].sort((a, b) => (a.at_s || 0) - (b.at_s || 0));
      s._offset = offset;
      offset += s.duration_s;
    }
    const total = offset;
    if (data && Number.isFinite(data.target_s) && scenes.length && Math.abs(total - data.target_s) > 0.01) {
      problems.push(`the scenes add up to ${clock(total)}, the target is ${clock(data.target_s)}`);
    }
    for (const s of scenes) {
      for (const text of [s.caption, s.sub, ...s._steps.flatMap((p) => [p.caption, p.sub])]) {
        if (text && /\d/.test(String(text).replace(/\{\{[^}]*\}\}/g, ''))) problems.push(`scene "${s.id}" has a typed number in its text`);
      }
    }

    // ---------------------------------------------------------------- state of the flight
    let phase = 'idle'; // 'idle' no scene yet | 'run' the clock runs | 'paused'
    let auto = false; // true: the next scene starts by itself. false: a scene holds at its end until a key
    let single = false; // true while ?scene=<id>&play=1 plays one scene
    let index = -1;
    let sceneT = 0; // seconds into the current scene
    let fired = 0; // how many steps of the current scene have run
    let anchor = null; // { cam, vel, t0, blend_s }: where the blend onto the scene's path starts
    let lastSet = null; // the camera this module set last (bearing not wrapped)
    let velocity = zeroVelocity();
    let userMoved = false;
    let openedCard = false;
    let endAnnounced = false;
    let pending = null; // { left, begin }: the wait on the start frame before a take begins, counted in dt
    let cued = false; // true after cue(): the start frame is shown, the scene has not begun
    const captionsOn = ctx.params.get('caption') !== '0'; // ?caption=0 records clean plates without text
    const log = [];

    function emit(type, extra = {}) {
      const detail = { type, scene: index >= 0 ? scenes[index].id : null, at_ms: performance.now(), ...extra }; // a stamp for the log only
      log.push(detail);
      if (log.length > LOG_LIMIT) log.shift();
      try {
        window.dispatchEvent(new CustomEvent('twin:tour', { detail }));
      } catch (e) {
        /* no listeners needed */
      }
    }

    // ---------------------------------------------------------------- what a scene switches on
    const worstIds = () => ctx.controls.filter((c) => (c.group ?? 'worst') === 'worst').map((c) => c.id);

    function applyPatch(st, patch, worst) {
      if (!patch) return;
      if (patch.mode) st.mode = patch.mode;
      if (patch.all != null) for (const id of worst) st.on[id] = !!patch.all;
      if (patch.on) for (const [id, v] of Object.entries(patch.on)) st.on[id] = !!v;
    }

    // Every switch a scene names (for example `network`) starts off, like the worst cases. So a jump
    // back to an earlier scene also switches off what a later scene had switched on.
    const namedIds = [...new Set(scenes.flatMap((s) => [s.set, ...s._steps.map((p) => p.set)]).flatMap((p) => Object.keys((p && p.on) || {})))];

    /** State after every scene before `i`, plus the start of scene `i` (or its end, with its steps). */
    function stateFor(i, withSteps) {
      const worst = worstIds();
      const st = { mode: 'today', on: Object.fromEntries([...worst, ...namedIds].map((id) => [id, false])) };
      for (let k = 0; k <= i; k++) {
        applyPatch(st, scenes[k].set, worst);
        if (k < i || withSteps) for (const p of scenes[k]._steps) applyPatch(st, p.set, worst);
      }
      return st;
    }

    function stepState(patch) {
      const worst = worstIds();
      const st = { mode: undefined, on: {} };
      applyPatch(st, patch, worst);
      const out = { on: st.on };
      if (st.mode) out.mode = st.mode;
      return out;
    }

    // ---------------------------------------------------------------- captions
    function token(key, receipts) {
      if (key.startsWith('control:')) {
        const [id, field = 'note'] = key.slice(8).split('.');
        const c = ctx.controls.find((x) => x.id === id);
        return c && c[field] ? esc(c[field]) : '<span class="badge missing">label missing</span>';
      }
      // Only a verified registry entry with a value becomes a number on screen.
      const n = ctx.numbers.verified ? ctx.numbers.verified(key) : ctx.numbers.get(key);
      if (!n) {
        receipts.missing = true;
        const why = ctx.numbers.has && ctx.numbers.has(key) ? 'is not verified yet' : 'is not in data/numbers.json';
        return `<span class="badge missing" title="${esc(key)} ${why}">receipt missing</span>`;
      }
      const receipt = ctx.numbers.receipt ? ctx.numbers.receipt(key) : n.call_id;
      if (receipt) receipts.add(`receipt ${esc(receipt)}`);
      return `<b>${esc(ctx.formatValue(n.value))}</b>`;
    }

    // A scene can name the modules it needs ("needs": "network"). While such a module has no data,
    // the caption says so instead of describing something the picture does not show.
    const missing = {};
    for (const id of new Set(scenes.flatMap((s) => [].concat(s.needs || [])))) {
      ctx.ready(id).then((def) => (missing[id] = !!(def && def.empty)), () => (missing[id] = true));
    }
    function missingNote(s) {
      const id = [].concat((s && s.needs) || []).find((x) => missing[x]);
      if (!id) return null;
      const c = ctx.controls.find((x) => x.id === id);
      return `The files for the layer "${c ? c.label : id}" are not in this checkout yet, so this scene shows the city without it.`;
    }

    /**
     * alt: the same statement without its number. It is shown while a number of the caption has no
     * verified registry entry, so the audience does not read "receipt missing" in a finished sentence.
     */
    function showCaption(text, sub, scene = scenes[index], alt = scene && scene.alt) {
      const gap = missingNote(scene);
      if (gap) [text, sub] = [gap, null];
      if (!text || !captionsOn) return ctx.ui.caption(null);
      const render = (t) => {
        const receipts = new Set();
        const fill = (x) => esc(x).replace(/\{\{\s*([^}]+?)\s*\}\}/g, (m, key) => token(key, receipts));
        const main = fill(t);
        const small = [sub ? fill(sub) : '', ...receipts].filter(Boolean).join(' · ');
        return { html: main + (small ? `<small>${small}</small>` : ''), missing: !!receipts.missing };
      };
      let out = render(text);
      if (out.missing && alt && !gap) out = render(alt);
      ctx.ui.caption(out.html);
    }

    function lastCaption(s) {
      const withText = s._steps.filter((p) => p.caption !== undefined);
      const p = withText[withText.length - 1];
      return p ? [p.caption, p.sub, s, p.alt] : [s.caption, s.sub, s, s.alt];
    }

    // ---------------------------------------------------------------- clicking for the audience
    async function pickAt(where) {
      try {
        const d = ctx.deckgl;
        const vp = d.getViewports()[0];
        let x = vp.width / 2;
        let y = vp.height / 2;
        if (where && Number.isFinite(where.longitude)) [x, y] = vp.project([where.longitude, where.latitude]);
        // "layer": "network" takes only objects of that module, so a layer drawn on top
        // (for example freed land over a crossing) does not answer the click instead.
        const only = where && where.layer;
        const picks = d.pickMultipleObjects({ x, y, radius: PICK_RADIUS_PX, depth: PICK_DEPTH });
        for (const p of picks) {
          if (!p.layer) continue;
          const moduleId = String(p.layer.id).split('-')[0];
          if (only && moduleId !== only) continue;
          const def = await ctx.ready(moduleId).catch(() => null);
          if (!def || !def.onClick) continue;
          const card = def.onClick(p, ctx);
          if (card) {
            openedCard = true;
            return ctx.select(card);
          }
        }
      } catch (e) {
        console.warn('[twin] tour pick', e);
      }
    }

    function closeCard() {
      if (openedCard) ctx.select(null);
      openedCard = false;
    }

    function runStep(p) {
      if (p.set) ctx.set(stepState(p.set));
      if (p.caption !== undefined) showCaption(p.caption, p.sub, scenes[index], p.alt);
      if (p.pick) pickAt(p.pick);
      if (p.select === null) closeCard();
    }

    function fireSteps(t) {
      const s = scenes[index];
      while (fired < s._steps.length && (s._steps[fired].at_s || 0) <= t) runStep(s._steps[fired++]);
    }

    // ---------------------------------------------------------------- camera
    /** The scene's own path: constant drift from view to end, then a fading coast and a continuing orbit. */
    function pathAt(s, t) {
      const out = {};
      const D = s.duration_s;
      if (t <= D) {
        for (const k of VIEW_KEYS) out[k] = lerp(s.view[k], s._end[k], t / D);
        return out;
      }
      const x = t - D;
      const coast = COAST_S * (1 - Math.exp(-x / COAST_S));
      for (const k of VIEW_KEYS) out[k] = s._end[k] + ((s._end[k] - s.view[k]) / D) * (k === 'bearing' ? x : coast);
      return out;
    }

    const endVelocity = (s) => Object.fromEntries(VIEW_KEYS.map((k) => [k, (s._end[k] - s.view[k]) / s.duration_s]));

    function setAnchor(cam, vel, blend_s) {
      const target = pathAt(scenes[index], sceneT);
      const from = { ...cam };
      from.bearing = target.bearing + wrap180(from.bearing - target.bearing); // turn the short way
      anchor = { cam: from, vel: { ...(vel || zeroVelocity()) }, t0: sceneT, blend_s };
    }

    function cameraAt(t) {
      const target = pathAt(scenes[index], t);
      const a = anchor;
      const x = a ? t - a.t0 : Infinity;
      if (!a || x >= a.blend_s) return target;
      const e = ease(clamp01(x / a.blend_s));
      const carried = MOMENTUM_S * (1 - Math.exp(-x / MOMENTUM_S));
      const from = {};
      for (const k of VIEW_KEYS) from[k] = a.cam[k] + a.vel[k] * carried;
      // Pan faster while zoomed out, so the ground moves evenly across the screen.
      const dz = target.zoom - from.zoom;
      const w = Math.abs(dz) < 0.02 ? e : (1 - Math.pow(2, -dz * e)) / (1 - Math.pow(2, -dz));
      return {
        longitude: lerp(from.longitude, target.longitude, w),
        latitude: lerp(from.latitude, target.latitude, w),
        zoom: lerp(from.zoom, target.zoom, e),
        pitch: lerp(from.pitch, target.pitch, e),
        bearing: lerp(from.bearing, target.bearing, e)
      };
    }

    // The same zoom level shows twice as much ground in a window twice as wide. The scenes are framed
    // at a reference width; the flight adds the difference, so a scene shows the same stretch of the
    // city from left to right on a laptop, a projector and in the film.
    const referenceWidth = (data && Number(data.reference_width_px)) || DEFAULT_REFERENCE_WIDTH_PX;
    function zoomFit() {
      // The map fills the window. The window width is known from the first moment; the size deck.gl
      // reports can still be the canvas default while the page is laid out.
      const w = window.innerWidth || (ctx.deckgl && ctx.deckgl.width);
      if (!(w > 0)) return 0;
      return Math.max(ZOOM_FIT_MIN, Math.min(ZOOM_FIT_MAX, Math.log2(w / referenceWidth)));
    }
    /** The camera as the scenes count it: the real zoom minus the correction for the window width. */
    function currentCam() {
      const v = ctx.view.get();
      return { ...v, zoom: v.zoom - zoomFit() };
    }

    function putCamera(cam, dt) {
      if (lastSet && dt > 0 && dt < MAX_VELOCITY_GAP_S) {
        velocity = Object.fromEntries(VIEW_KEYS.map((k) => [k, (cam[k] - lastSet[k]) / dt]));
      } else if (dt !== 0) velocity = zeroVelocity();
      lastSet = cam;
      ctx.view.set({ ...cam, zoom: cam.zoom + zoomFit(), bearing: wrap180(cam.bearing) });
    }

    // ---------------------------------------------------------------- moving between scenes
    const holding = () => index >= 0 && sceneT >= scenes[index].duration_s;

    /** Start scene i from wherever the camera is. */
    function enter(i, { carry = 0, age = 0, jump = false, cam = null, vel = null } = {}) {
      closeCard();
      index = i;
      const s = scenes[i];
      sceneT = carry;
      fired = 0;
      endAnnounced = false;
      ctx.set(stateFor(i, false));
      showCaption(s.caption, s.sub);
      setAnchor(cam || currentCam(), vel || velocity, jump ? Math.min(s.duration_s, Math.max(s._move, JUMP_MOVE_MIN_S)) : s._move);
      anchor.t0 -= age; // the camera was at the anchor one frame ago, so the first frame already moves
      lastSet = null;
      cued = false;
      userMoved = false;
      emit('scene', { index: i });
      drawScene();
    }

    function run() {
      phase = 'run';
      ctx.requestRender();
      drawState();
    }

    function go(i, { jump = true } = {}) {
      if (!scenes.length) return;
      pending = null;
      single = false;
      enter(Math.max(0, Math.min(scenes.length - 1, i)), { jump });
      run();
    }

    /** Cut to the first frame of scene i: the end of the scene before it. Does not start the clock. */
    function cue(i) {
      pending = null;
      closeCard();
      const prev = scenes[i - 1];
      ctx.set(prev ? stateFor(i - 1, true) : stateFor(i, false), { instant: true });
      const cam = prev ? { ...prev._end } : { ...scenes[i].view };
      velocity = prev ? endVelocity(prev) : zeroVelocity();
      lastSet = null;
      putCamera(cam, 0);
      index = i;
      sceneT = 0;
      fired = 0;
      endAnnounced = false;
      anchor = null;
      cued = true;
      phase = 'paused';
      if (prev) showCaption(...lastCaption(prev));
      else showCaption(null);
      drawScene();
      drawState();
      return { cam, vel: velocity };
    }

    /** Play from scene i exactly as the full flight would reach it. */
    function start(i, { only = false, lead_s = 0 } = {}) {
      if (!scenes.length) return;
      const from = cue(i);
      const begin = () => {
        single = only;
        auto = !only;
        enter(i, { cam: from.cam, vel: from.vel });
        run();
        emit('start', { only });
      };
      if (lead_s > 0) pending = { left: lead_s, begin };
      else begin();
    }

    /** Open scene i in its end state. */
    function showEnd(i) {
      pending = null;
      closeCard();
      const s = scenes[i];
      index = i;
      sceneT = s.duration_s;
      fired = s._steps.length;
      endAnnounced = true;
      anchor = null;
      cued = false;
      single = false;
      phase = 'paused';
      ctx.set(stateFor(i, true), { instant: true });
      velocity = zeroVelocity();
      lastSet = null;
      putCamera({ ...s._end }, 0);
      showCaption(...lastCaption(s));
      drawScene();
      drawState();
    }

    function pause(byHand = false) {
      if (phase !== 'run') return;
      phase = 'paused';
      velocity = zeroVelocity();
      emit('pause', { byHand });
      drawState();
    }

    function resume() {
      if (index < 0) return start(0);
      auto = true;
      single = false;
      if (cued) {
        enter(index, { cam: lastSet || currentCam(), vel: velocity });
        run();
        return emit('start', { only: false });
      }
      lastSet = null;
      setAnchor(currentCam(), zeroVelocity(), userMoved ? REJOIN_S : RESUME_S);
      userMoved = false;
      run();
      emit('resume');
    }

    function toggle() {
      pending = null;
      if (!scenes.length) return;
      if (phase === 'run' && holding()) {
        // The scene is over and waits: Space continues the flight, or starts it again after the last scene.
        auto = true;
        single = false;
        if (index >= scenes.length - 1) start(0);
        else enter(index + 1), run();
        return;
      }
      if (phase === 'run') pause();
      else resume();
    }

    const next = () => (index < scenes.length - 1 ? go(index + 1) : null);
    const prev = () => go(Math.max(0, index - 1));

    function restart() {
      if (!scenes.length) return;
      auto = false;
      single = false;
      cue(0);
      showCaption(scenes[0].caption, scenes[0].sub);
      emit('restart');
    }

    function chapterStep(dir) {
      if (index < 0) return go(0);
      const cur = scenes[index].chapter;
      if (dir > 0) {
        const i = scenes.findIndex((s, k) => k > index && s.chapter !== cur);
        if (i >= 0) go(i);
      } else {
        let i = index;
        while (i > 0 && scenes[i - 1].chapter === cur) i--; // first scene of this chapter
        if (i === index && i > 0) {
          const before = scenes[i - 1].chapter;
          i--;
          while (i > 0 && scenes[i - 1].chapter === before) i--;
        }
        go(i);
      }
    }

    // ---------------------------------------------------------------- frame
    ctx.onFrame((frameDt) => {
      const dt = Math.max(0, Number(frameDt) || 0);
      if (pending) {
        pending.left -= dt;
        if (pending.left <= 0) {
          const { begin } = pending;
          pending = null;
          begin();
        }
        return true;
      }
      if (phase !== 'run' || index < 0) return false;
      sceneT += dt;
      for (let guard = scenes.length; guard >= 0; guard--) {
        const s = scenes[index];
        if (sceneT < s.duration_s) break;
        if (auto && !single && index < scenes.length - 1) {
          fireSteps(Infinity);
          enter(index + 1, { carry: sceneT - s.duration_s, age: dt });
        } else {
          if (!endAnnounced) {
            endAnnounced = true;
            fireSteps(Infinity);
            emit(index >= scenes.length - 1 && !single ? 'end' : 'hold');
            drawState();
          }
          break;
        }
      }
      fireSteps(sceneT);
      putCamera(cameraAt(sceneT), dt);
      drawTime();
      return true;
    });

    // A standing frame (start frame, end state, pause) is framed again when the window changes size.
    window.addEventListener('resize', () => {
      if (phase !== 'run' && lastSet && !userMoved) {
        putCamera(lastSet, 0);
        ctx.requestRender();
      }
    });

    ctx.onInteraction(() => {
      const first = !userMoved;
      userMoved = true;
      if (phase === 'run') pause(true);
      else if (first) drawState();
    });

    // ---------------------------------------------------------------- panel
    const slot = ctx.ui.slot('tour');
    slot.innerHTML = `
      <style>${STYLE}</style>
      <h2>Flight</h2>
      <div class="tour-state"><b data-t="state"></b><span data-t="count"></span></div>
      <div class="tour-title" data-t="title"></div>
      <div class="tour-chapter" data-t="chapter"></div>
      <div class="tour-time"><span data-t="left"></span><span data-t="total"></span></div>
      <div class="tour-bar">${scenes
        .map((s, i) => `<button class="tour-seg${i > 0 && s.chapter !== scenes[i - 1].chapter ? ' gap' : ''}" id="tour-scene-${esc(s.id)}" data-i="${i}" style="flex:${s.duration_s} 1 0" title="${esc(s.title || s.id)}" aria-label="Go to scene: ${esc(s.title || s.id)}"><i></i></button>`)
        .join('')}</div>
      <div class="tour-keys">
        <button id="tour-play" data-act="toggle" aria-label="Play or pause the flight"><kbd>Space</kbd> <span data-t="play">play</span></button>
        <button id="tour-prev" data-act="prev" aria-label="Previous scene"><kbd>←</kbd></button>
        <button id="tour-next" data-act="next" aria-label="Next scene"><kbd>→</kbd></button>
        <button id="tour-restart" data-act="restart" aria-label="Back to the first frame"><kbd>R</kbd> restart</button>
      </div>`;
    const el = Object.fromEntries([...slot.querySelectorAll('[data-t]')].map((n) => [n.dataset.t, n]));
    const segs = [...slot.querySelectorAll('.tour-seg')];
    const fills = segs.map((n) => n.firstElementChild);
    slot.querySelector('.tour-bar').addEventListener('click', (e) => {
      const b = e.target.closest('.tour-seg');
      if (!b) return;
      b.blur(); // keep the keyboard on the page, so Space does not press the button again
      go(Number(b.dataset.i));
    });
    slot.querySelector('.tour-keys').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-act]');
      if (!b) return;
      b.blur();
      ({ toggle, prev, next, restart })[b.dataset.act]();
    });
    let shownSecond = -1;

    function drawState() {
      let label = index >= 0 && userMoved ? 'Paused by hand, Space continues' : 'Paused';
      if (phase === 'idle') label = 'Ready';
      else if (phase === 'run' && holding()) label = index >= scenes.length - 1 && !single ? 'Finished' : 'Holding';
      else if (phase === 'run') label = 'Playing';
      el.state.textContent = label;
      el.play.textContent = phase === 'run' && !holding() ? 'pause' : 'play';
      el.count.textContent = index >= 0 ? `· scene ${index + 1} of ${scenes.length}` : `· ${scenes.length} scenes`;
    }

    function drawScene() {
      const s = scenes[index];
      el.title.textContent = s ? s.title || s.id : 'Space starts the flight';
      const ch = s && chapters.get(s.chapter);
      el.chapter.textContent = ch ? ch.title : '';
      segs.forEach((n, i) => n.classList.toggle('done', i < index));
      fills.forEach((n, i) => {
        if (i !== index) n.style.transform = '';
      });
      shownSecond = -1;
      drawState();
      drawTime();
    }

    function drawTime() {
      const s = scenes[index];
      if (!s) {
        el.left.textContent = '';
        el.total.innerHTML = `<b>${clock(0)}</b> / ${clock(total)}`;
        return;
      }
      const t = Math.min(sceneT, s.duration_s);
      fills[index].style.transform = `scaleX(${t / s.duration_s})`;
      const second = Math.floor(s._offset + t);
      if (second === shownSecond) return;
      shownSecond = second;
      el.left.textContent = `${clock(Math.ceil(s.duration_s - t))} left in scene`;
      el.total.innerHTML = `<b>${clock(second)}</b> / ${clock(total)}`;
    }

    drawScene();
    if (problems.length) ctx.ui.status('tour', `flight: ${problems.join('; ')}`, true);

    // ---------------------------------------------------------------- keys
    ctx.keys.on('space', toggle, 'Flight: play / pause');
    ctx.keys.on('right', next, 'Flight: next scene');
    ctx.keys.on('left', prev, 'Flight: previous scene');
    ctx.keys.on('r', restart, 'Flight: back to the first scene');
    ctx.keys.on('pagedown', () => chapterStep(1), 'Flight: next chapter');
    ctx.keys.on('pageup', () => chapterStep(-1), 'Flight: previous chapter');

    // ---------------------------------------------------------------- for the console, the film tool and tests
    const find = (id) => (typeof id === 'number' ? id : scenes.findIndex((s) => s.id === id));
    ctx.shared.tour = {
      scenes,
      total_s: total,
      log,
      play: () => (phase === 'run' && !holding() ? null : toggle()),
      pause: () => pause(),
      toggle,
      next,
      prev,
      restart,
      go: (id) => (find(id) >= 0 ? go(find(id)) : null),
      start: (id = 0, opts) => (find(id) >= 0 ? start(find(id), opts) : null),
      showEnd: (id) => (find(id) >= 0 ? showEnd(find(id)) : null),
      state: () => ({ phase, auto, single, holding: holding(), index, scene: index >= 0 ? scenes[index].id : null, scene_t: sceneT, total_t: index >= 0 ? scenes[index]._offset + Math.min(sceneT, scenes[index].duration_s) : 0 })
    };

    // ---------------------------------------------------------------- URL
    // ?scene=<id>          the scene in its end state
    // ?scene=<id>&play=1   plays this one scene, starting from the end of the scene before it
    // ?autoplay=1          the whole flight
    // ?lead=<seconds>      wait on the start frame before playing (default LEAD_S)
    const wanted = ctx.params.get('scene');
    const autoplay = ctx.params.get('autoplay') === '1';
    if (wanted || autoplay) {
      await ctx.allReady();
      const lead = ctx.params.has('lead') ? Math.max(0, Number(ctx.params.get('lead')) || 0) : LEAD_S;
      const i = wanted ? find(wanted) : 0;
      if (wanted && i < 0) ctx.ui.status('tour', `flight: no scene "${wanted}"`, true);
      else if (wanted && ctx.params.get('play') !== '1') showEnd(i);
      else start(i, { only: !!wanted, lead_s: lead });
    }
  }
};
