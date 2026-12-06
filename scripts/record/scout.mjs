// Stills of many camera views from one page load, to choose the framing of takes before recording them.
//
// usage: node scripts/record/scout.mjs <url> <views.json> <out dir> [WxH]
//   views.json  [{ "id": "riverbed", "view": [lon, lat, zoom, pitch, bearing], "sun": [elevation, azimuth] }, ...]
// The page gets the view settings of a recording (traffic off, full shadows), the same as takes.mjs.
import { createRequire } from 'module';
import fs from 'fs';
import os from 'os';
import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');
const [url, viewsFile, outDir, size = '1920x1080'] = process.argv.slice(2);
const [W, H] = size.split('x').map(Number);
const views = JSON.parse(fs.readFileSync(viewsFile, 'utf8'));
fs.mkdirSync(outDir, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const project = new URL(url).pathname.split('/')[2];
const prefs = JSON.parse(fs.readFileSync(new URL('./view-settings.json', import.meta.url), 'utf8'));
const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--hide-scrollbars', '--force-device-scale-factor=1', '--ignore-gpu-blocklist', '--enable-gpu-rasterization'] });
const page = await browser.newPage();
await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
page.on('pageerror', (e) => console.log('pageerror', String(e).slice(0, 200)));
await page.evaluateOnNewDocument((key, value) => { try { localStorage.setItem(key, value); } catch {} }, `twin-view:2:${project}`, JSON.stringify(prefs));
const t0 = Date.now();
await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
await page.waitForSelector('body[data-ready="1"]', { timeout: 240000 });
console.log(JSON.stringify({ loaded_s: (Date.now() - t0) / 1000 }));
for (const v of views) {
  await page.evaluate((v) => {
    if (v.view) {
      const [longitude, latitude, zoom, pitch, bearing] = v.view;
      window.twin.view.set({ longitude, latitude, zoom, pitch, bearing });
    }
    window.twin.shared.sun = v.sun ? { elevation: v.sun[0], azimuth: v.sun[1] } : undefined;
    if (v.set) window.twin.set(v.set, { instant: true });
  }, v);
  await sleep(v.wait_ms ?? 2500);
  const a = Date.now();
  await page.screenshot({ path: path.join(outDir, `${v.id}.jpg`), type: 'jpeg', quality: 88 });
  const info = await page.evaluate(() => ({ view: window.twin.view.get ? window.twin.view.get() : null, controls: window.twin.controls ? (typeof window.twin.controls === 'function' ? window.twin.controls() : window.twin.controls).map((c) => c.id) : null }));
  console.log(JSON.stringify({ id: v.id, shot_ms: Date.now() - a, ...(v.view ? {} : info) }));
}
await browser.close();
