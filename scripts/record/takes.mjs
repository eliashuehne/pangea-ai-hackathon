// Records a list of takes of the twin one after the other, frame by frame in true time, for a night of
// recording. Every take becomes an MP4 with a poster and a film strip, and review.html lists them all.
//
// usage: node scripts/record/takes.mjs <takes.json> <out dir> [--only id,id] [--base URL] [--size WxH]
//                                      [--shard i/n] [--redo]
//
// A take is either a score (kind "score": camera keys, switches, playback values and sun, played by
// scripts/record/score.js on the page clock) or a scene of a flight list (kind "tour": the address opens
// ?tour=<list>&shot=<scene> and the flight plays it). The clock works as in steprec.mjs: time stands still
// and moves on by 1/60 s per picture, so a heavy page still records at true speed.
// Takes that already have an MP4 in the out dir are skipped, so a run can be started again after a stop.
import { createRequire } from 'module';
import { spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');

const argv = process.argv.slice(2);
const opt = (name, def) => { const i = argv.indexOf(`--${name}`); return i >= 0 ? argv[i + 1] : def; };
const flag = (name) => argv.includes(`--${name}`);
const [takesFile, outDir] = argv.filter((a, i) => !a.startsWith('--') && !(i > 0 && argv[i - 1].startsWith('--') && !['--redo'].includes(argv[i - 1])));
const BASE = opt('base', 'http://127.0.0.1:4411');
const [W, H] = opt('size', '1920x1080').split('x').map(Number);
const FPS = 60;
const only = opt('only', '') ? new Set(opt('only').split(',')) : null;
const [shard, shards] = opt('shard', '0/1').split('/').map(Number);
const here = path.dirname(new URL(import.meta.url).pathname);
const SCORE = fs.readFileSync(path.join(here, 'score.js'), 'utf8');
const SETTINGS = JSON.parse(fs.readFileSync(path.join(here, 'view-settings.json'), 'utf8'));
const doc = JSON.parse(fs.readFileSync(takesFile, 'utf8'));
const takes = doc.takes.filter((t, i) => (only ? only.has(t.id) : !t.skip) && i % shards === shard);
fs.mkdirSync(outDir, { recursive: true });
const manifest = path.join(outDir, 'manifest.jsonl');
const log = (o) => { const line = JSON.stringify({ at: new Date().toISOString(), ...o }); console.log(line); fs.appendFileSync(path.join(outDir, 'run.log'), line + '\n'); };

function urlOf(t) {
  const q = new URLSearchParams({ look: 'model', ui: '0', caption: '0', time: t.time || 'day', ...(t.params || {}) });
  if (t.kind === 'tour') { q.set('tour', t.list || 'takes'); q.set('shot', t.scene); q.set('lead', String(t.lead_s ?? 2.5)); }
  return `${BASE}/projects/${t.project || 'valencia'}/twin?${q}`;
}

async function record(t, browser) {
  const frames = path.join(outDir, `${t.id}_frames`);
  fs.rmSync(frames, { recursive: true, force: true });
  fs.mkdirSync(frames, { recursive: true });
  const page = await browser.newPage();
  await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
  const errors = [];
  page.on('pageerror', (e) => errors.push(String(e).slice(0, 200)));
  const settings = { ...SETTINGS, ...(t.view_settings || {}) };
  await page.evaluateOnNewDocument((key, value) => { try { localStorage.setItem(key, value); } catch {} }, `twin-view:2:${t.project || 'valencia'}`, JSON.stringify(settings));
  await page.evaluateOnNewDocument(() => {
    const realNow = performance.now.bind(performance), realDate = Date.now.bind(Date);
    const st = window.setTimeout.bind(window), ct = window.clearTimeout.bind(window);
    const si = window.setInterval.bind(window), ci = window.clearInterval.bind(window);
    const raf = window.requestAnimationFrame.bind(window);
    let frozen = false, vt = 0, v0 = 0, d0 = 0, seq = 2e9;
    const timers = new Map();
    performance.now = () => (frozen ? vt : realNow());
    Date.now = () => (frozen ? Math.round(d0 + (vt - v0)) : realDate());
    window.requestAnimationFrame = (cb) => raf(() => cb(performance.now()));
    window.setTimeout = (fn, d = 0, ...a) => { if (!frozen) return st(fn, d, ...a); const id = seq++; timers.set(id, { at: vt + (+d || 0), fn, a }); return id; };
    window.setInterval = (fn, d = 0, ...a) => { if (!frozen) return si(fn, d, ...a); const id = seq++; timers.set(id, { at: vt + (+d || 0), every: Math.max(1, +d || 0), fn, a }); return id; };
    window.clearTimeout = (id) => { if (!timers.delete(id)) ct(id); };
    window.clearInterval = (id) => { if (!timers.delete(id)) ci(id); };
    window.__vt = {
      raf,
      freeze() { if (frozen) return; vt = v0 = realNow(); d0 = realDate(); frozen = true; },
      advance(ms) {
        if (!frozen) return;
        vt += ms;
        for (const [id, x] of [...timers]) if (x.at <= vt) { if (x.every) x.at += x.every; else timers.delete(id); try { typeof x.fn === 'function' && x.fn(...x.a); } catch (e) { console.error(e); } }
        for (const a of document.getAnimations()) { try { if (a.playState === 'running') a.pause(); a.currentTime = (a.currentTime || 0) + ms; } catch {} }
      },
      ticks: (n) => new Promise((r) => { let k = 0; const f = () => (++k >= n ? r(true) : raf(f)); raf(f); }),
    };
  });
  const url = urlOf(t);
  const t0 = Date.now();
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
  await page.waitForSelector('body[data-ready="1"]', { timeout: 240000 });
  await page.evaluate(() => window.__vt.freeze());
  const step = async (ms) => { await page.evaluate((ms) => window.__vt.advance(ms), ms); await page.evaluate(() => window.__vt.ticks(4)); };
  // settle: a few frames on a still clock so shadows and late meshes are built before the take
  for (let i = 0; i < 12; i++) await step(0);
  if (t.kind !== 'tour') {
    await page.evaluate(`window.__take = ${JSON.stringify(t)};`);
    const ok = await page.evaluate(SCORE);
    if (!ok) throw new Error('score did not start (window.twin missing?)');
  }
  // pre-roll: the first part of the take runs without pictures, so a switch set at the start has settled
  const pre = Math.round((t.preroll_s ?? 0.4) * FPS);
  for (let i = 0; i < pre; i++) await step(1000 / FPS);
  const cdp = await page.createCDPSession();
  const total = Math.round(t.duration_s * FPS);
  const t1 = Date.now();
  for (let n = 0; n < total; n++) {
    await step(1000 / FPS);
    const r = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 93 });
    fs.writeFileSync(path.join(frames, String(n).padStart(6, '0') + '.jpg'), Buffer.from(r.data, 'base64'));
  }
  const capture_s = (Date.now() - t1) / 1000;
  await page.close();
  const out = path.join(outDir, `${t.id}.mp4`);
  const enc = spawnSync('ffmpeg', ['-loglevel', 'error', '-y', '-framerate', String(FPS), '-i', path.join(frames, '%06d.jpg'), '-c:v', 'libx264', '-crf', '16', '-preset', 'slow', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', `${out}.part.mp4`], { encoding: 'utf8' });
  if (enc.status !== 0) throw new Error('ffmpeg: ' + enc.stderr.slice(-300));
  fs.renameSync(`${out}.part.mp4`, out);
  // poster (the frame in the middle) and a strip of six frames for the review page
  const pick = (k) => path.join(frames, String(Math.min(total - 1, Math.max(0, k))).padStart(6, '0') + '.jpg');
  spawnSync('ffmpeg', ['-loglevel', 'error', '-y', '-i', pick(Math.round(total * 0.5)), '-vf', 'scale=960:-1', path.join(outDir, `${t.id}.jpg`)]);
  const strip = [0, 0.2, 0.4, 0.6, 0.8, 1].map((u) => pick(Math.round((total - 1) * u)));
  spawnSync('ffmpeg', ['-loglevel', 'error', '-y', ...strip.flatMap((f) => ['-i', f]), '-filter_complex', strip.map((_, i) => `[${i}:v]scale=320:-1[s${i}]`).join(';') + ';' + strip.map((_, i) => `[s${i}]`).join('') + `hstack=inputs=${strip.length}`, path.join(outDir, `${t.id}_strip.jpg`)]);
  if (!flag('keep-frames')) fs.rmSync(frames, { recursive: true, force: true });
  return { url, load_s: +((t1 - t0) / 1000).toFixed(1), capture_s: +capture_s.toFixed(1), per_frame_ms: Math.round((capture_s * 1000) / total), errors: errors.slice(0, 3) };
}

const launch = () => puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, protocolTimeout: 600000, args: ['--hide-scrollbars', '--force-device-scale-factor=1', '--ignore-gpu-blocklist'] });
let browser = await launch();
log({ event: 'start', takes: takes.map((t) => t.id), shard: `${shard}/${shards}` });
for (const t of takes) {
  const out = path.join(outDir, `${t.id}.mp4`);
  if (fs.existsSync(out) && !flag('redo')) { log({ event: 'skip', id: t.id, why: 'exists' }); continue; }
  let done = false;
  for (let attempt = 1; attempt <= 2 && !done; attempt++) {
    const a = Date.now();
    try {
      log({ event: 'take', id: t.id, attempt, film_s: t.duration_s });
      const r = await record(t, browser);
      fs.appendFileSync(manifest, JSON.stringify({ id: t.id, done_at: new Date().toISOString(), wall_s: Math.round((Date.now() - a) / 1000), ...r }) + '\n');
      log({ event: 'done', id: t.id, wall_s: Math.round((Date.now() - a) / 1000), per_frame_ms: r.per_frame_ms, errors: r.errors });
      done = true;
    } catch (e) {
      log({ event: 'fail', id: t.id, attempt, error: String(e).slice(0, 300) });
      try { await browser.close(); } catch {}
      browser = await launch();
    }
  }
  spawnSync(process.execPath, [path.join(here, 'review.mjs'), takesFile, outDir], { stdio: 'inherit' });
}
await browser.close();
log({ event: 'end', shard: `${shard}/${shards}` });
