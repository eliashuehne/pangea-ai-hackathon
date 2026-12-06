// The score of one take, played in the page on the page clock (scripts/record/takes.mjs puts the take
// definition on window.__take before this file runs). It sets the camera, the switches, the playback
// values and the sun for every frame from the take's own time, so a take gives the same pictures every time.
//
//   camera  [{ t, view: [lon, lat, zoom, pitch, bearing] }, ...]  every segment eases in and out
//           (smootherstep), so two equal keys hold the camera still and every move starts and ends at rest
//   start   a TwinPatch set at once before the first picture ({ mode, on, all })
//   tracks  { <switch id> | "plan": [[t, value], ...] }  playback values; between two points the value
//           eases in and out; "ease": { <id>: "linear" | "cubic" } changes that
//   steps   [{ t, set: TwinPatch | { all: true } }]
//   sun     [[t, elevation, azimuth], ...]  moves the sun (window.twin.shared.sun), colours stay
(() => {
  const T = window.__take;
  const tw = window.twin;
  if (!T || !tw) return false;
  const clamp01 = (u) => (u < 0 ? 0 : u > 1 ? 1 : u);
  const smoother = (u) => { u = clamp01(u); return u * u * u * (u * (u * 6 - 15) + 10); };
  const EASE = { smooth: smoother, linear: clamp01, cubic: (u) => Math.pow(clamp01(u), 3) };
  const lerp = (a, b, u) => a + (b - a) * u;
  const keys = (T.camera || []).slice().sort((a, b) => a.t - b.t);
  const camAt = (t) => {
    if (!keys.length) return null;
    if (t <= keys[0].t) return keys[0].view;
    for (let i = 0; i < keys.length - 1; i++) {
      const a = keys[i], b = keys[i + 1];
      if (t <= b.t) { const u = smoother((t - a.t) / Math.max(1e-6, b.t - a.t)); return a.view.map((x, j) => lerp(x, b.view[j], u)); }
    }
    return keys[keys.length - 1].view;
  };
  const valueAt = (points, t, ease) => {
    if (t <= points[0][0]) return points[0][1];
    for (let i = 0; i < points.length - 1; i++) {
      const a = points[i], b = points[i + 1];
      if (t <= b[0]) return lerp(a[1], b[1], ease((t - a[0]) / Math.max(1e-6, b[0] - a[0])));
    }
    return points[points.length - 1][1];
  };
  const sunAt = (t) => {
    const s = T.sun;
    if (!s || !s.length) return undefined;
    if (t <= s[0][0]) return { elevation: s[0][1], azimuth: s[0][2] };
    for (let i = 0; i < s.length - 1; i++) {
      const a = s[i], b = s[i + 1];
      if (t <= b[0]) { const u = clamp01((t - a[0]) / Math.max(1e-6, b[0] - a[0])); return { elevation: lerp(a[1], b[1], u), azimuth: lerp(a[2], b[2], u) }; }
    }
    const z = s[s.length - 1];
    return { elevation: z[1], azimuth: z[2] };
  };
  const apply = (patch, instant) => {
    if (!patch) return;
    const { all, ...rest } = patch;
    if (all !== undefined) tw.allWorstCases(!!all);
    tw.set(rest, { instant: !!instant });
  };
  const view = (v) => v && tw.view.set({ longitude: v[0], latitude: v[1], zoom: v[2], pitch: v[3], bearing: v[4] });
  const tracks = Object.entries(T.tracks || {});
  const easeOf = (id) => EASE[(T.ease || {})[id] || 'smooth'] || smoother;
  const frame = (t) => {
    view(camAt(t));
    const sun = sunAt(t);
    if (sun) tw.shared.sun = sun;
    if (!tracks.length) return;
    const progress = {};
    let plan;
    for (const [id, points] of tracks) {
      const v = valueAt(points, t, easeOf(id));
      if (id === 'plan') plan = v;
      else progress[id] = id === 'river' && T.night_flood && typeof tw.shared.nightFlood === 'function' ? tw.shared.nightFlood(v) : v;
    }
    tw.set(plan === undefined ? { progress } : { progress, plan });
  };
  apply(T.start, true);
  const steps = (T.steps || []).slice().sort((a, b) => a.t - b.t);
  let next = 0;
  const t0 = performance.now();
  frame(0);
  const tick = () => {
    const t = (performance.now() - t0) / 1000;
    while (next < steps.length && steps[next].t <= t) apply(steps[next++].set, false);
    frame(t);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  window.__takeTime = () => (performance.now() - t0) / 1000;
  return true;
})()
