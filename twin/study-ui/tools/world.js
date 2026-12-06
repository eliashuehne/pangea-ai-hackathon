// Captures the world (no panels) in the five states of the surface study, on two stand-in backgrounds.
// usage: node world.js <outdir> [themes] [sizes] [states]
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const out = process.argv[2];
const themes = (process.argv[3] || 'light,photo').split(',');
const sizes = (process.argv[4] || '1920x1080,1440x900').split(',').map((s) => s.split('x').map(Number));
const want = (process.argv[5] || 'start,case,plan,detail,flight').split(',');
const BASE = (process.env.TWIN_URL || 'http://localhost:8823/twin/');

// state -> the flight scene that gives the standpoint (guard rail 2: today, riverbed, coast, plan)
const STATES = {
  start: { scene: 'today' },
  case: { scene: 'riverbed' },
  plan: { scene: 'plan' },
  detail: { scene: 'district', pick: true },
  flight: { scene: 'coast' }
};

(async () => {
  const browser = await chromium.launch({
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist']
  });
  for (const theme of themes) {
    for (const [w, h] of sizes) {
      for (const name of want) {
        const st = STATES[name];
        const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
        page.on('pageerror', (e) => console.log('pageerror', e.message.slice(0, 200)));
        const url = `${BASE}?theme=${theme}&ui=0&caption=0&scene=${st.scene}`;
        await page.goto(url);
        await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
        await page.waitForTimeout(1200);
        let picked = null;
        if (st.pick) {
          picked = await page.evaluate(async () => {
            const d = window.twin.deckgl;
            const vp = d.getViewports()[0];
            const picks = d.pickMultipleObjects({ x: vp.width / 2, y: vp.height / 2, radius: 3, depth: 8 });
            for (const p of picks) {
              if (!p.layer) continue;
              const id = String(p.layer.id).split('-')[0];
              const def = await window.twin.ready(id).catch(() => null);
              if (!def || !def.onClick) continue;
              const card = def.onClick(p, window.twin);
              if (card) {
                window.twin.select(card);
                window.twin.requestRender();
                return card;
              }
            }
            return null;
          });
        }
        if (theme === 'photo') {
          // wait until the orthophoto tiles of this view have arrived
          await page.waitForFunction(() => {
            const l = window.twin.deckgl.props.layers.find((x) => x.id === 'photo-pnoa');
            return l && l.isLoaded;
          }, null, { timeout: 90000 }).catch(() => console.log('photo tiles: timeout', name));
          await page.evaluate(() => window.twin.requestRender());
        }
        await page.waitForTimeout(900);
        const file = `${out}/world-${name}-${theme}-${w}.png`;
        await page.screenshot({ path: file });
        if (picked) require('fs').writeFileSync(`${out}/picked-${theme}-${w}.json`, JSON.stringify(picked, null, 1));
        console.log('ok', file);
        await page.close();
      }
    }
  }
  await browser.close();
})().catch((e) => {
  console.error('FAIL', e);
  process.exit(1);
});
