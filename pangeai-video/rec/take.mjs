// Fixed-frame-time take of one film clip, after the pattern of film-nacht's record-night.mjs:
// for frame n the page state is set for t = n / 60 s by the shot's `frame` script, two animation frames
// are drawn, one screenshot is taken. The clip's speed does not depend on how fast the machine renders.
// usage: node take.mjs <shot.json> <out.mp4> [--still t]   (base URL in env TWIN, default http://localhost:5192)
// shot.json: { "path": "/projects/valencia?...", "project": "valencia", "seconds": 6,
//              "view": {...viewer prefs merged into localStorage}, "setup": "js", "frame": "js using t" }
import { createRequire } from 'module';
import { spawnSync } from 'child_process';
import fs from 'fs'; import os from 'os'; import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');
const [shotFile, out, flag, stillT] = process.argv.slice(2);
const shot = JSON.parse(fs.readFileSync(shotFile, 'utf8'));
const FPS = 60, base = process.env.TWIN || 'http://localhost:5192';
const browser = await puppeteer.launch({ executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--hide-scrollbars'] });
const page = await browser.newPage();
await page.setViewport({ width: 1600, height: 900, deviceScaleFactor: 1.2 });
page.on('pageerror', (e) => console.log(`pageerror: ${String(e).slice(0, 300)}`));
await page.evaluateOnNewDocument((k, v) => localStorage.setItem(k, JSON.stringify(v)), `twin-view:${shot.project}`, { trafficDensity: 'off', ...(shot.view || {}) });
await page.goto(base + shot.path, { waitUntil: 'domcontentloaded', timeout: 240000 });
await page.waitForSelector('body[data-ready="1"]', { timeout: 240000 });
const drawn = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
if (shot.setup) await page.evaluate(shot.setup);
await new Promise((r) => setTimeout(r, (shot.settle ?? 2) * 1000));
const frameFn = (t) => page.evaluate(`(t => { ${shot.frame || ''} })(${t})`);
const cdp = await page.createCDPSession();
if (flag === '--still') {
  for (const t of String(stillT || '0').split(',').map(Number)) {
    await frameFn(t); await drawn(); await drawn();
    const r = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 85 });
    const f = out.replace(/\.(mp4|jpg)$/, '') + `_t${t}.jpg`; fs.writeFileSync(f, Buffer.from(r.data, 'base64')); console.log(f);
  }
  await browser.close(); process.exit(0);
}
const frames = out.replace(/\.mp4$/, '_frames'); fs.rmSync(frames, { recursive: true, force: true }); fs.mkdirSync(frames, { recursive: true });
const total = Math.round(shot.seconds * FPS);
for (let n = 0; n < total; n++) {
  await frameFn(n / FPS); await drawn();
  const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
  fs.writeFileSync(path.join(frames, String(n).padStart(5, '0') + '.png'), Buffer.from(r.data, 'base64'));
}
await browser.close();
const r = spawnSync('ffmpeg', ['-loglevel', 'error', '-y', '-framerate', String(FPS), '-i', path.join(frames, '%05d.png'), '-vf', 'scale=1920:1080:flags=lanczos', '-c:v', 'libx264', '-crf', '16', '-preset', 'medium', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', out], { encoding: 'utf8' });
if (r.status !== 0) { console.log(r.stderr.slice(-800)); process.exit(1); }
fs.rmSync(frames, { recursive: true, force: true });
console.log(JSON.stringify({ out, frames: total }));
