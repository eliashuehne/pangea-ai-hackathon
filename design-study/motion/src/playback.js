// Reads the playback data of a motion score (twin/motion/playback.json) and answers, for any
// time t in seconds: where the camera stands and looks, which transition is running, the state of
// every layer and the caption. No dependency on three.js, React or a scene.
//
// The camera moves in runs: stretches without a cut. Inside a run the position and the target
// follow a Hermite spline through the samples of the run, so the speed is continuous. Across a cut
// nothing is interpolated.

const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

/** Hermite spline through rows {t, [field]: [a, b, c]}; the tangent at a row is the slope between its neighbours. */
function along(rows, field, t) {
  const n = rows.length;
  if (n === 1) return rows[0][field].slice();
  let k = 0;
  while (k < n - 2 && t > rows[k + 1].t) k++;
  const a = rows[k];
  const b = rows[k + 1];
  const h = b.t - a.t;
  const u = h > 0 ? clamp((t - a.t) / h, 0, 1) : 0;
  const u2 = u * u;
  const u3 = u2 * u;
  const slope = (j, c) => {
    const lo = Math.max(0, j - 1);
    const hi = Math.min(n - 1, j + 1);
    const dt = rows[hi].t - rows[lo].t;
    return dt > 0 ? (rows[hi][field][c] - rows[lo][field][c]) / dt : 0;
  };
  return [0, 1, 2].map((c) => (2 * u3 - 3 * u2 + 1) * a[field][c] + (u3 - 2 * u2 + u) * slope(k, c) * h + (-2 * u3 + 3 * u2) * b[field][c] + (u3 - u2) * slope(k + 1, c) * h);
}

/**
 * @param file  the parsed playback.json
 * @param id    the id of a score, for example 'B2'
 */
export function createPlayback(file, id) {
  const score = file && file.scores && file.scores[id];
  if (!score) throw new Error(`playback: no score "${id}"`);
  const runs = score.runs;
  const grid = score.samples;
  const step = file.sample_s || 0.25;
  const baseFov = file.fov_vertical_deg;
  const baseLens = file.focal_length_mm_full_frame;

  const runIndexAt = (t) => {
    let i = 0;
    while (i < runs.length - 1 && t >= runs[i].to_s) i++;
    return i;
  };

  /**
   * Camera at time t.
   * position and target are [longitude, latitude, height in metres].
   * With lens false the camera keeps the perspective of a map view even where a run names a lens.
   */
  function cameraAt(t, { lens = true } = {}) {
    const tt = clamp(t, 0, score.duration_s);
    const run = runIndexAt(tt);
    const r = runs[run];
    let position = along(r.samples, 'position', tt);
    const target = along(r.samples, 'target', tt);
    let fov = r.fov_vertical_deg || baseFov;
    let lensMm = r.lens_mm || baseLens;
    if (!lens && r.lens_mm) {
      // back to the map view: same target, distance scaled to the base focal length (metres, small area)
      const k = baseLens / r.lens_mm;
      position = position.map((v, c) => target[c] + (v - target[c]) * k);
      fov = baseFov;
      lensMm = baseLens;
    }
    return { position, target, fov_vertical_deg: fov, lens_mm: lensMm, focus: r.focus || null, run };
  }

  /** A dissolve that is running at time t, or null. progress goes from 0 (old picture) to 1 (new picture). */
  function transitionAt(t) {
    const run = runIndexAt(t);
    const r = runs[run];
    if (r.in === 'dissolve' && r.in_s > 0 && t >= r.from_s && t < r.from_s + r.in_s) return { type: 'dissolve', run, progress: (t - r.from_s) / r.in_s };
    return null;
  }

  /** The next dissolve after time t: { at_s, in_s } or null. A renderer keeps the outgoing picture shortly before it. */
  function nextDissolve(t) {
    const r = runs.find((x) => x.in === 'dissolve' && x.from_s > t);
    return r ? { at_s: r.from_s, in_s: r.in_s } : null;
  }

  /** Value of every layer track from 0 to 1 at time t (linear between the grid samples). */
  function layersAt(t) {
    const x = clamp(t, 0, score.duration_s) / step;
    const i = Math.min(grid.length - 1, Math.floor(x));
    const j = Math.min(grid.length - 1, i + 1);
    const u = x - i;
    const out = {};
    for (const key of Object.keys(grid[i].layers)) out[key] = grid[i].layers[key] + (grid[j].layers[key] - grid[i].layers[key]) * u;
    return out;
  }

  /** The caption shown at time t: { scene, step, number_share } or null. */
  function captionAt(t) {
    const i = Math.min(grid.length - 1, Math.max(0, Math.floor(clamp(t, 0, score.duration_s) / step)));
    return grid[i].caption || null;
  }

  return { id, title: score.title, duration_s: score.duration_s, runs, runIndexAt, cameraAt, transitionAt, nextDissolve, layersAt, captionAt };
}
