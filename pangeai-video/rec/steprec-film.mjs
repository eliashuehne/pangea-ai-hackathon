// Copy of scripts/record/steprec.mjs (main) with TWIN_VIEW for the film takes.
// Frame-exact recording of the twin (or of any page that sets <body data-ready="1">).
//
// The recorder owns the clock of every document of the page: time stands still and moves on by 1/60 s per
// picture, CSS transitions included. How long a screenshot takes no longer matters, so the film keeps true
// time however heavy the page is. demoreel's webrec slows the clock tenfold and needs a screenshot every
// 167 ms; on the twin a screenshot takes longer, and the film would run too fast.
//
// usage: node scripts/record/steprec.mjs <url> <out.mp4> <seconds> [WxH] [start condition] [page script]
//   start condition  JavaScript that is true when the take should begin; the recorder runs forward without
//                    pictures until then (empty string: begin at once)
//   page script      a file with JavaScript to run in the page before the take, for example a camera path
//                    (scripts/record/example-camera.js)
// It uses the puppeteer-core that demoreel installs in ~/.cache/demoreel and the Chrome in CHROME_PATH.
// See scripts/record/README.md.
import { createRequire } from 'module';
import { spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');
const [url, out, seconds = '6', size = '1920x1080', startWhen = '', pageScript = ''] = process.argv.slice(2);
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
// Film: viewer settings before the page loads (traffic off), as JSON {localStorageKey: value} in TWIN_VIEW.
if (process.env.TWIN_VIEW) await page.evaluateOnNewDocument((s) => { const o = JSON.parse(s); for (const k in o) localStorage.setItem(k, JSON.stringify(o[k])); }, process.env.TWIN_VIEW);
await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
await page.waitForSelector('body[data-ready="1"]', { timeout: 180000 });
const inAll = async (fn, ...args) => { for (const f of page.frames()) { try { await f.evaluate(fn, ...args); } catch {} } };
await inAll(() => window.__vt && window.__vt.freeze());
// A page that holds another page in a frame (?under=) reports that page with body[data-under="1"].
if (new URL(url).searchParams.has('under')) {
  await page.waitForSelector('body[data-under="1"]', { timeout: 180000 });
  await inAll(() => window.__vt && window.__vt.freeze()); // the frame, if it was created after the first call
}
if (pageScript) await page.evaluate(fs.readFileSync(pageScript, 'utf8'));
const step = async (ms) => { await inAll((ms) => window.__vt && window.__vt.advance(ms), ms); await page.evaluate(() => window.__vt.ticks(4)); };
console.log(JSON.stringify({ loaded_s: +((Date.now() - t0) / 1000).toFixed(1), frames_in_page: page.frames().length }));
// run forward without pictures until the take begins
let skipped = 0;
if (startWhen) while (skipped < 600 && !(await page.evaluate(startWhen))) { await step(50); skipped++; }
const cdp = await page.createCDPSession();
const total = Math.round(+seconds * FPS);
const t1 = Date.now();
const log = [];
let tStep = 0, tShot = 0;
for (let n = 0; n < total; n++) {
  const a = Date.now();
  await step(1000 / FPS);
  const b = Date.now();
  const r = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 92 });
  tStep += b - a;
  tShot += Date.now() - b;
  fs.writeFileSync(path.join(frames, String(n).padStart(6, '0') + '.jpg'), Buffer.from(r.data, 'base64'));
  if (n % 60 === 0 || n === total - 1) log.push(await page.evaluate((n) => { const st = window.twin && window.twin.shared && window.twin.shared.tour && window.twin.shared.tour.state ? window.twin.shared.tour.state() : null; return { frame: n, page_clock_s: +(performance.now() / 1000).toFixed(3), scene_t: st ? +Number(st.scene_t).toFixed(4) : null, phase: st ? st.phase : null }; }, n));
}
const capture_s = (Date.now() - t1) / 1000;
await browser.close();
const r = spawnSync('ffmpeg', ['-loglevel', 'error', '-y', '-framerate', String(FPS), '-i', path.join(frames, '%06d.jpg'), '-c:v', 'libx264', '-crf', '17', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', out], { encoding: 'utf8' });
if (r.status !== 0) { console.log(r.stderr.slice(-600)); process.exit(1); }
console.log(JSON.stringify({ out, film_s: total / FPS, frames: total, skipped_steps: skipped, capture_s: +capture_s.toFixed(1), per_frame_ms: Math.round((capture_s * 1000) / total), step_ms: Math.round(tStep / total), screenshot_ms: Math.round(tShot / total), page_clock: log }));
