// Package 4: the flight and the presenter mode.
// This is the walking skeleton: scenes from twin/tour/tour.json, played with the keyboard.
// Contract: twin/README.md.
//
// Scene: { id, title, caption, duration_s, move_s, linear, view: {longitude, latitude, zoom, pitch, bearing},
//          set: { mode, on: {river, coast, fire, heat} } }
// URL: ?scene=<id> opens one scene in its end state, ?autoplay=1 starts the flight.

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export default {
  async init(ctx) {
    const data = await ctx.optionalJson('twin/tour/tour.json', { scenes: [] });
    const scenes = (data && data.scenes) || [];
    const slot = ctx.ui.slot('tour');
    let index = -1;
    let playing = false;
    let elapsed = 0;

    function draw() {
      const s = scenes[index];
      slot.innerHTML = `
        <h2>Flight</h2>
        <div class="legend-block"><b>${playing ? 'Playing' : 'Paused'}</b> ${s ? `· ${index + 1} / ${scenes.length} · ${esc(s.title || s.id)}` : `· ${scenes.length} scenes`}<br>
        <kbd>Space</kbd> play / pause &nbsp; <kbd>←</kbd> <kbd>→</kbd> scene &nbsp; <kbd>R</kbd> restart</div>`;
    }

    function go(i, { instant = false } = {}) {
      if (!scenes.length) return;
      index = Math.max(0, Math.min(scenes.length - 1, i));
      const s = scenes[index];
      elapsed = 0;
      if (s.set) ctx.set(s.set, { instant });
      if (s.view) {
        if (instant) ctx.view.set(s.view);
        else ctx.view.flyTo(s.view, { duration_s: s.move_s ?? 4, linear: !!s.linear });
      }
      ctx.ui.caption(s.caption ? esc(s.caption) : null);
      draw();
    }

    ctx.onFrame((dt) => {
      if (!playing || index < 0) return false;
      elapsed += dt;
      if (elapsed >= (scenes[index].duration_s ?? 8)) {
        if (index < scenes.length - 1) go(index + 1);
        else {
          playing = false;
          draw();
        }
      }
      return false;
    });

    ctx.keys.on('space', () => {
      playing = !playing;
      if (playing && (index < 0 || index === scenes.length - 1)) go(0);
      draw();
    }, 'Flight: play / pause');
    ctx.keys.on('right', () => go(index + 1), 'Flight: next scene');
    ctx.keys.on('left', () => go(index - 1), 'Flight: previous scene');
    ctx.keys.on('r', () => {
      playing = false;
      go(0);
    }, 'Flight: back to the first scene');

    draw();

    const wanted = ctx.params.get('scene');
    if (wanted) {
      await ctx.allReady();
      const i = scenes.findIndex((s) => s.id === wanted);
      if (i >= 0) go(i, { instant: true });
    }
    if (ctx.params.get('autoplay') === '1') {
      await ctx.allReady();
      playing = true;
      go(0);
    }
  }
};
