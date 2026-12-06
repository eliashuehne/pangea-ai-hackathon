// Helpers that turn a cell grid into the forms of E1: a smooth outline, a flat or stepped fill,
// hatch lines and a stipple. They use no deck.gl; the layers are assembled in the files next to this one.
// A grid is the object of core/io.js (width, height, west, north, dx, dy, metres).

export const OUTLINE_LEVEL = 0.4; // an outline follows this level of the smoothed cell mask; single isolated cells drop out

/** Binomial blur of a cell field. NaN counts as 0. */
export function blur(src, W, H, passes = 1) {
  const a = new Float32Array(W * H);
  for (let i = 0; i < a.length; i++) a[i] = src[i] > 0 ? src[i] : 0;
  const b = new Float32Array(W * H);
  for (let p = 0; p < passes; p++) {
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = y * W + x;
        b[i] = ((x > 0 ? a[i - 1] : a[i]) + 2 * a[i] + (x < W - 1 ? a[i + 1] : a[i])) / 4;
      }
    }
    for (let y = 0; y < H; y++) {
      for (let x = 0; x < W; x++) {
        const i = y * W + x;
        a[i] = ((y > 0 ? b[i - W] : b[i]) + 2 * b[i] + (y < H - 1 ? b[i + W] : b[i])) / 4;
      }
    }
  }
  return a;
}

/** Bilinear sampler of a cell field in cell coordinates (0 = centre of the first cell). 0 outside. */
export function sampler(f, W, H) {
  return (fx, fy) => {
    const x0 = Math.floor(fx);
    const y0 = Math.floor(fy);
    const tx = fx - x0;
    const ty = fy - y0;
    const v = (x, y) => (x < 0 || y < 0 || x >= W || y >= H ? 0 : f[y * W + x]);
    return (v(x0, y0) * (1 - tx) + v(x0 + 1, y0) * tx) * (1 - ty) + (v(x0, y0 + 1) * (1 - tx) + v(x0 + 1, y0 + 1) * tx) * ty;
  };
}

/** Marching squares: line segments where the field crosses `level`, as [{a: [lon, lat], b: [lon, lat]}]. */
export function contour(f, g, level = OUTLINE_LEVEL) {
  const { width: W, height: H } = g;
  const out = [];
  const v = (x, y) => (x < 0 || y < 0 || x >= W || y >= H ? 0 : f[y * W + x]);
  const lon = (x) => g.west + (x + 0.5) * g.dx;
  const lat = (y) => g.north - (y + 0.5) * g.dy;
  for (let y = -1; y < H; y++) {
    for (let x = -1; x < W; x++) {
      const a = v(x, y);
      const b = v(x + 1, y);
      const c = v(x + 1, y + 1);
      const d = v(x, y + 1);
      const idx = (a >= level ? 8 : 0) | (b >= level ? 4 : 0) | (c >= level ? 2 : 0) | (d >= level ? 1 : 0);
      if (idx === 0 || idx === 15) continue;
      const t = (p, q) => (level - p) / (q - p);
      const top = () => [lon(x + t(a, b)), lat(y)];
      const right = () => [lon(x + 1), lat(y + t(b, c))];
      const bottom = () => [lon(x + t(d, c)), lat(y + 1)];
      const left = () => [lon(x), lat(y + t(a, d))];
      const seg = (p, q) => out.push({ a: p, b: q });
      switch (idx) {
        case 1: case 14: seg(left(), bottom()); break;
        case 2: case 13: seg(bottom(), right()); break;
        case 3: case 12: seg(left(), right()); break;
        case 4: case 11: seg(top(), right()); break;
        case 5: seg(left(), top()); seg(bottom(), right()); break;
        case 6: case 9: seg(top(), bottom()); break;
        case 7: case 8: seg(left(), top()); break;
        case 10: seg(left(), bottom()); seg(top(), right()); break;
        default: break;
      }
    }
  }
  return out;
}

/**
 * Paints a canvas over a grid, `scale` pixels per cell side. fn(fx, fy, out) writes out[0..3]
 * (rgba 0..255); fx, fy are cell coordinates for sampler(). Returns {image, bounds} for a BitmapLayer.
 */
export function paint(g, scale, fn) {
  const W = g.width * scale;
  const H = g.height * scale;
  const cv = document.createElement('canvas');
  cv.width = W;
  cv.height = H;
  const c2 = cv.getContext('2d');
  const img = c2.createImageData(W, H);
  const d = img.data;
  const out = [0, 0, 0, 0];
  for (let py = 0; py < H; py++) {
    const fy = (py + 0.5) / scale - 0.5;
    for (let px = 0; px < W; px++) {
      out[3] = 0;
      fn((px + 0.5) / scale - 0.5, fy, out);
      if (out[3] > 0) {
        const k = (py * W + px) * 4;
        d[k] = out[0];
        d[k + 1] = out[1];
        d[k + 2] = out[2];
        d[k + 3] = out[3];
      }
    }
  }
  c2.putImageData(img, 0, 0);
  return { image: cv, bounds: [g.west, g.north - g.height * g.dy, g.west + g.width * g.dx, g.north] };
}

/** Smooth 0..1 step around the outline level. */
const inside = (v, level = OUTLINE_LEVEL, soft = 0.06) => (v <= level - soft ? 0 : v >= level + soft ? 1 : (v - (level - soft)) / (2 * soft));

/** A zone as one flat colour inside its outline. The layer sets the opacity. */
export function paintFlat(g, scale, mask, color) {
  const m = sampler(mask, g.width, g.height);
  return paint(g, scale, (fx, fy, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    out[0] = color[0];
    out[1] = color[1];
    out[2] = color[2];
    out[3] = 255 * a;
  });
}

/** A zone in steps of a second field (water depth): colours[k] where value < breaks[k], the last colour above. */
export function paintSteps(g, scale, mask, value, colors, breaks) {
  const m = sampler(mask, g.width, g.height);
  const v = sampler(value, g.width, g.height);
  return paint(g, scale, (fx, fy, out) => {
    const a = inside(m(fx, fy));
    if (a <= 0) return;
    const x = v(fx, fy);
    let k = 0;
    while (k < breaks.length && x >= breaks[k]) k++;
    const c = colors[k];
    out[0] = c[0];
    out[1] = c[1];
    out[2] = c[2];
    out[3] = 255 * a;
  });
}

/**
 * Hatch lines at 45 degrees inside a zone, `spacing` metres apart, cut into pieces of at most `piece`
 * metres so a reveal can run along them. Returns [{a: [lon, lat], b: [lon, lat]}].
 * Lines of a spacing also belong to every finer spacing that is a half of it, so sets nest.
 */
export function hatch(g, mask, spacing, piece = 140, level = OUTLINE_LEVEL) {
  const m = sampler(mask, g.width, g.height);
  const mx = g.metres.x;
  const my = g.metres.y;
  const Wm = g.width * mx;
  const Hm = g.height * my;
  const step = Math.min(mx, my) / 4;
  const lonLat = (X, Y) => [g.west + (X / mx) * g.dx, g.north - (Y / my) * g.dy];
  const out = [];
  const gap = spacing * Math.SQRT2;
  for (let c = gap; c < Wm + Hm; c += gap) {
    // points (t, c - t): east as t grows, north as t grows
    const t0 = Math.max(0, c - Hm);
    const t1 = Math.min(Wm, c);
    let start = null;
    for (let t = t0; t <= t1 + step; t += step) {
      const X = Math.min(t, t1);
      const Y = c - X;
      const on = t <= t1 && m(X / mx - 0.5, Y / my - 0.5) >= level;
      if (on && start === null) start = X;
      const long = start !== null && (X - start) * Math.SQRT2 >= piece;
      if (start !== null && (!on || long)) {
        if (X - start > step) out.push({ a: lonLat(start, c - start), b: lonLat(X, c - X) });
        start = on ? X : null;
      }
    }
  }
  return out;
}

/** A staggered lattice of points inside a zone, `spacing` metres apart. Returns [[lon, lat]]. */
export function lattice(g, mask, spacing, level = OUTLINE_LEVEL) {
  const m = sampler(mask, g.width, g.height);
  const mx = g.metres.x;
  const my = g.metres.y;
  const Wm = g.width * mx;
  const Hm = g.height * my;
  const rowH = spacing * 0.866;
  const out = [];
  let row = 0;
  for (let Y = rowH / 2; Y < Hm; Y += rowH, row++) {
    for (let X = (row & 1 ? spacing : spacing / 2); X < Wm; X += spacing) {
      if (m(X / mx - 0.5, Y / my - 0.5) >= level) out.push([g.west + (X / mx) * g.dx, g.north - (Y / my) * g.dy]);
    }
  }
  return out;
}

/**
 * Joins the segments of contour() into continuous lines. Two neighbouring cells compute the point on
 * their shared edge from the same two values, so the ends match exactly. Returns [[[lon, lat], ...], ...].
 */
export function chain(segs) {
  const key = (p) => `${p[0].toFixed(7)},${p[1].toFixed(7)}`;
  const ends = new Map();
  segs.forEach((s, i) => {
    for (const p of [s.a, s.b]) {
      const k = key(p);
      const list = ends.get(k);
      if (list) list.push(i);
      else ends.set(k, [i]);
    }
  });
  const used = new Uint8Array(segs.length);
  const paths = [];
  for (let i = 0; i < segs.length; i++) {
    if (used[i]) continue;
    used[i] = 1;
    const head = [segs[i].a]; // grows backwards, reversed at the end
    const tail = [segs[i].b];
    for (const side of [tail, head]) {
      for (;;) {
        const tip = side[side.length - 1];
        const k = key(tip);
        let next = -1;
        for (const j of ends.get(k) || []) {
          if (!used[j]) {
            next = j;
            break;
          }
        }
        if (next < 0) break;
        used[next] = 1;
        side.push(key(segs[next].a) === k ? segs[next].b : segs[next].a);
      }
    }
    paths.push(head.reverse().concat(tail));
  }
  return paths;
}
