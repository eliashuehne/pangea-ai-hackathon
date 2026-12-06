#!/usr/bin/env node
// Saves the painted ground of a world look as files, so the twin loads them instead of reading the
// 20 m land cover at every start (about 1.4 s).
//
//   python3 twin/serve.py 8000 &
//   PLAYWRIGHT=/path/to/node_modules/playwright node twin/tools/bake_ground.cjs w3 [http://localhost:8000]
//
// The script opens the twin with ?world=<id>&bake=ground in a headless browser, lets
// twin/src/layers/ground.js paint the ground from data/raw/*land-cover*.tif and writes what it painted to
// twin/assets/world/<id>/: cover-0.webp, cover-1.webp (north and south half), tree-cover-*.png
// (tree-cover share per 20 m cell) and ground.json. Run it again after changing the land-cover colours of
// a world in twin/src/core/world.js; until then the twin notices the difference and paints the ground itself.
const fs = require('fs');
const path = require('path');

(async () => {
  const world = process.argv[2] || 'w3';
  const base = (process.argv[3] || 'http://localhost:8000').replace(/\/$/, '');
  const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
  const launch = { headless: true };
  if (process.env.CHROMIUM_EXE) launch.executablePath = process.env.CHROMIUM_EXE;
  const browser = await chromium.launch(launch);
  const page = await browser.newPage();
  await page.goto(`${base}/twin/?world=${world}&bake=ground&ui=0`, { waitUntil: 'load' });
  await page.waitForFunction(() => typeof window.__groundBake === 'function', null, { timeout: 120000 });
  const out = await page.evaluate(() => window.__groundBake());
  await browser.close();
  const root = path.resolve(__dirname, '..', '..');
  const folder = path.join(root, out.folder);
  fs.mkdirSync(folder, { recursive: true });
  let bytes = 0;
  for (const [name, dataUrl] of Object.entries(out.files)) {
    const buf = Buffer.from(dataUrl.slice(dataUrl.indexOf(',') + 1), 'base64');
    fs.writeFileSync(path.join(folder, name), buf);
    bytes += buf.length;
    console.log(`${name}  ${(buf.length / 1024).toFixed(0)} KB`);
  }
  fs.writeFileSync(path.join(folder, 'ground.json'), JSON.stringify(out.manifest, null, 1) + '\n');
  console.log(`ground.json written, ${Object.keys(out.files).length} files, ${(bytes / 1e6).toFixed(2)} MB in ${out.folder}`);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
