// Writes twin/motion/moves.json: the moves of every score with flows, as plain data for other renderers.
// The selection and the clock of the flows live in study.js; this script opens the study in a headless
// Chrome of its own and asks it, so both always agree.
//
// usage: python3 twin/serve.py 8824   (in another shell)
//        node twin/motion/moves_export.mjs [port]
import { createRequire } from 'module';
import fs from 'fs';
import os from 'os';
import path from 'path';
const require = createRequire(path.join(os.homedir(), '.cache', 'demoreel') + path.sep);
const puppeteer = require('puppeteer-core');
const port = process.argv[2] || '8824';
const browser = await puppeteer.launch({ executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', headless: true, args: ['--hide-scrollbars'] });
const page = await browser.newPage();
page.on('pageerror', (e) => console.log(`pageerror: ${String(e).slice(0, 400)}`));
await page.goto(`http://localhost:${port}/twin/motion/?dir=B1&dpr=1`, { waitUntil: 'domcontentloaded', timeout: 120000 });
await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
const out = await page.evaluate(() => {
  const s = window.study;
  const scores = {};
  for (const id of Object.keys(s.scores)) {
    if (!s.scores[id].flows) continue;
    s.setScore(id);
    scores[id] = s.exportMoves();
  }
  return { ...s.exportMovesBase(), scores };
});
await browser.close();
const file = path.join(path.dirname(new URL(import.meta.url).pathname), 'moves.json');
const data = {
  note: 'Moves of the motion scores as plain data, written by moves_export.mjs from the study. Coordinates are [longitude, latitude]. Times are positions on the clock of the flows from 0 to 1, which is the layer track "moves" in playback.json. A building on a freed cell leaves; a building within tint_radius_m of the landing point of a flow is tinted with a chance that falls towards the edge. Meaning of the fields: twin/motion/README.md.',
  ...out
};
fs.writeFileSync(file, JSON.stringify(data) + '\n');
console.log(file, Object.keys(out.scores).join(' '), `${out.freed_cells.length} freed cells, ${out.intake_cells.length} intake cells, ${fs.statSync(file).size} bytes`);
