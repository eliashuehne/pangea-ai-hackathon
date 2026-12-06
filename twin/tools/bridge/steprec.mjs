// Frame-exact recording of a page that contains another page in a frame.
// The recorder owns the clock of every document: time stands still and moves on by 1/60 s per picture, in the
// parent and in the frame alike. How long a screenshot takes no longer matters, so the film keeps true time
// however heavy the page is. (demoreel's webrec slows the clock tenfold and needs a screenshot every 167 ms.)
// usage: node steprec.mjs <url> <out.mp4> <seconds> [WxH] [startWhen js] [measure.js]
import { createRequire } from 'module';
import { spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');
const [url, out, seconds = '6', size = '1920x1080', startWhen = '', measureFile = ''] = process.argv.slice(2);
const [W, H] = size.split('x').map(Number);
const FPS = 60;
const frames = out.replace(/\.mp4$/, '_frames');
fs.rmSync(frames, { recursive: true, force: true });
fs.mkdirSync(frames, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--hide-scrollbars', '--force-device-scale-factor=1'] });
const page = await browser.newPage();
await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
page.on('pageerror', (e) => console.log('pageerror', String(e).slice(0, 200)));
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
      for (const [id, t] of [...timers]) if (t.at <= vt) { if (t.every) t.at += t.every; else timers.delete(id); try { typeof t.fn === 'function' && t.fn(...t.a); } catch (e) { console.error(e); } }
      // CSS transitions and animations move by the same step
      for (const a of document.getAnimations()) { try { if (a.playState === 'running') a.pause(); a.currentTime = (a.currentTime || 0) + ms; } catch {} }
    },
    ticks: (n) => new Promise((r) => { let k = 0; const t = () => (++k >= n ? r(true) : raf(t)); raf(t); })
  };
});
const t0 = Date.now();
await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
await page.waitForSelector('body[data-ready="1"]', { timeout: 180000 });
const inAll = async (fn, ...args) => { for (const f of page.frames()) { try { await f.evaluate(fn, ...args); } catch {} } };
await inAll(() => window.__vt && window.__vt.freeze());
await page.waitForSelector('body[data-under="1"]', { timeout: 180000 });
await inAll(() => window.__vt && window.__vt.freeze()); // the frame, if it was created after the first call
if (measureFile) await page.evaluate(fs.readFileSync(measureFile, 'utf8'));
const step = async (ms) => { await inAll((ms) => window.__vt && window.__vt.advance(ms), ms); await page.evaluate(() => window.__vt.ticks(4)); };
console.log(JSON.stringify({ loaded_s: +((Date.now() - t0) / 1000).toFixed(1), frames_in_page: page.frames().length }));
// run forward without pictures until the take begins
let skipped = 0;
if (startWhen) while (skipped < 600 && !(await page.evaluate(startWhen))) { await step(50); skipped++; }
const cdp = await page.createCDPSession();
const total = Math.round(+seconds * FPS);
const t1 = Date.now();
const log = [];
const atShot = [];
let tStep = 0, tShot = 0;
for (let n = 0; n < total; n++) {
  const a = Date.now();
  await step(1000 / FPS);
  const b = Date.now();
  const r = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 92, optimizeForSpeed: process.env.STEPREC_FAST === '1' });
  tStep += b - a;
  tShot += Date.now() - b;
  const last = await page.evaluate(() => (window.__bridge ? window.__bridge.last : null));
  if (last != null) atShot.push(last);
  fs.writeFileSync(path.join(frames, String(n).padStart(6, '0') + '.jpg'), Buffer.from(r.data, 'base64'));
  if (n % 60 === 0 || n === total - 1) log.push(await page.evaluate((n) => { const B = window.__bridge; return B ? { frame: n, P: +B.P.toFixed(3), U: +B.U.toFixed(3), E: +B.E.toFixed(3), max_px: +B.max.toFixed(1) } : { frame: n }; }, n));
}
const capture_s = (Date.now() - t1) / 1000;
const stats = await page.evaluate(() => { const B = window.__bridge; if (!B) return null; const s = [...B.samples].sort((a, b) => a - b); return { n: s.length, mean: +(s.reduce((a, b) => a + b, 0) / Math.max(1, s.length)).toFixed(2), p95: s.length ? s[Math.floor(0.95 * s.length)] : 0, max: +B.max.toFixed(1) }; });
await browser.close();
const r = spawnSync('ffmpeg', ['-loglevel', 'error', '-y', '-framerate', String(FPS), '-i', path.join(frames, '%06d.jpg'), '-c:v', 'libx264', '-crf', '17', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', out], { encoding: 'utf8' });
if (r.status !== 0) { console.log(r.stderr.slice(-600)); process.exit(1); }
console.log(JSON.stringify({ out, film_s: total / FPS, frames: total, skipped_steps: skipped, capture_s: +capture_s.toFixed(1), per_frame_ms: Math.round((capture_s * 1000) / total), step_ms: Math.round(tStep / total), screenshot_ms: Math.round(tShot / total), clocks: log, offset_px_all_ticks: stats, offset_px_at_screenshot: { max: +Math.max(0, ...atShot).toFixed(2), mean: +(atShot.reduce((x, y) => x + y, 0) / Math.max(1, atShot.length)).toFixed(3) } }));
