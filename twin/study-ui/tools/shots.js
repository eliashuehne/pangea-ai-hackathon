// Screenshots of the surface study: 3 directions x 5 states x 2 grounds x 2 sizes.
// usage: node shots.js <outdir> [directions] [states] [grounds] [sizes]
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const fs = require('fs');
const out = process.argv[2];
const dirs = (process.argv[3] || '1,2,3').split(',');
const states = (process.argv[4] || 'start,case,plan,detail,flight').split(',');
const grounds = (process.argv[5] || 'light,photo').split(',');
const sizes = (process.argv[6] || '1920x1080,1440x900').split(',').map((s) => s.split('x').map(Number));
const BASE = ((process.env.TWIN_URL || 'http://localhost:8823/twin/') + 'study-ui/');
const NAME = { start: '1-start', case: '2-worst-case', plan: '3-plan', detail: '4-detail', flight: '5-flight' };

(async () => {
  const browser = await chromium.launch({
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist']
  });
  const words = {};
  for (const [w, h] of sizes) {
    const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
    page.on('pageerror', (e) => console.log('pageerror', e.message.slice(0, 300)));
    page.on('console', (m) => { if (m.type() === 'error') console.log('console.error', m.text().slice(0, 200)); });
    for (const o of dirs) {
      for (const bg of grounds) {
        for (const st of states) {
          await page.goto(`${BASE}?o=${o}&state=${st}&bg=${bg}`);
          await page.waitForSelector('body[data-ready="1"]', { timeout: 60000 });
          await page.waitForTimeout(250);
          const file = `${out}/O${o}-${NAME[st]}${bg === 'photo' ? '-luftbild' : ''}-${w}.png`;
          await page.screenshot({ path: file });
          if (w === 1920 && bg === 'light') {
            words[`O${o}-${st}`] = await page.evaluate(() => {
              const text = document.getElementById('ui').innerText;
              const list = text.match(/[\p{L}\p{N}][\p{L}\p{N}.,:'’\-]*/gu) || [];
              return { words: list.length, text: text.replace(/\s+/g, ' ').trim() };
            });
          }
        }
      }
    }
    await page.close();
  }
  await browser.close();
  if (Object.keys(words).length) fs.writeFileSync(`${out}/words.json`, JSON.stringify(words, null, 1));
  console.log('done', out);
})().catch((e) => {
  console.error('FAIL', e);
  process.exit(1);
});
