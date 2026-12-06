// Dumps the legend texts of the twin's modules from the running twin into legends.json,
// and counts the words of the current panel at start.
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const fs = require('fs');
const out = process.argv[2];
const BASE = (process.env.TWIN_URL || 'http://localhost:8823/twin/');
const VARIANTS = ['', '?on=river', '?on=coast', '?on=fire', '?on=heat', '?mode=plan'];

(async () => {
  const browser = await chromium.launch({
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist']
  });
  const seen = new Map();
  let inventory = null;
  for (const v of VARIANTS) {
    const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
    await page.goto(BASE + v);
    await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
    await page.waitForTimeout(800);
    const blocks = await page.evaluate(() =>
      [...document.querySelectorAll('#legend .legend-block')].map((b) => {
        const first = b.querySelector('b');
        const title = first ? first.textContent.trim() : '';
        let text = b.innerText.split('\n').map((x) => x.replace(/\s+/g, ' ').trim()).filter(Boolean).join('\n');
        if (title && text.startsWith(title)) text = text.slice(title.length).trim();
        return { title, text, html: b.innerHTML.length };
      })
    );
    for (const b of blocks) {
      if (!b.title || !b.text) continue;
      const key = b.title.replace(/stage \d+ of \d+.*/, '').trim();
      if (!seen.has(key)) seen.set(key, { title: b.title, text: b.text, variant: v || 'start' });
    }
    if (!v) {
      inventory = await page.evaluate(() => {
        const words = (s) => (s.match(/[\p{L}\p{N}][\p{L}\p{N}.,:'’\-]*/gu) || []).length;
        const panel = document.querySelector('#panel');
        const lines = panel.innerText.split('\n').map((x) => x.trim()).filter(Boolean);
        const legend = document.querySelector('#legend').innerText;
        return { panelWords: words(panel.innerText), legendWords: words(legend), lines, lineCount: lines.length };
      });
    }
    await page.close();
  }
  await browser.close();
  fs.writeFileSync(out + '/legends.json', JSON.stringify({ note: 'Legend texts of the twin modules, dumped from the running twin (branch twin at ba0fab7). Regenerate, do not edit.', blocks: [...seen.values()] }, null, 1));
  fs.writeFileSync(out + '/inventory-current.json', JSON.stringify(inventory, null, 1));
  console.log('blocks', seen.size, [...seen.keys()].join(' | '));
  console.log('current panel words', inventory.panelWords, 'of which legend', inventory.legendWords, 'lines', inventory.lineCount);
})().catch((e) => {
  console.error('FAIL', e);
  process.exit(1);
});
