// A camera path and state changes on the page clock, for a test clip of the three.js twin.
// Runs in the page; it uses window.twin (web/src/twin/core/expose.ts).
(() => {
  const K = [
    { t: 0, view: { longitude: -0.372, latitude: 39.462, zoom: 12.5, pitch: 48, bearing: -20 } },
    { t: 2, view: { longitude: -0.372, latitude: 39.462, zoom: 12.65, pitch: 48, bearing: -16 }, set: { on: { river: true } } },
    { t: 6.5, view: { longitude: -0.361, latitude: 39.467, zoom: 14.6, pitch: 64, bearing: -30 } },
    { t: 8, view: { longitude: -0.361, latitude: 39.467, zoom: 14.6, pitch: 64, bearing: -27 }, set: { mode: 'plan' } },
    { t: 13, view: { longitude: -0.366, latitude: 39.466, zoom: 13.9, pitch: 58, bearing: -12 } }
  ];
  const t0 = performance.now();
  let fired = -1;
  const ease = (x) => x * x * (3 - 2 * x);
  const tick = () => {
    const t = (performance.now() - t0) / 1000;
    let i = 0;
    while (i < K.length - 1 && t >= K[i + 1].t) i++;
    for (let k = fired + 1; k <= i; k++) {
      if (K[k].set) window.twin.set(K[k].set);
      fired = k;
    }
    const a = K[i];
    const b = K[Math.min(K.length - 1, i + 1)];
    const u = b.t > a.t ? ease(Math.min(1, Math.max(0, (t - a.t) / (b.t - a.t)))) : 1;
    const v = {};
    for (const key of Object.keys(a.view)) v[key] = a.view[key] + (b.view[key] - a.view[key]) * u;
    window.twin.view.set(v);
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  return true;
})()
