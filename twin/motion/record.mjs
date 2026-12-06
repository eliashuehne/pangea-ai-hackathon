// Exact take of one score: the recorder sets the score time of every frame (n / 60 s), waits until the
// picture is on screen and takes one screenshot. The length of the take does not depend on how fast
// the machine is. It uses the puppeteer-core that demoreel installs in ~/.cache/demoreel and the
// Chrome named in CHROME_PATH, headless, in a process of its own.
//
// usage: node twin/motion/record.mjs <score id> <outfile.mp4> [extraQuery] [port]     (CRF and PRESET set the encoding)
// BASE names another page with the same handles (window.study.step, body[data-ready]), for example the
// three.js trial: BASE=http://127.0.0.1:8824/ node twin/motion/record.mjs B2 out.mp4
import { createRequire } from 'module';
import { spawnSync } from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');
const [dir, out, extra = '', port = '8824'] = process.argv.slice(2);
const FPS = 60;
const frames = out.replace(/\.mp4$/, '_frames');
fs.rmSync(frames, { recursive: true, force: true });
fs.mkdirSync(frames, { recursive: true });
const t0 = Date.now();
const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--hide-scrollbars', '--force-device-scale-factor=1.5'] });
const page = await browser.newPage();
await page.setViewport({ width: 1280, height: 720, deviceScaleFactor: 1.5 });
page.on('pageerror', (e) => console.log(`pageerror: ${String(e).slice(0, 400)}`));
await page.goto(`${process.env.BASE || `http://localhost:${port}/twin/motion/`}?dir=${dir}${extra}`, { waitUntil: 'domcontentloaded', timeout: 120000 });
await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
const duration = await page.evaluate(() => window.study.scores[window.study.state().dir].duration_s);
const cdp = await page.createCDPSession();
const total = Math.round(duration * FPS);
await page.evaluate(() => window.study.step(0));
await new Promise((r) => setTimeout(r, 1500)); // first frame: let every layer upload its data
for (let n = 0; n < total; n++) {
  await page.evaluate((t) => window.study.step(t), n / FPS);
  const r = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 93 });
  fs.writeFileSync(path.join(frames, String(n).padStart(5, '0') + '.jpg'), Buffer.from(r.data, 'base64'));
}
await browser.close();
const t1 = Date.now();
const r = spawnSync('ffmpeg', ['-loglevel', 'error', '-y', '-framerate', String(FPS), '-i', path.join(frames, '%05d.jpg'), '-vf', 'scale=1280:720:flags=lanczos', '-c:v', 'libx264', '-profile:v', 'high', '-crf', process.env.CRF || '18', '-preset', process.env.PRESET || 'slow', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-an', out], { encoding: 'utf8' });
if (r.status !== 0) { console.log(r.stderr.slice(-800)); process.exit(1); }
fs.rmSync(frames, { recursive: true, force: true });
console.log(JSON.stringify({ dir, out, frames: total, duration_s: duration, capture_s: Math.round((t1 - t0) / 1000), encode_s: Math.round((Date.now() - t1) / 1000) }));
