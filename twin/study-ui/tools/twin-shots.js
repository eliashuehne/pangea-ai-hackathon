// Drives the real twin with ?skin=o2 through the five states by keys and mouse, and takes screenshots.
// usage: node twin-shots.js <outdir> [sizes] [grounds]
const { chromium } = require(process.env.PLAYWRIGHT_CORE || '/Users/johannes/.npm/_npx/9833c18b2d85bc59/node_modules/playwright-core');
const out = process.argv[2];
const sizes = (process.argv[3] || '1920x1080,1440x900').split(',').map((s) => s.split('x').map(Number));
const grounds = (process.argv[4] || 'light,photo').split(',');
const BASE = process.env.TWIN_URL || 'http://localhost:8823/twin/';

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
        if (ground === 'photo') {
          await page.waitForFunction(() => {
            const l = window.twin.deckgl.props.layers.find((x) => x.id === 'photo-pnoa');
            return l && l.isLoaded;
          }, null, { timeout: 90000 }).catch(() => problems.push(`photo tiles timeout ${name}`));
          await page.evaluate(() => window.twin.requestRender());
        }
        await page.waitForTimeout(700);
        await page.screenshot({ path: `${out}/O2-twin-${name}${tag}.png` });
        console.log('ok', `O2-twin-${name}${tag}.png`);
      };
      const view = (id, end = true) => page.evaluate(([sid, e]) => {
        const s = window.twin.shared.tour.scenes.find((x) => x.id === sid);
        window.twin.view.set(e ? s._end : s.view);
        window.twin.requestRender();
      }, [id, end]);

      await page.goto(`${BASE}?skin=o2`);
      await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
      await page.waitForTimeout(800);
      if (ground === 'photo') await page.keyboard.press('a');

      // 1 start
      await view('today');
      await shot('1-start');

      // 2 one worst case: key 1, wait for the playback to end
      await view('riverbed');
      await page.keyboard.press('1');
      await page.waitForFunction(() => window.twin.state.progress.river >= 1, null, { timeout: 30000 });
      await shot('2-worst-case');

      // 3 plan: river off, key P, wait for the transition
      await page.keyboard.press('1');
      await page.keyboard.press('p');
      await view('plan');
      await page.waitForFunction(() => window.twin.state.plan >= 1 && !(window.twin.state.progress.river > 0), null, { timeout: 30000 });
      await shot('3-plan');

      // 4 detail: a real click on the district in the middle of the scene "district", then on its first number
      await view('district');
      await page.waitForTimeout(600);
      // under load a click can miss the press time that the map expects, so the click is repeated
      for (let attempt = 0; attempt < 6; attempt++) {
        await page.mouse.click(w / 2, h / 2, { delay: 40 });
        const open = await page.waitForSelector('#card-close', { timeout: 2500 }).then(() => true, () => false);
        if (open) break;
        if (attempt === 5) problems.push('the click on the district opened no object');
      }
      await page.click('#say .lead .num[data-call]');
      await page.waitForSelector('#say .rcpt .rc-head', { timeout: 10000 });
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
        await page.screenshot({ path: `${out}/O2-twin-6-flight-paused-1920.png` });
        // the menu with the layers
        await page.click('#more');
        await page.waitForSelector('#menu:not([hidden])');
        await page.screenshot({ path: `${out}/O2-twin-7-layers-menu-1920.png` });
        await page.keyboard.press('Escape');
        // about the data
        await page.keyboard.press('i');
        await page.waitForSelector('#about .sheet');
        await page.screenshot({ path: `${out}/O2-twin-8-about-the-data-1920.png` });
        await page.keyboard.press('Escape');
        const facts = await page.evaluate(() => ({
          selectors: ['#mode-today', '#mode-plan', '#ctl-river', '#ctl-coast', '#ctl-fire', '#ctl-heat', '#flight', '#aerial', '#more'].map((s) => `${s}:${!!document.querySelector(s)}`).join(' '),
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
  await page.goto(`${BASE}?skin=o2&ui=0&scene=coast`);
  await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
  await page.waitForTimeout(1500);
  await page.screenshot({ path: `${out}/O2-twin-9-recording-ui0-1920.png` });
  const hidden = await page.evaluate(() => ['#say', '#bar'].map((s) => getComputedStyle(document.querySelector(s)).display).join(','));
  console.log('ui=0 display of #say,#bar:', hidden, '| caption shown:', await page.evaluate(() => !document.querySelector('#caption').hidden));
  await page.goto(`${BASE}`);
  await page.waitForSelector('body[data-ready="1"]', { timeout: 120000 });
  console.log('old panel without the parameter:', await page.evaluate(() => !!document.querySelector('#panel') && !document.body.classList.contains('skin-o2')));
  await page.close();
  await browser.close();
  console.log('problems:', problems.length, problems.slice(0, 6));
})().catch((e) => {
  console.error('FAIL', e);
  process.exit(1);
});
