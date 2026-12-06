(() => {
  if (window.__bridge) return true;
  const B = (window.__bridge = { n: 0, max: 0, sum: 0, samples: [], sync: [], syncMax: 0, h0: null, h1: null, under: null, p0: null, u0: null, e0: null, clock: [] });
  const R0 = () => Math.hypot(innerWidth, innerHeight) / 2;
  // Offset between two views at the frame edge, CSS px (shift plus turn plus zoom plus tilt, an upper estimate).
  const apart = (a, b) => {
    const lat = (a.latitude * Math.PI) / 180;
    const mpp = (40075016.686 * Math.cos(lat)) / (512 * 2 ** a.zoom);
    const dx = ((a.longitude - b.longitude) * 111319.49 * Math.cos(lat)) / mpp;
    const dy = ((a.latitude - b.latitude) * 111319.49) / mpp;
    let db = Math.abs(a.bearing - b.bearing) % 360;
    if (db > 180) db = 360 - db;
    return Math.hypot(dx, dy) + ((db * Math.PI) / 180) * R0() + Math.abs(2 ** (a.zoom - b.zoom) - 1) * R0() + ((Math.abs(a.pitch - b.pitch) * Math.PI) / 180) * 1.5 * innerHeight;
  };
  addEventListener('message', (e) => {
    const d = e.data;
    if (!d || d.type !== 'twin-under-frame') return;
    if (B.u0 === null) { B.u0 = d.now; B.e0 = d.elapsed; B.p0 = performance.now(); }
    B.under = d;
    // This message was sent while the page under the canvas drew its frame. In that same frame deck.gl drew
    // the camera that was set one frame earlier (h1). Their difference is what was apart on screen.
    if (B.h1) { const o = apart(B.h1, d.view); if (B.sync.length < 40000) B.sync.push(+o.toFixed(2)); if (o > B.syncMax) B.syncMax = o; B.syncLast = o; }
  });
  const box = document.createElement('div');
  box.id = '__bridge_clock';
  box.style.cssText = 'position:fixed;left:16px;top:16px;z-index:99999;background:rgba(255,255,255,0.94);color:#111;font:600 22px/1.3 ui-monospace,Menlo,monospace;padding:8px 12px;border-radius:8px;white-space:pre';
  document.body.appendChild(box);
  const tick = () => {
    const v = window.twin.view.get();
    B.h1 = B.h0;
    B.h0 = { ...v };
    const u = B.under;
    if (u) {
      const lat = (v.latitude * Math.PI) / 180;
      const mpp = (40075016.686 * Math.cos(lat)) / (512 * 2 ** v.zoom);
      const dx = ((v.longitude - u.view.longitude) * 111319.49 * Math.cos(lat)) / mpp;
      const dy = ((v.latitude - u.view.latitude) * 111319.49) / mpp;
      const R = Math.hypot(innerWidth, innerHeight) / 2;
      let db = Math.abs(v.bearing - u.view.bearing) % 360;
      if (db > 180) db = 360 - db;
      const rot = ((db * Math.PI) / 180) * R;
      const zoom = Math.abs(2 ** (v.zoom - u.view.zoom) - 1) * R;
      const pitch = ((Math.abs(v.pitch - u.view.pitch) * Math.PI) / 180) * 1.5 * innerHeight;
      const off = Math.hypot(dx, dy) + rot + zoom + pitch; // upper estimate of the offset at the frame edge, CSS px
      B.n++;
      B.sum += off;
      B.last = off;
      if (off > B.max) B.max = off;
      if (B.samples.length < 40000) B.samples.push(+off.toFixed(2));
      const P = (performance.now() - B.p0) / 1000;
      const U = (u.now - B.u0) / 1000;
      const E = u.elapsed - B.e0;
      B.P = P; B.U = U; B.E = E;
      box.textContent = `P ${P.toFixed(2)} s   parent page clock\nU ${U.toFixed(2)} s   page under the canvas\nE ${E.toFixed(2)} s   its three.js clock\non screen apart ${(B.syncLast || 0).toFixed(1)} px   max ${B.syncMax.toFixed(1)} px`;
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  return true;
})()
