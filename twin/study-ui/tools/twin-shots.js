// Drives the real twin with ?skin=o2 through the five states by keys and mouse, and takes screenshots.
// usage: node twin-shots.js <outdir> [sizes] [grounds]
const { chromium } = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const out = process.argv[2];
const sizes = (process.argv[3] || '1920x1080,1440x900').split(',').map((s) => s.split('x').map(Number));
const grounds = (process.argv[4] || 'light,photo').split(',');
const BASE = process.env.TWIN_URL || 'http://localhost:8823/twin/';
const WORLD = process.env.TWIN_WORLD || 'w3';
const PREFIX = process.env.PREFIX || `O2-${WORLD}`;

(async () => {
  const browser = await chromium.launch({
    executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    headless: true,
    args: ['--use-angle=metal', '--enable-gpu', '--ignore-gpu-blocklist']
  });
  const problems = [];
  for (const [w, h] of sizes) {
    for (const ground of grounds) {
      const page = await browser.newPage({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
      page.on('pageerror', (e) => problems.push(`pageerror ${e.message.slice(0, 200)}`));
      page.on('console', (m) => { if (m.type() === 'error' && !/404/.test(m.text())) problems.push(`console ${m.text().slice(0, 200)}`); });
      const tag = `${ground === 'photo' ? '-luftbild' : ''}-${w}`;
      const shot = async (name) => {
        // the aerial photo sharpens from tiles of the IGN after the view has settled
        await page.waitForTimeout(ground === 'photo' ? 3200 : 900);
        await page.screenshot({ path: `${out}/${PREFIX}-${name}${tag}.png` });
        console.log('ok', `${PREFIX}-${name}${tag}.png`);
      };
      const view = (id, end = true) => page.evaluate(([sid, e]) => {
        const s = window.twin.shared.tour.scenes.find((x) => x.id === sid);
        window.twin.view.set(e ? s._end : s.view);
        window.twin.requestRender();
      }, [id, end]);

      await page.goto(`${BASE}?skin=o2&world=${WORLD}`);
      await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
      await page.waitForTimeout(800);
      if (ground === 'photo') await page.keyboard.press('s');

      // 1 start
      await view('today');
      await shot('1-start');

      // 2 one worst case: key 1, wait for the playback to end
      await view('riverbed');
      await page.keyboard.press('1');
      await page.waitForFunction(() => window.twin.state.progress.river >= 1, null, { timeout: 120000 });
      await shot('2-worst-case');

      // 3 plan: river off, key P, wait for the transition
      await page.keyboard.press('1');
      await page.keyboard.press('p');
      await view('plan');
      await page.waitForFunction(() => window.twin.state.plan >= 1 && !(window.twin.state.progress.river > 0), null, { timeout: 120000 });
      await shot('3-plan');

      // 4 detail: a real click on the district in the middle of the scene "district", then on its first number
      await view('district');
      await page.waitForTimeout(600);
      // A real click first. Under heavy load a click can miss the press time that the map expects, so it is
      // repeated; if it still does not arrive, the object is opened the way the flight opens it.
      let how = '';
      for (let attempt = 0; attempt < 3 && !how; attempt++) {
        await page.mouse.click(w / 2, h / 2, { delay: 40 });
        if (await page.waitForSelector('#card-close', { timeout: 7000 }).then(() => true, () => false)) how = `mouse click, attempt ${attempt + 1}`;
      }
      if (!how) {
        await page.evaluate(async () => {
          const d = window.twin.deckgl;
          const vp = d.getViewports()[0];
          for (const p of d.pickMultipleObjects({ x: vp.width / 2, y: vp.height / 2, radius: 3, depth: 8 })) {
            if (!p.layer) continue;
            const def = await window.twin.ready(String(p.layer.id).split('-')[0]).catch(() => null);
            const card = def && def.onClick ? def.onClick(p, window.twin) : null;
            if (card) return window.twin.select(card);
          }
        });
        await page.waitForSelector('#card-close', { timeout: 15000 });
        how = 'opened by the pick of the flight, after three mouse clicks did not arrive';
      }
      console.log(`detail ${w} ${ground}: ${how}`);
      await page.click('.o2-say .o2-lead .o2-num[data-call]', { timeout: 8000 }).catch(async (e) => {
        const d = await page.evaluate(() => ({ say: document.querySelector('.o2-say').innerText.replace(/\s+/g, ' ').slice(0, 200), hidden: document.querySelector('.o2-say').hidden, sel: window.twin.state.selection && window.twin.state.selection.title, n: document.querySelectorAll('.o2-say .o2-lead .o2-num[data-call]').length, box: JSON.stringify(document.querySelector('.o2-say').getBoundingClientRect()) }));
        console.log('DETAIL CLICK FAILED', JSON.stringify(d), e.message.split('\n').slice(0, 12).join(' | '));
        throw e;
      });
      await page.waitForSelector('.o2-say .o2-rcpt .o2-rc-head', { timeout: 10000 });
      await shot('4-detail');

      // 5 flight: Esc closes the object, the flight jumps to the scene "coast" and runs
      await page.keyboard.press('Escape');
      await page.evaluate(() => window.twin.shared.tour.go('coast'));
      await page.waitForTimeout(4200);
      await shot('5-flight');

      if (ground === 'light' && w === 1920) {
        // pause: the bar comes back and the caption stays
        await page.keyboard.press('Space');
        await page.waitForTimeout(500);
        await page.screenshot({ path: `${out}/${PREFIX}-6-flight-paused-1920.png` });
        // the menu with the layers
        await page.click('#o2-more');
        await page.waitForSelector('.o2-menu:not([hidden])');
        await page.screenshot({ path: `${out}/${PREFIX}-7-layers-menu-1920.png` });
        await page.keyboard.press('Escape');
        // about the data
        await page.keyboard.press('i');
        await page.waitForSelector('.o2-about .o2-sheet');
        await page.screenshot({ path: `${out}/${PREFIX}-8-about-the-data-1920.png` });
        await page.keyboard.press('Escape');
        const facts = await page.evaluate(() => ({
          selectors: ['#mode-today', '#mode-plan', '#ctl-river', '#ctl-coast', '#ctl-fire', '#ctl-heat', '#o2-flight', '#o2-more', 'button[data-ground="aerial"]'].map((s) => `${s}:${!!document.querySelector(s)}`).join(' '),
          keys: window.twin.keys.list().map((k) => k.key).join(' ')
        }));
        console.log(JSON.stringify(facts));
      }
      await page.close();
    }
  }
  // recording mode and the old panel still work
  const page = await browser.newPage({ viewport: { width: 1920, height: 1080 } });
  page.on('pageerror', (e) => problems.push(`pageerror ${e.message.slice(0, 200)}`));
  await page.goto(`${BASE}?skin=o2&world=${WORLD}&ui=0&scene=coast`);
  await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${out}/${PREFIX}-9-recording-ui0-1920.png` });
  const hidden = await page.evaluate(() => ['.o2-say', '.o2-bar'].map((s) => getComputedStyle(document.querySelector(s)).display).join(','));
  console.log('ui=0 display of statement and bar:', hidden, '| caption shown:', await page.evaluate(() => !document.querySelector('.o2-caption').hidden));
  await page.goto(`${BASE}`);
  await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
  console.log('old panel without the parameter:', await page.evaluate(() => !!document.querySelector('#panel') && !document.querySelector('.o2')));
  await page.close();
  await browser.close();
  console.log('problems:', problems.length, problems.slice(0, 6));
})().catch((e) => {
  console.error('FAIL', e);
  process.exit(1);
});
